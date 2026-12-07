"""E16 §6: modelo que GERA o texto do patch (não escolhe índice). É o gerador próprio do E4 (decoder-only com prefixo bidirecional e
cópia, ~6,05 M parâmetros, BPE 4096 próprio), inicializado do pré-treino na stdlib do Python (PSF-2.0) ou de pesos aleatórios.
Não é uma LLM: é um modelo de código minúsculo treinado do zero pela Lia.

Entrada (prefixo): árvore do workspace, modo, pedido, testes visíveis, estado (falhas visíveis, tentativa anterior e 1ª mensagem de
erro) e o arquivo-alvo com números de linha. Saída: na trilha B, o código que substitui o stub; na trilha A, "@@ N" + a nova linha N.
O runtime converte a saída numa operação tipada; se não der, a proposta é rejeitada (conta como proposta, não como execução)."""
import json, math, os, random, re, resource, time

import torch

from . import gerador_modelo as G, gerador_treino as GT, e16_tarefas as T

MAX_SAIDA = {"A": 48, "B": 200}
CTX = 512


def _rss_mb():
    try:
        for l in open("/proc/self/status"):
            if l.startswith("VmRSS:"):
                return int(l.split()[1]) // 1024
    except OSError:
        pass
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def feedback_base(t):
    """o estado que o runtime mostra antes da 1ª tentativa (resultado visível de D); no treino é reconstruído sem executar: B pelo
    stub (todos falham com NotImplementedError), A pela tabela visível de D já registrada no E15"""
    if t["trilha"] == "B":
        n = len(t["visiveis"])
        return {"tentativa": None, "erro": "NotImplementedError: ", "falhas": n, "n": n}
    dr = t["e15_d_res"]
    return {"tentativa": None, "erro": next((m for o, m in zip(dr["vis"], dr["msgs"]) if not o), "") or "AssertionError",
            "falhas": sum(not v for v in dr["vis"]), "n": len(dr["vis"])}


def texto_contexto(t, fb):
    modo = "escrever a funcao" if t["trilha"] == "B" else "corrigir uma linha"
    est = "nenhuma"
    erro = ""
    falhas = "?"
    if fb:
        falhas = "%d/%d" % (fb["falhas"], fb["n"])
        erro = (fb.get("erro") or "")[:160]
        op = fb.get("tentativa")
        if op:
            est = ("@@ %d: %s" % (op["ini"], op["novo"].rstrip("\n"))) if t["trilha"] == "A" else op["novo"].rstrip("\n")[:300]
    arq = t["arquivos"][T.ALVO]
    return ("### arvore\n%s\n### modo: %s\n### pedido\n%s\n### testes visiveis\n%s\n### estado\nfalhas visiveis: %s\ntentativa anterior: %s\n"
            "erro: %s\n### %s\n%s" % (T.ALVO, modo, t["pedido"].strip()[:400], "\n".join(t["visiveis"])[:600], falhas, est, erro, T.ALVO,
                                      T.numerar(arq)))


def texto_saida(t):
    if t["trilha"] == "B":
        return t["referencia"]
    return "@@ %d\n%s\n" % (t["linha_correta"], t["texto_correto"])


def ids_entrada(txt, bpe):
    nv = bpe.n_vocab
    return [G.esp(nv, "<pedido>")] + bpe.codificar(txt)[0] + [G.esp(nv, "<saida>")]


def ids_alvo(txt, bpe):
    return bpe.codificar(txt)[0] + [G.esp(bpe.n_vocab, "<fim>")]


def saida_para_op(t, texto):
    """texto gerado -> op tipada (ou op deliberadamente inválida, que o runtime rejeita e conta)"""
    arq = t["arquivos"][T.ALVO]
    if t["trilha"] == "B":
        if not texto.strip():
            return {"arquivo": T.ALVO, "ini": 0, "fim": 0, "antigo": "", "novo": ""}
        return T.op_stub(t, texto)
    m = re.match(r"@@ (\d+)\n([^\n]*)", texto)
    if not m:
        return {"arquivo": T.ALVO, "ini": 0, "fim": 0, "antigo": "", "novo": texto[:80]}
    n = int(m.group(1)); linhas = arq.split("\n")
    if not 1 <= n <= arq.count("\n"):
        return {"arquivo": T.ALVO, "ini": n, "fim": n, "antigo": "", "novo": m.group(2) + "\n"}
    return {"arquivo": T.ALVO, "ini": n, "fim": n, "antigo": linhas[n - 1] + "\n", "novo": m.group(2) + "\n"}


# ------------------------------------------------------------------ exemplos de treino
def exemplos(tarefas, bpe, com_feedback=True, semente=1):
    """(ids, P). Trilha A: além do exemplo sem tentativa, um exemplo com uma tentativa ERRADA anterior tirada da tabela de TREINO do
    E15 (candidato que compila e falha nos visíveis) e a 1ª mensagem de erro real dela -> o alvo continua sendo a linha correta."""
    r = random.Random(semente)
    out, descartados = [], 0
    for t in tarefas:
        ctxs = [texto_contexto(t, feedback_base(t))]
        if com_feedback and t["trilha"] == "A" and t.get("e15_tabela"):
            d = t["arquivos"][T.ALVO]
            errados = [c for c in t["e15_candidatos"] if t["e15_tabela"][c["chave"]]["compila"] and not all(t["e15_tabela"][c["chave"]]["vis"])]
            r.shuffle(errados)
            from . import e15_lexer as X
            for c in errados[:2]:
                tab = t["e15_tabela"][c["chave"]]
                ln = d[:c["pos"]].count("\n") + 1
                novo = X.aplicar(d, c).split("\n")[ln - 1]
                erro = next((m for o, m in zip(tab["vis"], tab["msgs"]) if not o), "") or "AssertionError"
                fb = {"tentativa": {"ini": ln, "novo": novo + "\n"}, "erro": erro, "falhas": sum(not v for v in tab["vis"]), "n": len(tab["vis"])}
                ctxs.append(texto_contexto(t, fb))
        alvo = ids_alvo(texto_saida(t), bpe)
        for c in ctxs:
            ent = ids_entrada(c, bpe)
            if len(ent) + len(alvo) > CTX + 1:
                descartados += 1
                continue
            out.append((ent + alvo, len(ent)))
    return out, descartados


# ------------------------------------------------------------------ treino (orçamento fixo, interrompível, com vigia de memória)
def treinar(saida, ex_treino, ex_val, *, init=None, semente=1, minutos=25, min_passos=1000, lote_tam=8, lr=3e-4, warmup=100,
            aval_cada=150, rss_max_mb=5000, log=print):
    torch.manual_seed(semente); random.seed(semente)
    torch.set_num_threads(4)
    base, d0 = GT.carregar(GT_PT if init == "pt" else init) if init and init != "aleatorio" else (None, None)
    bpe = base.bpe if base else GT.carregar(GT_PT)[0].bpe
    if base is None:
        cfg = dict(GT.carregar(GT_PT)[1]["config"]); modelo = G.Gerador(cfg); modelo.bpe = bpe
    else:
        modelo = base
    pad = G.esp(bpe.n_vocab, "<pad>")
    from . import e4_treino as E4
    opt = torch.optim.AdamW(modelo.parameters(), lr=lr, weight_decay=0.01)
    r = random.Random(semente)
    hist, melhor, passo, t0 = [], float("inf"), 0, time.time()
    limite = minutos * 60

    def val():
        return E4.perda_dev(modelo, ex_val, pad)

    os.makedirs(saida, exist_ok=True)
    while True:
        dec = time.time() - t0
        if dec > limite:
            motivo = "tempo"
            break
        modelo.train()
        itens = r.sample(ex_treino, min(lote_tam, len(ex_treino)))
        x, y, peso, pf = E4.lote(itens, pad)
        f = min(1.0, (passo + 1) / warmup) * 0.5 * (1 + math.cos(math.pi * min(1.0, dec / limite)))
        for g in opt.param_groups:
            g["lr"] = lr * max(0.05, f)
        l, _, _ = modelo.perda(x, y, pf, peso)
        opt.zero_grad(); l.backward()
        torch.nn.utils.clip_grad_norm_(modelo.parameters(), 1.0)
        opt.step(); passo += 1
        if passo % aval_cada == 0:
            ta = time.time()
            pv = val()
            rss = _rss_mb()
            hist.append({"passo": passo, "perda": float(l), "perda_val": pv, "seg": round(dec, 1), "rss_mb": rss})
            log(json.dumps(hist[-1]))
            melhor = min(melhor, pv)
            t0 += time.time() - ta      # a validação não consome o orçamento de treino
            if rss > rss_max_mb:
                motivo = "memoria"
                break
    pv = val()
    hist.append({"passo": passo, "perda_val": pv, "fim": motivo})
    melhor = min(melhor, pv)
    # avaliado no piloto: o ÚLTIMO checkpoint (sem seleção na validação, que também é o conjunto do piloto)
    GT.salvar(os.path.join(saida, "ultimo.pt"), modelo, bpe, semente=semente, hash_corpus=(d0 or {}).get("hash_corpus", "aleatorio"),
              passo=passo, historico=hist, extras={"perda_val": pv, "init": init or "aleatorio"})
    meta = {"passos": passo, "motivo_parada": motivo, "min_passos": min_passos, "interpretavel": passo >= min_passos and motivo == "tempo",
            "melhor_perda_val": melhor, "historico": hist, "init": init or "aleatorio", "semente": semente, "minutos": minutos}
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta


GT_PT = os.path.expanduser("~/.lia/modelo-proprio/pt-s-copia-r1/melhor.pt")


# ------------------------------------------------------------------ propositor neural
def propositor_modelo(modelo, n_amostras=6, temperatura=0.8, top_k=40, sem_feedback=False, semente=1):
    """Gera n_amostras (1 gulosa + amostras) condicionadas ao feedback atual; o runtime pega a 1ª ainda não tentada. Enquanto o feedback
    não muda, o runtime consome a fila do lote anterior e só chama de novo quando ela acaba (aí a semente da chamada é outra).
    sem_feedback (ablação): o modelo vê sempre o estado INICIAL (resultado de D), nunca o resultado das próprias tentativas — entrada
    da mesma distribuição do treino. Amostras com semente fixa por (tarefa, chamada) -> reprodutível."""
    bpe = modelo.bpe; nv = bpe.n_vocab
    chamadas, inicial = {}, {}

    def prop(t, ws, fb):
        if t["id"] not in inicial:
            inicial[t["id"]] = fb
        if sem_feedback:
            fb = inicial[t["id"]]
        k = chamadas.get(t["id"], 0); chamadas[t["id"]] = k + 1
        ids = ids_entrada(texto_contexto(t, fb), bpe)
        if len(ids) >= CTX - 8:
            return []
        g = torch.Generator().manual_seed(int.from_bytes(T._rng(semente, t["id"], k).randbytes(4), "big"))
        temps = [0.0] + [temperatura] * (n_amostras - 1)
        maxn = min(MAX_SAIDA[t["trilha"]], CTX - len(ids) - 1)
        outs = modelo.gerar_lote(ids, temps, maxn, parar={G.esp(nv, "<fim>")}, top_k=top_k, gerador_rng=g, prefixo_bidirecional=True)
        vistos, ops = set(), []
        for toks, lp, n in sorted(outs, key=lambda o: -o[1] / max(1, o[2])):
            if G.esp(nv, "<fim>") in toks:
                toks = toks[:toks.index(G.esp(nv, "<fim>"))]
            txt = bpe.decodificar([x for x in toks if x < nv])
            if txt in vistos:
                continue
            vistos.add(txt)
            ops.append(saida_para_op(t, txt))
        return ops
    return prop

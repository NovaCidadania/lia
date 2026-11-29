"""E4: treino supervisionado do gerador nas tarefas de função (e4_tarefas). Entrada [<pedido> … <codigo> … <saida>] é PREFIXO
(atenção bidirecional); a perda conta só os tokens da SAÍDA (função completa ou <nao_sei>, mais <fim>).
Inicialização: checkpoint pré-treinado da stdlib OU pesos aleatórios (mesma config e mesmo tokenizador, para comparação justa).
Seleção do melhor checkpoint pela TAXA DE RESOLVIDAS no DEV (geração gulosa + verificação), desempate pela perda de dev. Nunca olha cal/teste/cego."""
import json, math, os, random, time

import torch

from . import e4_avaliacao as A, gerador_modelo as G, gerador_treino as GT


def carregar_tarefas(d, parts=("treino", "dev", "cal", "teste", "teste_novo")):
    import hashlib
    man = json.load(open(os.path.join(d, "manifesto.json")))
    ds = {}
    for k in parts:
        ds[k] = [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))]
        if hashlib.sha256(json.dumps(ds[k], ensure_ascii=False, sort_keys=True).encode()).hexdigest() != man["particoes"][k]["hash"]:
            raise RuntimeError("partição %s não confere com o manifesto" % k)
    return ds, man


def codificar(t, bpe, ctx):
    ent, alvo = A.ids_entrada(t, bpe), A.ids_alvo(t, bpe)
    ids = ent + alvo
    return (ids, len(ent)) if len(ids) <= ctx + 1 else None


def lote(itens, pad):
    T = max(len(i) for i, _ in itens) - 1
    x = torch.full((len(itens), T), pad); y = torch.full((len(itens), T), pad); peso = torch.zeros((len(itens), T)); pf = torch.zeros(len(itens), dtype=torch.long)
    for b, (ids, P) in enumerate(itens):
        n = len(ids) - 1
        x[b, :n] = torch.tensor(ids[:-1]); y[b, :n] = torch.tensor(ids[1:]); peso[b, P - 1:n] = 1.0; pf[b] = P
    return x, y, peso, pf


@torch.no_grad()
def perda_dev(modelo, itens, pad, tam=16):
    modelo.eval(); s = n = 0.0
    for i in range(0, len(itens), tam):
        x, y, peso, pf = lote(itens[i:i + tam], pad)
        _, _, nll = modelo.perda(x, y, pf, peso)
        s += float((nll * peso).sum()); n += float(peso.sum())
    modelo.train()
    return s / max(n, 1)


def resolvidas_dev(modelo, tarefas, aval=A):
    """geração GULOSA (1 proposta) + regra do runtime + oráculo: o critério de seleção é a tarefa, não a perda.
    `aval` = módulo de avaliação (E4: e4_avaliacao; E5: e5_avaliacao).
    Conta só as tarefas SOLUCIONÁVEIS (corrigido em 2026-11-29: antes a abstenção correta nas tarefas fora do escopo entrava como
    "resolvida", e um modelo que só abstém marcava ~5–10 %; os relatórios finais do E4/E5 já contavam só as solucionáveis)."""
    ok = n = 0
    for i, t in enumerate(tarefas):
        if t["tipo"] == "nao_sei":
            continue
        d = aval.decidir(t, aval.propostas_modelo(modelo, t, n_amostras=0, semente=i))
        ok += d["resolvido"]; n += 1
    return ok / max(1, n)


def treinar(dados, saida, *, init=None, corpus=None, config="s", copia=True, semente=1, passos=4000, lote_tam=8, lr=3e-4, warmup=150,
            avaliar_cada=500, n_dev_gerar=120, paciencia=4, max_segundos=None, threads=None, log=print, aval=A, part_dev="dev"):
    """part_dev: partição usada para seleção (E5: 'dev_novo', famílias que o treino não tem)"""
    if threads:
        torch.set_num_threads(threads)
    ds, man = carregar_tarefas(dados, ("treino", part_dev))
    torch.manual_seed(semente); os.makedirs(saida, exist_ok=True)
    if init:
        modelo, d0 = GT.carregar(init); bpe = modelo.bpe; origem = {"init": os.path.abspath(init), "init_passo": d0["passo"], "hash_corpus": d0["hash_corpus"]}
        if modelo.config["copia"] != copia:
            raise RuntimeError("--sem-copia exige um checkpoint inicial sem cópia (ou pesos aleatórios)")
    else:
        _, bpe, mc = GT.carregar_corpus(corpus)
        modelo = G.Gerador(dict(G.CONFIGS[config], vocab=mc["tokenizador"]["vocab"], contexto=512, copia=copia, nome=config)); modelo.bpe = bpe
        origem = {"init": "aleatorio", "semente_init": semente, "hash_corpus": mc["hash_corpus"]}
    pad = G.esp(bpe.n_vocab, "<pad>"); ctx = modelo.config["contexto"]
    tr = [c for c in (codificar(t, bpe, ctx) for t in ds["treino"]) if c]
    dv = [c for c in (codificar(t, bpe, ctx) for t in ds[part_dev]) if c]
    dev_gerar = ds[part_dev][:n_dev_gerar]
    log(json.dumps({"parametros": modelo.n_parametros(), "treino_cabem": len(tr), "treino_total": len(ds["treino"]), "dev": len(dv), **origem}))
    dec = [p for p in modelo.parameters() if p.dim() >= 2]; nodec = [p for p in modelo.parameters() if p.dim() < 2]
    opt = torch.optim.AdamW([{"params": dec, "weight_decay": 0.1}, {"params": nodec, "weight_decay": 0.0}], lr=lr, betas=(0.9, 0.95))
    taxa = lambda p: lr * (p + 1) / warmup if p < warmup else lr * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, (p - warmup) / max(1, passos - warmup)))))  # noqa: E731
    melhor, ruins, motivo, t0, janela, hist, pf_ = (-1.0, float("inf")), 0, "passos", time.time(), [], [], 0
    extras = {"dados": man["hash_conjunto"], "particao_selecao": part_dev, **origem}
    modelo.train()
    with open(os.path.join(saida, "treino.jsonl"), "a") as arq:
        for p in range(passos):
            rng = random.Random("%s|%s" % (semente, p))
            x, y, peso, pf = lote([tr[rng.randrange(len(tr))] for _ in range(lote_tam)], pad)
            for g in opt.param_groups:
                g["lr"] = taxa(p)
            perda, _, _ = modelo.perda(x, y, pf, peso)
            if not torch.isfinite(perda):
                raise RuntimeError("perda não finita no passo %d" % p)
            opt.zero_grad(set_to_none=True); perda.backward(); torch.nn.utils.clip_grad_norm_(modelo.parameters(), 1.0); opt.step()
            janela.append(float(perda)); pf_ = p + 1
            if pf_ % avaliar_cada == 0 or pf_ == passos:
                pdv = perda_dev(modelo, dv, pad); te = time.time(); rdv = resolvidas_dev(modelo, dev_gerar, aval)
                reg = {"passo": pf_, "perda_treino": round(sum(janela) / len(janela), 4), "perda_dev": round(pdv, 4), "resolvidas_dev_guloso": round(rdv, 4),
                       "seg_gerar_dev": round(time.time() - te, 1), "t": round(time.time() - t0, 1), "rss_mb": round(GT.rss_mb())}
                janela = []; hist.append(reg); arq.write(json.dumps(reg) + "\n"); arq.flush(); log(json.dumps(reg))
                if (rdv, -pdv) > (melhor[0], -melhor[1]):
                    melhor, ruins = (rdv, pdv), 0
                    GT.salvar(os.path.join(saida, "melhor.pt"), modelo, bpe, semente=semente, hash_corpus=origem["hash_corpus"], passo=pf_, historico=hist,
                              extras=dict(extras, resolvidas_dev=rdv, perda_dev=pdv, e4=True))
                else:
                    ruins += 1
                if paciencia and ruins >= paciencia:
                    motivo = "parada_antecipada_dev"; break
            if max_segundos and time.time() - t0 >= max_segundos:
                motivo = "tempo"; break
    meta = GT.salvar(os.path.join(saida, "ultimo.pt"), modelo, bpe, semente=semente, hash_corpus=origem["hash_corpus"], passo=pf_, historico=hist,
                     otimizador=opt.state_dict(), extras=dict(extras, motivo_parada=motivo, e4=True))
    return {"motivo_parada": motivo, "passo_final": pf_, "melhor_resolvidas_dev": melhor[0], "melhor_perda_dev": melhor[1], "segundos": round(time.time() - t0, 1), "meta": meta}

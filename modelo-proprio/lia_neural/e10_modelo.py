"""E10: rede por CLÁUSULA (e ablações), linhas de base de palavras-chave (K) e de templates (T), busca e aleatório.
Todos devolvem `propor(visão) -> lista ordenada de itens` ({"interpretacao": ...} ou {"plano": ...}); o runtime (e10_runtime) valida,
compõe, executa e decide.

Rede: uma passada por cláusula. Entrada = [CLS] + cláusula em foco + (conector anterior + cláusula anterior) + sítios tipados +
relações dos visíveis + tentativas. Saídas: papel (3), relação (5), pertinência por sítio (sigmoide), valor por sítio (22) e valor
sem sítio (22, para cláusulas que não referem nada no código).
Variantes: completo, sem_pedido, sem_estado, sem_historico, sem_composicao (E10.md §4)."""
import collections, json, os, random, re, resource, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e9_modelo as MO9, e9_tarefas as T9, e10_tarefas as T

VERSAO = "lia-e10-modelo/1"
VARIANTES = ("completo", "sem_pedido", "sem_estado", "sem_historico", "sem_composicao")
MAX_CL, MAX_CTX, MAX_SITIOS, MAX_TENT = 40, 48, 40, 4
LIMITE_RSS_MB = 2048


# ------------------------------------------------------------------ visão e tokens
def visao_de_tarefa(t, sts, com_tentativa=False):
    """a mesma visão que o runtime entrega, montada da tarefa (treino/seleção offline)"""
    cls, cons = T.dividir(t["instrucao"])
    tent = t["historico_treino"][:1] if com_tentativa else []
    return {"instrucao": t["instrucao"], "clausulas": cls, "conectores": cons, "nome": t["nome"], "params": t["params"], "fonte": t["fonte"],
            "sitios": sts, "rel_original": t["rel_original"], "tentativas": [{"plano": x["plano"], "valido": x["valido"], "rel": x["rel"]} for x in tent]}


def _tk(s, ids, vocab):
    return MO9.tokens_instrucao(s, ids, vocab)


def feats_sitio(s, ids, n_tent, variante):
    if variante == "sem_estado":
        return ["<s>", "t:%d" % s["terco"]] + ["<pad>"] * 7
    h = 0 if variante == "sem_historico" else min(n_tent, 2)
    return ["<s>", "c:" + s["classe"], "a:" + s["atual"], MO9._tok_operando(s["esq"], ids), MO9._tok_operando(s["dir"], ids), "cmd:" + s["cmd"],
            "t:%d" % s["terco"], "not" if s["sob_not"] else "<pad>", "h:%d" % h]


def codificar(vis, j, vocab, variante):
    ids = MO9._ids(vis["fonte"])
    if variante == "sem_pedido":
        foco, ctx = ["<primeira>" if j == 0 else "<seguinte>"], []
    else:
        foco = _tk(vis["clausulas"][j], ids, vocab)[:MAX_CL]
        if variante == "sem_composicao":
            ctx = []
        elif j == 0:
            ctx = ["<inicio>"]
        else:
            ctx = (_tk(vis["conectores"][j - 1], ids, vocab) + ["<sep>"] + _tk(vis["clausulas"][j - 1], ids, vocab))[:MAX_CTX]
    por_sitio = {}
    for x in vis["tentativas"]:
        for e in (x["plano"].get("edicoes", []) if isinstance(x.get("plano"), dict) else []):
            if isinstance(e, dict) and isinstance(e.get("sitio"), int):
                por_sitio[e["sitio"]] = por_sitio.get(e["sitio"], 0) + 1
    sts = [feats_sitio(s, ids, por_sitio.get(s["i"], 0), variante) for s in vis["sitios"][:MAX_SITIOS]]
    if variante == "sem_estado":
        return {"foco": foco, "ctx": ctx, "sts": sts, "vis": [], "tent": []}
    tent = [] if variante == "sem_historico" else [MO9.feats_tentativa(x) for x in vis["tentativas"][-MAX_TENT:]]
    return {"foco": foco, "ctx": ctx, "sts": sts, "vis": [["<v>", "r:" + r] for r in vis["rel_original"]], "tent": tent}


def vocabulario(treino):
    cont = collections.Counter()
    for t in treino:
        ids = MO9._ids(t["fonte"])
        cls, cons = T.dividir(t["instrucao"])
        for s in cls + cons:
            cont.update(_tk(s, ids, None))
    texto = sorted(w for w, c in cont.items() if c >= 20 and not w.startswith("<"))
    base = ["<pad>", "<cls>", "<sep>", "<desc>", "<cx>", "<nbig>", "<s>", "<v>", "<t>", "not", "inv", "<inicio>", "<primeira>", "<seguinte>"]
    base += ["<id%d>" % i for i in range(MO9.N_ID)] + ["<n%d>" % i for i in range(11)]
    base += ["c:" + c for c in T9.CLASSES] + ["a:" + v for v in T.VALORES] + ["e:" + v for v in T.VALORES] + ["r:" + r for r in MO9.RELS]
    base += ["cmd:" + c for c in ("if", "while", "return", "for", "atrib", "outro")] + ["t:%d" % i for i in range(3)] + ["h:%d" % i for i in range(3)]
    return {"tokens": base + [w for w in texto if w not in base], "texto": texto}


# ------------------------------------------------------------------ rede
class RedeClausula(nn.Module):
    def __init__(self, n_tok, d=96, camadas=3, cabecas=4, ff=192, drop=0.1):
        super().__init__()
        self.d = d
        self.emb = nn.Embedding(n_tok, d, padding_idx=0)
        self.pos = nn.Embedding(MAX_CTX + 2, d)
        self.seg = nn.Embedding(5, d)                 # cls/foco, contexto, sítio, visível, tentativa
        self.idx_sitio = nn.Embedding(MAX_SITIOS, d)
        self.proj_sitio = nn.Linear(9 * d, d)
        self.proj_vis = nn.Linear(2 * d, d)
        self.proj_tent = nn.Linear(9 * d, d)
        self.enc = nn.TransformerEncoder(nn.TransformerEncoderLayer(d, cabecas, ff, drop, batch_first=True), camadas)
        self.papel = nn.Linear(d, len(T.PAPEIS))
        self.rel = nn.Linear(d, len(T.RELACOES))
        self.valor0 = nn.Linear(d, len(T.VALORES))
        self.memb = nn.Sequential(nn.Linear(2 * d, d), nn.GELU(), nn.Linear(d, 1))
        self.val = nn.Sequential(nn.Linear(2 * d, d), nn.GELU(), nn.Linear(d, len(T.VALORES)))

    def forward(self, lote):
        B = lote["foco"].shape[0]
        e = self.emb
        z = lambda n, v: torch.full((B, n), v, dtype=torch.long)  # noqa: E731
        cls = e(z(1, 1)) + self.seg(z(1, 0))
        Lf, Lc = lote["foco"].shape[1], lote["ctx"].shape[1]
        foco = e(lote["foco"]) + self.pos(torch.arange(Lf).clamp(max=MAX_CTX + 1))[None] + self.seg(z(Lf, 0))
        ctx = e(lote["ctx"]) + self.pos(torch.arange(Lc).clamp(max=MAX_CTX + 1))[None] + self.seg(z(Lc, 1))
        S = lote["sts"].shape[1]
        sts = self.proj_sitio(e(lote["sts"]).reshape(B, S, -1)) + self.idx_sitio(torch.arange(S))[None] + self.seg(z(S, 2))
        V, K = lote["vis"].shape[1], lote["tent"].shape[1]
        vis = self.proj_vis(e(lote["vis"]).reshape(B, V, -1)) + self.seg(z(V, 3)) if V else torch.zeros(B, 0, self.d)
        tent = self.proj_tent(e(lote["tent"]).reshape(B, K, -1)) + self.seg(z(K, 4)) if K else torch.zeros(B, 0, self.d)
        x = torch.cat([cls, foco, ctx, sts, vis, tent], 1)
        vazio = torch.zeros(B, 0, dtype=torch.bool)
        pad = torch.cat([torch.zeros(B, 1, dtype=torch.bool), lote["foco"] == 0, lote["ctx"] == 0, lote["sts"][:, :, 0] == 0,
                         lote["vis"][:, :, 0] == 0 if V else vazio, lote["tent"][:, :, 0] == 0 if K else vazio], 1)
        h = self.enc(x, src_key_padding_mask=pad)
        hc = h[:, 0]
        hs = h[:, 1 + Lf + Lc:1 + Lf + Lc + S]
        par = torch.cat([hc[:, None].expand(-1, S, -1), hs], -1)
        return {"papel": self.papel(hc), "rel": self.rel(hc), "valor0": self.valor0(hc), "memb": self.memb(par).squeeze(-1),
                "valor": self.val(par), "msk": lote["sts"][:, :, 0] == 0}


def _tensor(cods, idx):
    B = len(cods)
    g = lambda w: idx.get(w, idx["<desc>"])  # noqa: E731
    Lf = max(1, max(len(c["foco"]) for c in cods)); Lc = max(1, max(len(c["ctx"]) for c in cods))
    S = max(1, max(len(c["sts"]) for c in cods)); V = max(len(c["vis"]) for c in cods); K = max(len(c["tent"]) for c in cods)
    foco = torch.zeros(B, Lf, dtype=torch.long); ctx = torch.zeros(B, Lc, dtype=torch.long)
    sts = torch.zeros(B, S, 9, dtype=torch.long); vis = torch.zeros(B, V, 2, dtype=torch.long); tent = torch.zeros(B, K, 9, dtype=torch.long)
    for b, c in enumerate(cods):
        for i, w in enumerate(c["foco"]):
            foco[b, i] = g(w)
        for i, w in enumerate(c["ctx"]):
            ctx[b, i] = g(w)
        for i, f in enumerate(c["sts"]):
            sts[b, i] = torch.tensor([g(w) for w in f])
        for i, f in enumerate(c["vis"]):
            vis[b, i] = torch.tensor([g(w) for w in f])
        for i, f in enumerate(c["tent"]):
            tent[b, i] = torch.tensor([g(w) for w in f])
    return {"foco": foco, "ctx": ctx, "sts": sts, "vis": vis, "tent": tent}


def alvo(t, j):
    c = t["interp_ouro"]["clausulas"][j]
    return {"papel": T.PAPEIS.index(c["papel"]), "rel": T.RELACOES.index(c["relacao"]), "sitios": c["sitios"],
            "valor": T.VALORES.index(c["valor"]) if c["valor"] is not None else None}


def perda(out, alvos):
    L = F.cross_entropy(out["papel"], torch.tensor([a["papel"] for a in alvos])) + F.cross_entropy(out["rel"], torch.tensor([a["rel"] for a in alvos]))
    S = out["memb"].shape[1]
    y = torch.zeros(len(alvos), S)
    for b, a in enumerate(alvos):
        for s in a["sitios"]:
            y[b, s] = 1.0
    m = (~out["msk"]).float()
    L = L + (F.binary_cross_entropy_with_logits(out["memb"], y, reduction="none") * m).sum() / m.sum().clamp(min=1)
    bv = [b for b, a in enumerate(alvos) if a["valor"] is not None]
    if bv:
        L = L + F.cross_entropy(out["valor0"][torch.tensor(bv)], torch.tensor([alvos[b]["valor"] for b in bv]))
        pares = [(b, s) for b in bv for s in alvos[b]["sitios"]]
        if pares:
            bi = torch.tensor([p[0] for p in pares]); si = torch.tensor([p[1] for p in pares])
            L = L + F.cross_entropy(out["valor"][bi, si], torch.tensor([alvos[b]["valor"] for b, _ in pares]))
    return L


# ------------------------------------------------------------------ decodificação
def opcoes_clausula(out, b, j, n_sitios, k=6):
    """-> [(log-escore, cláusula)] sem máscara de classe; única máscara estrutural: `inicio` só na 1ª cláusula"""
    lp = F.log_softmax(out["papel"][b], -1)
    lr = out["rel"][b].clone()
    if j == 0:
        rel = "inicio"; slr = 0.0
    else:
        lr[0] = -1e9
        lr = F.log_softmax(lr, -1)
        ri = int(lr.argmax()); rel = T.RELACOES[ri]; slr = lr[ri].item()
    S = min(n_sitios, out["memb"].shape[1])
    m = torch.sigmoid(out["memb"][b, :S]).clamp(1e-6, 1 - 1e-6)
    lm, l1m = torch.log(m), torch.log(1 - m)
    tot0 = l1m.sum().item()
    conj = [tuple(i for i in range(S) if m[i] > 0.5)]
    for i in torch.topk(m, min(2, S)).indices.tolist() if S else []:
        if (i,) not in conj:
            conj.append((i,))
    lv0 = F.log_softmax(out["valor0"][b], -1)
    lv = F.log_softmax(out["valor"][b, :S], -1) if S else None
    ops = []
    for pi in torch.topk(lp, 2).indices.tolist():
        papel = T.PAPEIS[pi]
        if papel == "fora":
            ops.append((lp[pi].item() + slr + tot0, {"papel": "fora", "relacao": rel, "sitios": [], "valor": None})); continue
        for c in conj:
            sc = lp[pi].item() + slr + tot0 + sum(lm[i].item() - l1m[i].item() for i in c)
            if papel == "preservar":
                ops.append((sc, {"papel": "preservar", "relacao": rel, "sitios": list(c), "valor": None})); continue
            if not c:
                for vi in torch.topk(lv0, 2).indices.tolist():
                    ops.append((sc + lv0[vi].item(), {"papel": "editar", "relacao": rel, "sitios": [], "valor": T.VALORES[vi]}))
            elif len(c) == 1:
                for vi in torch.topk(lv[c[0]], 3).indices.tolist():
                    ops.append((sc + lv[c[0], vi].item(), {"papel": "editar", "relacao": rel, "sitios": list(c), "valor": T.VALORES[vi]}))
            else:
                vi = int(lv[list(c)].sum(0).argmax())
                ops.append((sc + lv[list(c), vi].mean().item(), {"papel": "editar", "relacao": rel, "sitios": list(c), "valor": T.VALORES[vi]}))
    ops.sort(key=lambda x: -x[0])
    return ops[:k]


def feixe(opcoes, largura=30):
    """produto das opções por cláusula, mantendo as `largura` melhores"""
    beam = [(0.0, [])]
    for ops in opcoes:
        beam = sorted(((s + so, cl + [c]) for s, cl in beam for so, c in ops), key=lambda x: -x[0])[:largura]
    return [{"versao": T.VERSAO_INTERP, "clausulas": cl} for _, cl in beam]


class Interpretador:
    def __init__(self, modelo, vocab, variante):
        self.m, self.vocab, self.variante = modelo, vocab, variante
        self.idx = {w: i for i, w in enumerate(vocab["tokens"])}
        self.texto = set(vocab["texto"])
        self.m.eval()

    def saidas(self, vis):
        cods = [codificar(vis, j, self.texto, self.variante) for j in range(len(vis["clausulas"]))]
        with torch.no_grad():
            return self.m(_tensor(cods, self.idx))

    def interpretacoes(self, vis):
        out = self.saidas(vis)
        n = min(len(vis["sitios"]), MAX_SITIOS)
        return feixe([opcoes_clausula(out, j, j, n) for j in range(len(vis["clausulas"]))])

    def propor(self, vis):
        return [{"interpretacao": it} for it in self.interpretacoes(vis)]


def _normal(it):
    return {"versao": it["versao"], "clausulas": [dict(c, sitios=sorted(c["sitios"])) for c in it["clausulas"]]}


def exatidao_offline(m, idx, texto, variante, ts, sts):
    """1ª interpretação (sem tentativas) contra o ouro: tarefa inteira e por componente"""
    m.eval()
    ac = collections.Counter()
    it = Interpretador.__new__(Interpretador)
    it.m, it.idx, it.texto, it.variante = m, idx, texto, variante
    for t, s in zip(ts, sts):
        vis = visao_de_tarefa(t, s)
        top = _normal(it.interpretacoes(vis)[0])
        ac["exata"] += top == t["interp_ouro"]
        for c, g in zip(top["clausulas"], t["interp_ouro"]["clausulas"]):
            ac["n_cl"] += 1
            for k in ("papel", "relacao", "sitios", "valor"):
                ac[k] += c[k] == g[k]
    n = max(1, len(ts)); nc = max(1, ac["n_cl"])
    return {"exata": round(ac["exata"] / n, 4), **{k: round(ac[k] / nc, 4) for k in ("papel", "relacao", "sitios", "valor")}}


def _rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def treinar(treino, dev, saida, *, variante, semente, passos=4000, lote=64, lr=2e-3, avaliar_cada=400, threads=2, limite_s=55 * 60, log=print):
    if os.path.exists(saida):
        raise SystemExit("%s já existe" % saida)
    os.makedirs(saida)
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    vocab = vocabulario(treino)
    idx = {w: i for i, w in enumerate(vocab["tokens"])}
    texto = set(vocab["texto"])
    sts_tr = [T9.sitios(t["fonte"]) for t in treino]
    sts_dv = [T9.sitios(t["fonte"]) for t in dev]
    ex = [(i, j) for i, t in enumerate(treino) for j, c in enumerate(t["interp_ouro"]["clausulas"]) if all(s < MAX_SITIOS for s in c["sitios"])]
    m = RedeClausula(len(vocab["tokens"]))
    opt = torch.optim.AdamW(m.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 200) * max(0.05, 1 - s / passos))
    r = random.Random(semente)
    melhor, hist, t0, perdas, abortado = -1.0, [], time.time(), [], None
    passo = 0
    for passo in range(1, passos + 1):
        m.train()
        bs = r.sample(ex, min(lote, len(ex)))
        cods, alvos = [], []
        for i, j in bs:
            vis = visao_de_tarefa(treino[i], sts_tr[i], r.random() < 0.5)
            cods.append(codificar(vis, j, texto, variante)); alvos.append(alvo(treino[i], j))
        L = perda(m(_tensor(cods, idx)), alvos)
        opt.zero_grad(); L.backward(); nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); sched.step()
        perdas.append(L.item())
        fim = time.time() - t0 > limite_s
        if passo % avaliar_cada == 0 or passo == passos or fim:
            exd = exatidao_offline(m, idx, texto, variante, dev, sts_dv)
            rss = _rss_mb()
            hist.append({"passo": passo, "perda": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4), "dev": exd,
                         "segundos": round(time.time() - t0, 1), "rss_mb": rss})
            log(json.dumps(hist[-1]))
            if exd["exata"] > melhor:
                melhor = exd["exata"]
                torch.save({"estado": m.state_dict(), "vocab": vocab, "variante": variante, "semente": semente, "passo": passo, "versao": VERSAO},
                           os.path.join(saida, "interp.pt"))
            if rss > LIMITE_RSS_MB:
                abortado = "rss %d MB > %d" % (rss, LIMITE_RSS_MB)
                break
        if fim:
            break
    return {"melhor_dev_exata": melhor, "historico": hist, "segundos": round(time.time() - t0, 1), "passos": passo, "abortado": abortado,
            "parametros": sum(p.numel() for p in m.parameters())}


def carregar(caminho):
    d = torch.load(caminho, weights_only=False)
    m = RedeClausula(len(d["vocab"]["tokens"]))
    m.load_state_dict(d["estado"])
    return Interpretador(m, d["vocab"], d["variante"]), d


# ------------------------------------------------------------------ linhas de base simples: palavras-chave (K) e templates (T)
TIPOS_VALOR = tuple(v for v in T.VALORES if not v.startswith("k")) + ("const", "nenhum")


def _nomes(txt, vis):
    ids = set(T9.identificadores(vis["fonte"])) - {vis["nome"]}
    return [w for w in re.findall(r"[A-Za-z_]\w*", txt) if w in ids]


def _numeros(txt):
    return [int(x) for x in re.findall(r"\b\d+\b", txt)]


def _resolver(vis, papel, classe, nomes, atual, desconhecido):
    """regra de resolução de sítios comum a K e T"""
    if papel == "fora" or desconhecido or classe is None:
        return []
    sts = vis["sitios"]
    if nomes:
        alvo = set(nomes)
        return [s["i"] for s in sts if s["classe"] == classe and {x for x in (s["esq"], s["dir"]) if x is not None} == alvo]
    if atual is not None:
        return [s["i"] for s in sts if s["classe"] == classe and s["atual"] == atual]
    return []


def _orientar_cmp(vis, sitios, valor, primeiro):
    """valor dito com o 1º operando citado à esquerda -> orientação do código (comparações)"""
    if valor in T9.SIMBOLO and T.CLASSE_VALOR.get(valor) == "cmp" and sitios and vis["sitios"][sitios[0]]["esq"] != primeiro:
        return {"menor": "maior", "menor_igual": "maior_igual", "maior": "menor", "maior_igual": "menor_igual"}.get(valor, valor)
    return valor


def _bow_cl(txt, con, vis):
    ids = MO9._ids(vis["fonte"])
    ws = ["<id>" if w.startswith("<id") else "<n>" if w.startswith("<n") else w for w in MO9.tokens_instrucao(txt, ids, None)]
    cw = ["c:" + w for w in (MO9.tokens_instrucao(con, ids, None) if con else ["<inicio>"])]
    return ws + [a + "_" + b for a, b in zip(ws, ws[1:])] + cw


def _vis_treino(t):
    return visao_de_tarefa(t, T9.sitios(t["fonte"]))


def _rotulos_clausula(t, j, vis):
    c = t["interp_ouro"]["clausulas"][j]; g = t["clausulas"][j]
    nums = _numeros(vis["clausulas"][j])
    tv = "nenhum" if c["valor"] is None else ("const" if c["valor"].startswith("k") else c["valor"])
    if T.CLASSE_VALOR.get(tv) == "cmp" and c["sitios"]:        # rótulo na ordem DITA (1º nome citado à esquerda), como a K orienta depois
        ns = _nomes(vis["clausulas"][j], vis)
        if ns and vis["sitios"][c["sitios"][0]]["esq"] != ns[0]:
            tv = FLIP_CMP.get(tv, tv)
    pos = None
    if c["valor"] is not None and c["valor"].startswith("k") and nums:
        v = int(c["valor"][1:])
        pos = "ultimo" if nums[-1] == v else "primeiro" if nums[0] == v else None
    atual = g["ref"]["atual"] if g.get("ref") and g["ref"]["modo"] == "atual" else None
    ta = "nenhum" if atual is None else ("const" if atual.startswith("k") else atual)
    classe = g["ref"]["classe"] if g.get("ref") else "nenhum"
    return {"papel": c["papel"], "rel": c["relacao"], "tv": tv, "pos": pos, "ta": ta, "classe": classe}


CLASSES_K = T9.CLASSES + ("nenhum",)
FLIP_CMP = {"menor": "maior", "menor_igual": "maior_igual", "maior": "menor", "maior_igual": "menor_igual"}


def treinar_palavras(treino, semente, max_ex=20000):
    xs, ys = [], collections.defaultdict(list)
    r = random.Random(semente)
    ex = [(t, j) for t in treino for j in range(len(t["interp_ouro"]["clausulas"]))]
    r.shuffle(ex)
    for t, j in ex[:max_ex]:
        vis = _vis_treino(t)
        xs.append(_bow_cl(vis["clausulas"][j], vis["conectores"][j - 1] if j else None, vis))
        for k, v in _rotulos_clausula(t, j, vis).items():
            ys[k].append(v)
    mod = {}
    for k, cls in (("papel", T.PAPEIS), ("rel", T.RELACOES), ("tv", TIPOS_VALOR), ("ta", TIPOS_VALOR), ("classe", CLASSES_K)):
        mod[k] = MO9._logreg(xs, [cls.index(y) for y in ys[k]], len(cls), semente)
    sel = [i for i, p in enumerate(ys["pos"]) if p is not None]
    mod["pos"] = MO9._logreg([xs[i] for i in sel], [("primeiro", "ultimo").index(ys["pos"][i]) for i in sel], 2, semente)
    mod["vocab"] = sorted({w for t in treino for w in re.findall(r"\w+", t["instrucao"].lower())})
    return mod


class Palavras:
    """K: BoW logístico por cláusula + regra de resolução de sítios"""
    def __init__(self, mod):
        self.mod = mod
        self.voc = set(mod["vocab"])

    def clausula(self, vis, j, k_val=3):
        txt = vis["clausulas"][j]
        x = _bow_cl(txt, vis["conectores"][j - 1] if j else None, vis)
        pp = MO9._prob(self.mod["papel"], x)
        papel = T.PAPEIS[pp.index(max(pp))]
        pr = MO9._prob(self.mod["rel"], x)
        rel = "inicio" if j == 0 else max(T.RELACOES[1:], key=lambda r_: pr[T.RELACOES.index(r_)])
        if papel == "fora":
            return [{"papel": "fora", "relacao": rel, "sitios": [], "valor": None}]
        ids = set(T9.identificadores(vis["fonte"]))
        desconhecido = any(w.lower() not in self.voc and w not in ids and not w.isdigit() for w in re.findall(r"[A-Za-z_]\w*", txt))
        nomes = _nomes(txt, vis); nums = _numeros(txt)
        pc = MO9._prob(self.mod["classe"], x)
        if papel == "preservar":
            classe = CLASSES_K[pc.index(max(pc))]
            return [{"papel": "preservar", "relacao": rel, "sitios": _resolver(vis, papel, None if classe == "nenhum" else classe, nomes, None, desconhecido),
                     "valor": None}]
        ptv = MO9._prob(self.mod["tv"], x)
        ordem = sorted(range(len(TIPOS_VALOR) - 1), key=lambda i: -ptv[i])
        pa = MO9._prob(self.mod["ta"], x)
        ta = TIPOS_VALOR[pa.index(max(pa))]
        pos = MO9._prob(self.mod["pos"], x)
        out = []
        for i in ordem[:k_val]:
            tv = TIPOS_VALOR[i]
            if tv == "const":
                if not nums:
                    continue
                iv = -1 if pos[1] >= pos[0] else 0
                valor = "k%d" % nums[iv] if 0 <= nums[iv] <= 10 else None
                if valor is None:
                    continue
                atual = None
                if not nomes and len(nums) >= 2:
                    a = nums[0] if iv == -1 else nums[-1]
                    atual = "k%d" % a if 0 <= a <= 10 else None
                classe = "const"
            else:
                valor, classe = tv, T.CLASSE_VALOR[tv]
                atual = ta if not nomes and ta not in ("nenhum", "const") and T.CLASSE_VALOR[ta] == classe else None
            sit = _resolver(vis, "editar", classe, nomes, atual, desconhecido)
            if nomes and classe == "cmp":
                valor = _orientar_cmp(vis, sit, valor, nomes[0])
            out.append({"papel": "editar", "relacao": rel, "sitios": sit, "valor": valor})
        return out or [{"papel": "editar", "relacao": rel, "sitios": [], "valor": "k0"}]

    def opcoes(self, vis):
        return [self.clausula(vis, j) for j in range(len(vis["clausulas"]))]

    def propor(self, vis):
        return _combinar(self.opcoes(vis))


def _combinar(opcoes, n=12):
    """1ª opção de cada cláusula; depois variações de uma cláusula por vez"""
    base = [o[0] for o in opcoes]
    its = [base]
    for j, o in enumerate(opcoes):
        for alt in o[1:]:
            its.append(base[:j] + [alt] + base[j + 1:])
    return [{"interpretacao": {"versao": T.VERSAO_INTERP, "clausulas": [dict(c) for c in cl]}} for cl in its[:n]]


def _normalizar(tokens):
    """placeholders por ordem de aparição: nomes do código <A>,<B>..., números <N1>..., resto igual"""
    out, mapa, nn_ = [], {}, 0
    for w in tokens:
        if w.startswith("<id"):
            if w not in mapa:
                mapa[w] = "<%s>" % "ABCDEFGH"[min(len(mapa), 7)]
            out.append(mapa[w])
        elif w.startswith("<n") and w not in ("<nbig>",):
            nn_ += 1
            out.append("<N%d>" % nn_)
        else:
            out.append(w)
    return tuple(out)


def _toks_cl(txt, vis, vocab):
    return MO9.tokens_instrucao(txt, MO9._ids(vis["fonte"]), vocab)


def treinar_templates(treino):
    cont = collections.Counter()
    for t in treino:
        ids = MO9._ids(t["fonte"])
        for x in T.dividir(t["instrucao"])[0]:
            cont.update(w for w in MO9.tokens_instrucao(x, ids, None) if not w.startswith("<"))
    vocab = {w for w, c in cont.items() if c >= 3}            # vocabulário natural do parser (nomes desconhecidos raros viram <desc>)
    tab = collections.defaultdict(collections.Counter)
    cons = collections.defaultdict(collections.Counter)
    for t in treino:
        vis = _vis_treino(t)
        ids_inv = {v: k for k, v in MO9._ids(t["fonte"]).items()}
        for j, (txt, g) in enumerate(zip(vis["clausulas"], t["clausulas"])):
            c = t["interp_ouro"]["clausulas"][j]
            if j:
                cons[vis["conectores"][j - 1]][c["relacao"]] += 1
            tk = _toks_cl(txt, vis, vocab)
            nt = _normalizar(tk)
            nomes_ord = []
            for w in tk:
                if w.startswith("<id") and w not in nomes_ord:
                    nomes_ord.append(w)
            ph = {ids_inv.get(int(w[3:-1]), w): "<%s>" % "ABCDEFGH"[min(i, 7)] for i, w in enumerate(nomes_ord)}
            nums = [int(w[2:-1]) for w in tk if w.startswith("<n") and w != "<nbig>"]
            ref = g.get("ref")
            abs_ref = None
            if ref:
                if ref["modo"] == "operandos":
                    abs_ref = {"modo": "operandos", "classe": ref["classe"], "operandos": sorted(ph.get(o, "<desc>") for o in ref["operandos"])}
                else:
                    a = ref["atual"]
                    if a.startswith("k") and int(a[1:]) in nums:
                        a = "N%d" % (len(nums) - nums[::-1].index(int(a[1:])))
                    abs_ref = {"modo": "atual", "classe": ref["classe"], "atual": a}
            v = c["valor"]
            if v is not None and v.startswith("k") and int(v[1:]) in nums:
                v = "N%d" % (len(nums) - nums[::-1].index(int(v[1:])))
            if v is not None and T.CLASSE_VALOR.get(v) == "cmp" and c["sitios"] and ref and ref["modo"] == "operandos":
                s = T9.sitios(t["fonte"])[c["sitios"][0]]
                primeiro = next((ids_inv.get(int(w[3:-1])) for w in tk if w.startswith("<id") and ids_inv.get(int(w[3:-1])) != t["nome"]), None)
                if primeiro is not None and s["esq"] != primeiro:
                    v = {"menor": "maior", "menor_igual": "maior_igual", "maior": "menor", "maior_igual": "menor_igual"}.get(v, v)
            tab[nt][json.dumps({"papel": c["papel"], "ref": abs_ref, "valor": v}, sort_keys=True)] += 1
    return {"vocab": sorted(vocab), "templates": {" ".join(k): dict(v) for k, v in tab.items()}, "conectores": {k: dict(v) for k, v in cons.items()}}


class Templates:
    """T: template exato ou o mais longo contido na cláusula (do treino) -> interpretação abstrata majoritária; sem template, K"""
    def __init__(self, mod, palavras):
        self.vocab = set(mod["vocab"])
        self.tab = {tuple(k.split(" ")): max(v.items(), key=lambda x: x[1])[0] for k, v in mod["templates"].items()}
        self.cons = {k: max(v.items(), key=lambda x: x[1])[0] for k, v in mod["conectores"].items()}
        self.maxlen = max(len(k) for k in self.tab)
        self.K = palavras
        self.usou_template = 0

    def _casar(self, tk):
        for L in range(min(len(tk), self.maxlen), 2, -1):
            for i in range(0, len(tk) - L + 1):
                span = tk[i:i + L]
                a = self.tab.get(_normalizar(span))
                if a is not None:
                    return span, json.loads(a)
        return None, None

    def clausula(self, vis, j):
        k_ops = self.K.clausula(vis, j)
        rel = "inicio" if j == 0 else self.cons.get(vis["conectores"][j - 1], k_ops[0]["relacao"])
        if rel == "inicio" and j:
            rel = k_ops[0]["relacao"]
        tk = _toks_cl(vis["clausulas"][j], vis, self.vocab)
        span, a = self._casar(tk)
        if a is None:
            return [dict(o, relacao=rel) for o in k_ops]
        self.usou_template += 1
        ids_inv = {v: k for k, v in MO9._ids(vis["fonte"]).items()}
        ordem, nums = [], []
        for w in span:
            if w.startswith("<id") and w not in ordem:
                ordem.append(w)
            if w.startswith("<n") and w != "<nbig>":
                nums.append(int(w[2:-1]))
        bind = {"<%s>" % "ABCDEFGH"[min(i, 7)]: ids_inv.get(int(w[3:-1])) for i, w in enumerate(ordem)}
        num = lambda x: ("k%d" % nums[int(x[1:]) - 1]) if isinstance(x, str) and x.startswith("N") and int(x[1:]) <= len(nums) else x  # noqa: E731
        papel = a["papel"]
        if papel == "fora":
            return [{"papel": "fora", "relacao": rel, "sitios": [], "valor": None}]
        ref = a["ref"]
        sit = []
        if ref:
            if ref["modo"] == "operandos":
                ops = [bind.get(o) for o in ref["operandos"]]
                sit = [] if None in ops or "<desc>" in ref["operandos"] else _resolver(vis, papel, ref["classe"], ops, None, False)
            else:
                sit = _resolver(vis, papel, ref["classe"], [], num(ref["atual"]), False)
        v = num(a["valor"])
        if v is not None and T.CLASSE_VALOR.get(v) == "cmp" and sit and ref and ref["modo"] == "operandos":
            prim = next((n for n in (bind.get("<%s>" % x) for x in "ABCDEFGH") if n is not None and n != vis["nome"]), None)
            v = _orientar_cmp(vis, sit, v, prim)
        if v is not None and v not in T.VALORES:
            v = k_ops[0]["valor"] if papel == "editar" else None
        if papel == "preservar":
            v = None
        return [{"papel": papel, "relacao": rel, "sitios": sit, "valor": v}] + [dict(o, relacao=rel) for o in k_ops if o["papel"] == papel][:2]

    def propor(self, vis):
        return _combinar([self.clausula(vis, j) for j in range(len(vis["clausulas"]))])


# ------------------------------------------------------------------ busca e aleatório (sem interpretação)
def busca(freq):
    p9 = MO9.busca(freq)
    return lambda vis: [{"plano": p} for p in p9(vis)]


def aleatorio(vis):
    return [{"plano": p} for p in MO9.aleatorio(vis)]


def tabela_frequencia10(treino):
    c = collections.Counter()
    for t in treino:
        for e in (t["plano_ouro"] or {"edicoes": []})["edicoes"]:
            c[e["valor"]] += 1
    return dict(c)

"""E8: codificador de intenção (Transformer pequeno do zero), classificador de compatibilidade (intenção × candidato) e a linha de base
de palavras-chave. Nada aqui executa candidatos: a ordem sai só do texto do pedido e da análise estática do patch."""
import json, math, os, random, re, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import agente_runtime as R, e8_intencao as I

VERSAO = "lia-e8-modelo/1"
ESP = ["<pad>", "<unk>", "<id>"]
MAXLEN = 48
CAMPOS_PTR = ("alvo", "op1", "op2", "lim")


# ------------------------------------------------------------------ texto
def tokens(instr):
    return re.findall(r"\w+|[^\w\s]", instr)


def codificar(instr, fonte, vocab):
    """-> ids, marcador (0 palavra, 1 nome do código, 2 número), tokens originais"""
    nomes = set(re.findall(r"[A-Za-z_]\w*", fonte))
    toks = tokens(instr)[:MAXLEN]
    ids, marc = [], []
    for w in toks:
        if w in nomes:
            ids.append(vocab["<id>"]); marc.append(1)
        else:
            ids.append(vocab.get(w.lower(), vocab["<unk>"])); marc.append(2 if w.isdigit() else 0)
    return ids, marc, toks


def vocabulario(treino):
    v = {w: i for i, w in enumerate(ESP)}
    for t in treino:
        nomes = set(re.findall(r"[A-Za-z_]\w*", t["fonte"]))
        for w in tokens(t["instrucao"]):
            if w not in nomes and w.lower() not in v:
                v[w.lower()] = len(v)
    return v


def alvos_ptr(t, toks):
    """posições-ouro de cada ponteiro (conjunto; vazio = nulo)"""
    it = t["intencao"]; ops = it["operandos"]
    pos = lambda x: {i for i, w in enumerate(toks) if w == x}  # noqa: E731
    return {"alvo": pos(it["alvo"]), "op1": pos(ops[0]), "op2": pos(ops[1]) if len(ops) > 1 else set(),
            "lim": pos(str(it["limite"])) if it["limite"] is not None else set()}


# ------------------------------------------------------------------ codificador
class Codificador(nn.Module):
    def __init__(self, n_vocab, d=64, camadas=2, cabecas=4, ff=128, dropout=0.1):
        super().__init__()
        self.config = dict(n_vocab=n_vocab, d=d, camadas=camadas, cabecas=cabecas, ff=ff, dropout=dropout)
        self.emb = nn.Embedding(n_vocab, d); self.pos = nn.Embedding(MAXLEN, d); self.marc = nn.Embedding(3, d)
        cam = nn.TransformerEncoderLayer(d, cabecas, ff, dropout, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, camadas, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.op = nn.Linear(d, len(I.OPS))
        self.q = nn.Parameter(torch.randn(len(CAMPOS_PTR), d) * 0.1)
        self.ptr = nn.Linear(d, d)
        self.nulo = nn.Linear(d, len(CAMPOS_PTR))

    def forward(self, ids, marc, mask):
        B, L = ids.shape
        h = self.emb(ids) + self.pos(torch.arange(L)[None]) + self.marc(marc)
        h = self.norm(self.enc(h, src_key_padding_mask=~mask))
        m = mask.float()[..., None]
        g = (h * m).sum(1) / m.sum(1).clamp(min=1)
        op = self.op(g)
        k = self.ptr(h)                                                   # [B, L, d]
        lp = torch.einsum("cd,bld->bcl", self.q, k) / math.sqrt(k.shape[-1])
        lp = lp.masked_fill(~mask[:, None, :], -1e9)
        lp = torch.cat([lp, self.nulo(g)[..., None]], -1)                # última posição = nulo
        return op, lp


def _lote(itens):
    L = max(len(x[0]) for x in itens)
    ids = torch.zeros(len(itens), L, dtype=torch.long); marc = torch.zeros_like(ids); mask = torch.zeros(len(itens), L, dtype=torch.bool)
    for i, (a, b, *_r) in enumerate(itens):
        ids[i, :len(a)] = torch.tensor(a); marc[i, :len(b)] = torch.tensor(b); mask[i, :len(a)] = True
    return ids, marc, mask


def preparar(ts, vocab):
    out = []
    for t in ts:
        ids, marc, toks = codificar(t["instrucao"], t["fonte"], vocab)
        out.append((ids, marc, toks, I.OPS.index(t["intencao"]["operacao"]), alvos_ptr(t, toks)))
    return out


def perda(modelo, itens):
    ids, marc, mask = _lote(itens)
    op, lp = modelo(ids, marc, mask)
    l = F.cross_entropy(op, torch.tensor([x[3] for x in itens]))
    lsm = F.log_softmax(lp, -1); L = ids.shape[1]
    for c, campo in enumerate(CAMPOS_PTR):
        alvo = torch.zeros(len(itens), L + 1, dtype=torch.bool)
        for i, x in enumerate(itens):
            ps = x[4][campo]
            if ps:
                alvo[i, list(ps)] = True
            else:
                alvo[i, L] = True
        l = l + -(lsm[:, c].masked_fill(~alvo, -1e9).logsumexp(-1)).mean()
    return l


@torch.no_grad()
def decodificar(modelo, vocab, instr, fonte, nome, pedido):
    """-> intenção (dict no esquema) — pode ser inválida; quem chama valida"""
    modelo.eval()
    ids, marc, toks = codificar(instr, fonte, vocab)
    op, lp = modelo(*_lote([(ids, marc)]))
    o = I.OPS[int(op[0].argmax())]
    L = len(toks)
    pega = lambda c: None if int(lp[0, c].argmax()) == L else toks[int(lp[0, c].argmax())]  # noqa: E731
    alvo, a1, a2, lim = (pega(c) for c in range(4))
    ops = [a1] if o == "usar_constante" else [a1, a2]
    limite = int(lim) if (o == "usar_constante" and lim is not None and lim.isdigit()) else (None if o != "usar_constante" else lim)
    return {"alvo": alvo, "operacao": o, "operandos": ops, "limite": limite, "exemplos": I.exemplos_do_pedido(pedido, nome)}


def exatidao(intencoes, ts):
    """exatidão por campo (forma canônica) e taxa de intenções válidas"""
    n = len(ts); c = dict(operacao=0, operandos=0, limite=0, alvo=0, exemplos=0, exata=0, valida=0)
    for it, t in zip(intencoes, ts):
        g = t["intencao"]
        ok, _ = I.validar(it, {"fonte": t["fonte"], "nome": t["nome"]})
        c["valida"] += ok
        if ok:
            cp, cg = I.canonica(it), I.canonica(g)
            c["operacao"] += cp[0] == cg[0]; c["operandos"] += cp[1] == cg[1]; c["limite"] += cp[2] == cg[2]
            c["exata"] += cp == cg
        c["alvo"] += it.get("alvo") == g["alvo"]; c["exemplos"] += it.get("exemplos") == g["exemplos"]
    return {k: round(v / max(1, n), 4) for k, v in c.items()} | {"n": n}


def treinar_codificador(treino, dev, saida, *, semente, passos=3000, lote=64, lr=2e-3, avaliar_cada=200, threads=2, log=print):
    if os.path.exists(os.path.join(saida, "codificador.pt")):
        raise SystemExit("%s já tem checkpoint: um diretório por rodada" % saida)
    os.makedirs(saida, exist_ok=True)
    torch.set_num_threads(threads); torch.manual_seed(semente); r = random.Random(semente)
    vocab = vocabulario(treino)
    tr = preparar(treino, vocab)
    m = Codificador(len(vocab))
    opt = torch.optim.AdamW(m.parameters(), lr=lr, weight_decay=0.01)
    taxa = lambda p: lr * min(1.0, (p + 1) / 100) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * p / passos)))  # noqa: E731
    hist, melhor, t0 = [], -1.0, time.time()
    for p in range(passos + 1):
        if p % avaliar_cada == 0 or p == passos:
            its = [decodificar(m, vocab, t["instrucao"], t["fonte"], t["nome"], t["pedido"]) for t in dev]
            ex = exatidao(its, dev); m.train()
            reg = {"passo": p, "dev_exata": ex["exata"], "dev_operacao": ex["operacao"], "dev_operandos": ex["operandos"], "t": round(time.time() - t0, 1)}
            hist.append(reg); log(json.dumps(reg))
            if ex["exata"] > melhor:
                melhor = ex["exata"]
                torch.save({"estado": m.state_dict(), "config": m.config, "vocab": vocab, "passo": p, "semente": semente, "versao": VERSAO, "historico": hist},
                           os.path.join(saida, "codificador.pt"))
        if p == passos:
            break
        for g in opt.param_groups:
            g["lr"] = taxa(p)
        m.train()
        l = perda(m, r.sample(tr, min(lote, len(tr))))
        opt.zero_grad(); l.backward(); nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step()
    return {"melhor_dev_exata": melhor, "historico": hist, "segundos": round(time.time() - t0, 1)}


def carregar_codificador(caminho):
    d = torch.load(caminho, map_location="cpu", weights_only=False)
    m = Codificador(**d["config"]); m.load_state_dict(d["estado"]); m.eval()
    return m, d["vocab"], d


# ------------------------------------------------------------------ compatibilidade intenção × candidato
TRACOS = ("vies", "classe_ok", "operador_ok", "semantica_ok", "operandos_na_linha", "limite_ok", "fora_do_esquema")


def tracos(it, a):
    op, ops, lim = it["operacao"], it["operandos"], it["limite"]
    cl = I.CLASSE[op]
    sem = False
    if a["classe"] == cl:
        if cl == "cmp":
            sem = (a["op"] == op and [a["esq"], a["dir"]] == ops) or (a["op"] == I.FLIP[op] and [a["dir"], a["esq"]] == ops)
        elif cl in ("arit", "minmax"):
            sem = a["op"] == op and ([a["esq"], a["dir"]] == ops or (op in I.COMUTATIVAS and sorted([a["esq"] or "", a["dir"] or ""]) == sorted(ops)))
        else:
            sem = a["esq"] == ops[0] and a["novo"] == str(lim)
    na_linha = set(a["nomes"]) | {a["esq"], a["dir"]}
    return [1.0, float(a["classe"] == cl), float(a["op"] == op), float(sem), sum(o in na_linha for o in ops) / len(ops),
            float(a["classe"] == "const" and lim is not None and a["novo"] == str(lim)), float(a["classe"] == "outra")]


def treinar_compat(treino, *, semente, passos=300, lr=0.1, n_max=3000):
    """regressão logística (softmax por tarefa sobre os candidatos enumerados) com a intenção-ouro do treino"""
    torch.manual_seed(semente)
    ts = random.Random(semente).sample(treino, min(n_max, len(treino)))
    X, Y = [], []
    for t in ts:
        ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
        ids = [c["id"] for c in cands]
        if t["correto"] in ids:
            X.append([tracos(t["intencao"], I.analisar(t["fonte"], c)) for c in ids]); Y.append(ids.index(t["correto"]))
    n, C = len(X), max(len(x) for x in X)
    Xt = torch.zeros(n, C, len(TRACOS)); M = torch.zeros(n, C, dtype=torch.bool)
    for i, x in enumerate(X):
        Xt[i, :len(x)] = torch.tensor(x); M[i, :len(x)] = True
    Yt = torch.tensor(Y)
    w = torch.zeros(len(TRACOS), requires_grad=True)
    opt = torch.optim.Adam([w], lr=lr)
    for _ in range(passos):
        l = F.cross_entropy((Xt @ w).masked_fill(~M, -1e9), Yt)
        opt.zero_grad(); l.backward(); opt.step()
    top1 = float(((Xt @ w).masked_fill(~M, -1e9).argmax(1) == Yt).float().mean())
    return {"pesos": dict(zip(TRACOS, [round(float(v), 4) for v in w])), "perda": round(float(l), 4), "n": n, "top1_treino_ouro": round(top1, 4)}


def escore_compat(pesos, it, a):
    return sum(pesos[k] * v for k, v in zip(TRACOS, tracos(it, a)))


# ------------------------------------------------------------------ linha de base de palavras-chave
def _bow(instr, fonte):
    nomes = set(re.findall(r"[A-Za-z_]\w*", fonte))
    ws = ["<id>" if w in nomes else "<num>" if w.isdigit() else w.lower() for w in tokens(instr)]
    return set(ws) | {a + " " + b for a, b in zip(ws, ws[1:])}


def treinar_palavras(treino, *, semente, epocas=5, lr=0.5):
    """classificador linear de saco de palavras (uni e bigramas) para a operação"""
    r = random.Random(semente)
    feats = sorted({f for t in treino for f in _bow(t["instrucao"], t["fonte"])})
    idx = {f: i for i, f in enumerate(feats)}
    W = torch.zeros(len(feats), len(I.OPS), requires_grad=True); b = torch.zeros(len(I.OPS), requires_grad=True)
    opt = torch.optim.Adam([W, b], lr=0.05)
    dados = [([idx[f] for f in _bow(t["instrucao"], t["fonte"])], I.OPS.index(t["intencao"]["operacao"])) for t in treino]
    for _ in range(epocas):
        r.shuffle(dados)
        for i in range(0, len(dados), 64):
            lt = dados[i:i + 64]
            logit = torch.stack([W[f].sum(0) + b for f, _ in lt])
            l = F.cross_entropy(logit, torch.tensor([y for _, y in lt]))
            opt.zero_grad(); l.backward(); opt.step()
    return {"feats": feats, "W": W.detach().tolist(), "b": b.detach().tolist()}


def intencao_palavras(kw, instr, fonte, nome, pedido):
    idx = {f: i for i, f in enumerate(kw["feats"])}
    W, b = torch.tensor(kw["W"]), torch.tensor(kw["b"])
    fs = [idx[f] for f in _bow(instr, fonte) if f in idx]
    o = I.OPS[int((W[fs].sum(0) + b).argmax())]
    nomes = set(re.findall(r"[A-Za-z_]\w*", fonte)) - {nome}
    cit = []
    for w in tokens(instr):
        if (w in nomes or w.isdigit()) and w not in cit:
            cit.append(w)
    nums = [w for w in tokens(instr) if w.isdigit()]
    if o == "usar_constante":
        ops = [w for w in cit if not w.isdigit()][:1]; lim = int(nums[-1]) if nums else None
    else:
        ops = cit[:2]; lim = None
    return {"alvo": nome, "operacao": o, "operandos": ops, "limite": lim, "exemplos": I.exemplos_do_pedido(pedido, nome)}


# ------------------------------------------------------------------ priorizadores para o runtime
def ordem_intencao(intencao_de, pesos, desempate, nome="intencao"):
    """priorizador: intenção (validada) → escore de compatibilidade por candidato; empate → ordem de `desempate(ctx, cands)`.
    Intenção inválida: ordem vazia (o runtime não tenta nada e se abstém) — saída inválida nunca vira patch."""
    def priorizar(ctx, cands):
        it = intencao_de(ctx)
        ok, mot = I.validar(it, {"fonte": ctx["fonte"], "nome": ctx["nome"]})
        if not ok:
            return [], {"criterio": nome, "intencao": it, "invalida": mot}
        base, _ = desempate(ctx, cands)
        rk = {c["id"]: i for i, c in enumerate(base)}
        sc = {c["id"]: escore_compat(pesos, it, I.analisar(ctx["fonte"], c["id"])) for c in cands}
        ordem = sorted(cands, key=lambda c: (-round(sc[c["id"]], 6), rk.get(c["id"], len(rk))))
        return ordem, {"criterio": nome, "intencao": it, "escore_topo": round(sc[ordem[0]["id"]], 4) if ordem else None}
    return priorizar


def intencao_neural(modelo, vocab):
    return lambda ctx: decodificar(modelo, vocab, I.instrucao(ctx["pedido"]), ctx["fonte"], ctx["nome"], ctx["pedido"])


def ordem_aleatoria(ctx, cands):
    r = random.Random(R._h([ctx["fonte"], ctx["pedido"]]))
    o = list(cands); r.shuffle(o)
    return o, {"criterio": "aleatorio"}

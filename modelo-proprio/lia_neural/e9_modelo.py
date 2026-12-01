"""E9: rede de PLANOS de ações tipadas (e ablações), linha de base de regras/palavras-chave, busca por frequência e ordem aleatória.
Todos devolvem `propor(visão) -> lista ordenada de planos`; quem valida, aplica, executa e decide é o runtime (e9_runtime).

Rede: encoder Transformer sobre [CLS] + instrução + [SEP] + um vetor por sítio tipado + um vetor por caso visível + um vetor por tentativa.
Cabeças: decisão (editar1, editar2, pedir_contexto, abster), ponteiro de sítio por posição de edição e valor (22) dado o sítio.
Decodificação SEM máscara de validade (classe incompatível é possível e o runtime rejeita).
Ablações (treinadas do zero, mesmo orçamento): `sem_texto` (sem a instrução) e `sem_estado` (sítio = só posição/terço; sem visíveis nem tentativas)."""
import json, math, os, random, re, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e9_tarefas as T

VERSAO = "lia-e9-modelo/1"
DEC = ("editar1", "editar2", "pedir_contexto", "abster")
MAX_INSTR, MAX_SITIOS, MAX_TENT, N_ID = 64, 40, 4, 16
RELS = ("ok", "menor", "maior", "difere", "erro")
VARIANTES = ("completo", "sem_texto", "sem_estado")


# ------------------------------------------------------------------ tokens
def _ids(fonte):
    return {n: i for i, n in enumerate(T.identificadores(fonte))}


def _tok_operando(x, ids):
    if x is None:
        return "<cx>"
    if x in ids:
        return "<id%d>" % min(ids[x], N_ID - 1)
    if re.match(r"^-?\d+$", x):
        return "<n%d>" % int(x) if 0 <= int(x) <= 10 else "<nbig>"
    return "<cx>"


def tokens_instrucao(instr, ids, vocab=None):
    out = []
    for w in re.findall(r"[A-Za-zÀ-ú_]\w*|\d+|[;:.,]", instr):
        if w in ids:
            out.append("<id%d>" % min(ids[w], N_ID - 1))
        elif w.isdigit():
            out.append("<n%d>" % int(w) if int(w) <= 10 else "<nbig>")
        else:
            lw = w.lower()
            out.append(lw if vocab is None or lw in vocab else "<desc>")
    return out[:MAX_INSTR]


def feats_sitio(s, ids, n_tent, variante):
    if variante == "sem_estado":
        return ["<s>", "t:%d" % s["terco"], "<pad>", "<pad>", "<pad>", "<pad>", "<pad>", "<pad>", "<pad>"]
    return ["<s>", "c:" + s["classe"], "a:" + s["atual"], _tok_operando(s["esq"], ids), _tok_operando(s["dir"], ids), "cmd:" + s["cmd"],
            "t:%d" % s["terco"], "not" if s["sob_not"] else "<pad>", "h:%d" % min(n_tent, 2)]


def feats_tentativa(x):
    eds = x["plano"].get("edicoes", []) if isinstance(x.get("plano"), dict) else []
    v = [("e:" + e["valor"]) if isinstance(e, dict) and e.get("valor") in T.VALORES else "<pad>" for e in eds[:2]] + ["<pad>"] * (2 - len(eds[:2]))
    rel = list(x["rel"]) + ["<pad>"] * (5 - len(x["rel"]))
    return ["<t>"] + v + ["r:" + r if r != "<pad>" else r for r in rel[:5]] + ["inv" if not x["valido"] else "<pad>"]


def codificar(vis, vocab_texto, variante):
    """visão do runtime -> dict de listas de tokens (texto, sítios, visíveis, tentativas)"""
    ids = _ids(vis["fonte"])
    txt = [] if variante == "sem_texto" else tokens_instrucao(vis["instrucao"], ids, vocab_texto)
    tent = vis["tentativas"][-MAX_TENT:]
    por_sitio = {}
    for x in vis["tentativas"]:
        for e in (x["plano"].get("edicoes", []) if isinstance(x.get("plano"), dict) else []):
            if isinstance(e, dict) and isinstance(e.get("sitio"), int):
                por_sitio[e["sitio"]] = por_sitio.get(e["sitio"], 0) + 1
    sts = [feats_sitio(s, ids, por_sitio.get(s["i"], 0), variante) for s in vis["sitios"][:MAX_SITIOS]]
    if variante == "sem_estado":
        return {"txt": txt, "sts": sts, "vis": [], "tent": []}
    return {"txt": txt, "sts": sts, "vis": [["<v>", "r:" + r] for r in vis["rel_original"]], "tent": [feats_tentativa(x) for x in tent]}


def vocabulario(treino):
    cont = {}
    for t in treino:
        for w in tokens_instrucao(t["instrucao"], _ids(t["fonte"])):
            cont[w] = cont.get(w, 0) + 1
    texto = sorted(w for w, c in cont.items() if c >= 20 and not w.startswith("<"))
    base = ["<pad>", "<cls>", "<sep>", "<desc>", "<cx>", "<nbig>", "<s>", "<v>", "<t>", "not", "inv"]
    base += ["<id%d>" % i for i in range(N_ID)] + ["<n%d>" % i for i in range(11)]
    base += ["c:" + c for c in T.CLASSES] + ["a:" + v for v in T.VALORES] + ["e:" + v for v in T.VALORES] + ["r:" + r for r in RELS]
    base += ["cmd:" + c for c in ("if", "while", "return", "for", "atrib", "outro")] + ["t:%d" % i for i in range(3)] + ["h:%d" % i for i in range(3)]
    return {"tokens": base + [w for w in texto if w not in base], "texto": texto}


# ------------------------------------------------------------------ rede
class RedePlanos(nn.Module):
    def __init__(self, n_tok, d=96, camadas=3, cabecas=4, ff=192, drop=0.1):
        super().__init__()
        self.d = d
        self.emb = nn.Embedding(n_tok, d, padding_idx=0)
        self.pos = nn.Embedding(MAX_INSTR + 2, d)
        self.seg = nn.Embedding(5, d)                     # cls/texto, sítio, visível, tentativa, sep
        self.idx_sitio = nn.Embedding(MAX_SITIOS, d)
        self.proj_sitio = nn.Linear(9 * d, d)
        self.proj_vis = nn.Linear(2 * d, d)
        self.proj_tent = nn.Linear(9 * d, d)
        cam = nn.TransformerEncoderLayer(d, cabecas, ff, drop, batch_first=True)
        self.enc = nn.TransformerEncoder(cam, camadas)
        self.dec = nn.Linear(d, len(DEC))
        self.q = nn.ModuleList([nn.Linear(d, d) for _ in range(2)])
        self.val = nn.ModuleList([nn.Sequential(nn.Linear(2 * d, d), nn.GELU(), nn.Linear(d, len(T.VALORES))) for _ in range(2)])

    def forward(self, lote):
        """lote: txt [B, Lt], sts [B, S, 9], vis [B, 5, 2], tent [B, K, 9] (índices; 0 = pad); máscaras derivadas do pad"""
        B = lote["txt"].shape[0]
        e = self.emb
        cls = e(torch.full((B, 1), 1, dtype=torch.long)) + self.seg(torch.zeros(B, 1, dtype=torch.long))
        Lt = lote["txt"].shape[1]
        txt = e(lote["txt"]) + self.pos(torch.arange(Lt).clamp(max=MAX_INSTR + 1))[None] + self.seg(torch.zeros(B, Lt, dtype=torch.long))
        S = lote["sts"].shape[1]
        sts = self.proj_sitio(e(lote["sts"]).reshape(B, S, -1)) + self.idx_sitio(torch.arange(S))[None] + self.seg(torch.ones(B, S, dtype=torch.long))
        V = lote["vis"].shape[1]
        vis = self.proj_vis(e(lote["vis"]).reshape(B, V, -1)) + self.seg(torch.full((B, V), 2, dtype=torch.long)) if V else torch.zeros(B, 0, self.d)
        K = lote["tent"].shape[1]
        tent = self.proj_tent(e(lote["tent"]).reshape(B, K, -1)) + self.seg(torch.full((B, K), 3, dtype=torch.long)) if K else torch.zeros(B, 0, self.d)
        x = torch.cat([cls, txt, sts, vis, tent], 1)
        pad = torch.cat([torch.zeros(B, 1, dtype=torch.bool), lote["txt"] == 0, lote["sts"][:, :, 0] == 0,
                         lote["vis"][:, :, 0] == 0 if V else torch.zeros(B, 0, dtype=torch.bool),
                         lote["tent"][:, :, 0] == 0 if K else torch.zeros(B, 0, dtype=torch.bool)], 1)
        h = self.enc(x, src_key_padding_mask=pad)
        hc, hs = h[:, 0], h[:, 1 + Lt:1 + Lt + S]
        msk = lote["sts"][:, :, 0] == 0
        out = {"dec": self.dec(hc), "sitio": [], "valor": []}
        for j in range(2):
            sc = (hs @ self.q[j](hc)[:, :, None]).squeeze(-1) / math.sqrt(self.d)
            out["sitio"].append(sc.masked_fill(msk, -1e9))
            out["valor"].append(self.val[j](torch.cat([hc[:, None].expand(-1, S, -1), hs], -1)))   # [B, S, 22]
        return out


def _tensor(cods, idx):
    B = len(cods)
    Lt = max(1, max(len(c["txt"]) for c in cods)); S = max(1, max(len(c["sts"]) for c in cods))
    K = max(len(c["tent"]) for c in cods); V = max(len(c["vis"]) for c in cods)
    g = lambda w: idx.get(w, idx["<desc>"])  # noqa: E731
    txt = torch.zeros(B, Lt, dtype=torch.long); sts = torch.zeros(B, S, 9, dtype=torch.long)
    vis = torch.zeros(B, V, 2, dtype=torch.long); tent = torch.zeros(B, K, 9, dtype=torch.long)
    for b, c in enumerate(cods):
        for i, w in enumerate(c["txt"]):
            txt[b, i] = g(w)
        for i, f in enumerate(c["sts"]):
            sts[b, i] = torch.tensor([g(w) for w in f])
        for i, f in enumerate(c["vis"]):
            vis[b, i] = torch.tensor([g(w) for w in f])
        for i, f in enumerate(c["tent"]):
            tent[b, i] = torch.tensor([g(w) for w in f])
    return {"txt": txt, "sts": sts, "vis": vis, "tent": tent}


def visao_de_tarefa(t, sts, com_tentativa=False):
    """visão equivalente à que o runtime entrega, montada a partir da tarefa (treino; o runtime calcula a mesma coisa pela sandbox)"""
    tent = t["historico_treino"][:1] if com_tentativa else []
    return {"instrucao": t["instrucao"], "nome": t["nome"], "params": t["params"], "fonte": t["fonte"], "sitios": sts,
            "rel_original": t["rel_original"], "tentativas": [{"plano": x["plano"], "valido": x["valido"], "rel": x["rel"]} for x in tent]}


def alvo(t):
    """-> (classe da decisão, [(sítio, índice do valor)] por posição)"""
    p = t["plano_ouro"]
    if p["decisao"] == "editar":
        return DEC.index("editar%d" % len(p["edicoes"])), [(e["sitio"], T.VALORES.index(e["valor"])) for e in p["edicoes"]]
    return DEC.index(p["decisao"]), []


def perda(out, alvos):
    dec = torch.tensor([a[0] for a in alvos])
    L = F.cross_entropy(out["dec"], dec)
    for j in range(2):
        bs = [b for b, a in enumerate(alvos) if len(a[1]) > j and a[1][j][0] < out["sitio"][j].shape[1]]
        if not bs:
            continue
        s = torch.tensor([alvos[b][1][j][0] for b in bs]); v = torch.tensor([alvos[b][1][j][1] for b in bs])
        bi = torch.tensor(bs)
        L = L + F.cross_entropy(out["sitio"][j][bi], s) + F.cross_entropy(out["valor"][j][bi, s], v)
    return L


def planos_ordenados(out, b, n_sitios, k_sitios=8, k_val=4):
    """lista de (log-prob, plano) da saída b do lote, sem máscara de validade (a classe do valor pode não bater com a do sítio)"""
    ld = F.log_softmax(out["dec"][b], -1)
    S = min(n_sitios, out["sitio"][0].shape[1])
    ls = [F.log_softmax(out["sitio"][j][b, :S], -1) for j in range(2)]
    lv = [F.log_softmax(out["valor"][j][b, :S], -1) for j in range(2)]
    c = [(ld[2].item(), {"decisao": "pedir_contexto", "edicoes": []}), (ld[3].item(), {"decisao": "abster", "edicoes": []})]
    top0 = torch.topk(ls[0], min(k_sitios, S)).indices.tolist()
    for s in top0:
        for v in torch.topk(lv[0][s], k_val).indices.tolist():
            c.append((ld[0].item() + ls[0][s].item() + lv[0][s, v].item(), {"decisao": "editar", "edicoes": [{"sitio": s, "valor": T.VALORES[v]}]}))
    t0 = torch.topk(ls[0], min(5, S)).indices.tolist(); t1 = torch.topk(ls[1], min(5, S)).indices.tolist()
    for s1 in t0:
        for s2 in t1:
            if s2 <= s1:
                continue
            for v1 in torch.topk(lv[0][s1], 3).indices.tolist():
                for v2 in torch.topk(lv[1][s2], 3).indices.tolist():
                    sc = ld[1].item() + ls[0][s1].item() + lv[0][s1, v1].item() + ls[1][s2].item() + lv[1][s2, v2].item()
                    c.append((sc, {"decisao": "editar", "edicoes": [{"sitio": s1, "valor": T.VALORES[v1]}, {"sitio": s2, "valor": T.VALORES[v2]}]}))
    c.sort(key=lambda x: -x[0])
    return c


def escores_unicas(out, b, sts):
    """log-prob de TODAS as edições únicas válidas (para o posto nos pares contrafactuais)"""
    ld = F.log_softmax(out["dec"][b], -1)
    S = min(len(sts), out["sitio"][0].shape[1])
    ls = F.log_softmax(out["sitio"][0][b, :S], -1); lv = F.log_softmax(out["valor"][0][b, :S], -1)
    r = {}
    for s in sts[:S]:
        for vi, v in enumerate(T.VALORES):
            if T.CLASSE_VALOR[v] == s["classe"] and v != s["atual"]:
                r[T.chave_plano({"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": v}]})] = ld[0].item() + ls[s["i"]].item() + lv[s["i"], vi].item()
    return r


class Planejador:
    def __init__(self, modelo, vocab, variante):
        self.m, self.vocab, self.variante = modelo, vocab, variante
        self.idx = {w: i for i, w in enumerate(vocab["tokens"])}
        self.texto = set(vocab["texto"])
        self.m.eval()

    def saida(self, vis):
        with torch.no_grad():
            return self.m(_tensor([codificar(vis, self.texto, self.variante)], self.idx))

    def propor(self, vis):
        return [p for _, p in planos_ordenados(self.saida(vis), 0, len(vis["sitios"]))]

    def ranking(self, vis):
        sc = escores_unicas(self.saida(vis), 0, vis["sitios"])
        return sorted(sc, key=lambda k: -sc[k])


def treinar(treino, dev, saida, *, variante, semente, passos=4000, lote=64, lr=2e-3, avaliar_cada=400, threads=2, limite_s=55 * 60, log=print):
    if os.path.exists(saida):
        raise SystemExit("%s já existe" % saida)
    os.makedirs(saida)
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    vocab = vocabulario(treino)
    idx = {w: i for i, w in enumerate(vocab["tokens"])}
    texto = set(vocab["texto"])
    sts_tr = [T.sitios(t["fonte"]) for t in treino]
    sts_dv = [T.sitios(t["fonte"]) for t in dev]
    m = RedePlanos(len(vocab["tokens"]))
    opt = torch.optim.AdamW(m.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 200) * max(0.05, 1 - s / passos))
    r = random.Random(semente)
    cod_dv = [codificar(visao_de_tarefa(t, s), texto, variante) for t, s in zip(dev, sts_dv)]
    melhor, hist, t0, perdas = -1.0, [], time.time(), []
    for passo in range(1, passos + 1):
        m.train()
        bs = r.sample(range(len(treino)), min(lote, len(treino)))
        cods = [codificar(visao_de_tarefa(treino[i], sts_tr[i], r.random() < 0.5), texto, variante) for i in bs]
        out = m(_tensor(cods, idx))
        L = perda(out, [alvo(treino[i]) for i in bs])
        opt.zero_grad(); L.backward(); nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); sched.step()
        perdas.append(L.item())
        fim = time.time() - t0 > limite_s
        if passo % avaliar_cada == 0 or passo == passos or fim:
            ex = exatidao_offline(m, idx, dev, sts_dv, cod_dv)
            hist.append({"passo": passo, "perda": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4), "dev": ex,
                         "segundos": round(time.time() - t0, 1)})
            log(json.dumps(hist[-1]))
            if ex["plano_exato"] > melhor:
                melhor = ex["plano_exato"]
                torch.save({"estado": m.state_dict(), "vocab": vocab, "variante": variante, "semente": semente, "passo": passo, "versao": VERSAO},
                           os.path.join(saida, "planos.pt"))
        if fim:
            break
    return {"melhor_dev_plano_exato": melhor, "historico": hist, "segundos": round(time.time() - t0, 1), "passos": passo,
            "parametros": sum(p.numel() for p in m.parameters())}


def exatidao_offline(m, idx, ts, sts, cods, lote=64):
    """sem runtime: decisão, sítio e valor (com o sítio-ouro) por posição, plano exato em 1º"""
    m.eval()
    ac = {"decisao": 0, "sitio": 0, "valor": 0, "n_ed": 0, "plano_exato": 0, "n": len(ts)}
    with torch.no_grad():
        for i in range(0, len(ts), lote):
            out = m(_tensor(cods[i:i + lote], idx))
            for b, t in enumerate(ts[i:i + lote]):
                d, eds = alvo(t)
                ac["decisao"] += out["dec"][b].argmax().item() == d
                for j, (s, v) in enumerate(eds):
                    if s < out["sitio"][j].shape[1]:
                        ac["sitio"] += out["sitio"][j][b].argmax().item() == s
                        ac["valor"] += out["valor"][j][b, s].argmax().item() == v
                    ac["n_ed"] += 1
                topo = planos_ordenados(out, b, len(sts[i + b]), 4, 2)[0][1]
                ac["plano_exato"] += T.chave_plano(topo) == T.chave_plano(t["plano_ouro"])
    return {"decisao": round(ac["decisao"] / ac["n"], 4), "sitio": round(ac["sitio"] / max(1, ac["n_ed"]), 4),
            "valor": round(ac["valor"] / max(1, ac["n_ed"]), 4), "plano_exato": round(ac["plano_exato"] / ac["n"], 4)}


def carregar(caminho):
    d = torch.load(caminho, weights_only=False)
    m = RedePlanos(len(d["vocab"]["tokens"]))
    m.load_state_dict(d["estado"])
    return Planejador(m, d["vocab"], d["variante"]), d


# ------------------------------------------------------------------ linha de base de regras / palavras-chave
def _bow(instr, ids):
    ws = ["<id>" if w.startswith("<id") else "<n>" if w.startswith("<n") else w for w in tokens_instrucao(instr, ids)]
    return ws + [a + "_" + b for a, b in zip(ws, ws[1:])]


def _logreg(xs, ys, n_cls, semente, passos=300, lr=0.5):
    voc = sorted({w for x in xs for w in x})
    ix = {w: i for i, w in enumerate(voc)}
    X = torch.zeros(len(xs), len(voc))
    for i, x in enumerate(xs):
        for w in x:
            X[i, ix[w]] = 1.0
    y = torch.tensor(ys)
    torch.manual_seed(semente)
    W = torch.zeros(len(voc), n_cls, requires_grad=True); b = torch.zeros(n_cls, requires_grad=True)
    opt = torch.optim.Adam([W, b], lr=lr)
    for _ in range(passos):
        L = F.cross_entropy(X @ W + b, y) + 1e-4 * (W ** 2).sum()
        opt.zero_grad(); L.backward(); opt.step()
    return {"voc": voc, "W": W.detach().tolist(), "b": b.detach().tolist()}


def _prob(mod, x):
    ix = {w: i for i, w in enumerate(mod["voc"])}
    W = torch.tensor(mod["W"]); s = torch.tensor(mod["b"]).clone()
    for w in set(x):
        if w in ix:
            s += W[ix[w]]
    return F.softmax(s, -1).tolist()


ROTULOS_CLAUSULA = T.VALORES + ("preservar", "outro")


def treinar_regras(treino, semente):
    xs, ys, cx, cy = [], [], [], []
    for t in treino:
        ids = _ids(t["fonte"])
        xs.append(_bow(t["instrucao"], ids)); ys.append(alvo(t)[0])
        frs = T.clausulas_da_instrucao(t["instrucao"])
        if len(frs) == len(t["clausulas"]):
            for f, c in zip(frs, t["clausulas"]):
                cx.append(_bow(f, ids)); cy.append(ROTULOS_CLAUSULA.index(c["rotulo"]) if c["rotulo"] in ROTULOS_CLAUSULA else ROTULOS_CLAUSULA.index("outro"))
    r = random.Random(semente)
    sel = r.sample(range(len(cx)), min(len(cx), 12000))
    return {"decisao": _logreg(xs, ys, len(DEC), semente), "clausula": _logreg([cx[i] for i in sel], [cy[i] for i in sel], len(ROTULOS_CLAUSULA), semente)}


class Regras:
    """decisão por BoW; cláusulas pelos conectores; valor de cada cláusula por BoW; sítio = o de classe compatível que mais casa com os nomes
    citados na cláusula; constante = número citado. Sem histórico."""
    def __init__(self, mod):
        self.mod = mod

    def _clausulas(self, vis):
        ids = _ids(vis["fonte"])
        out = []
        for f in T.clausulas_da_instrucao(vis["instrucao"]):
            p = _prob(self.mod["clausula"], _bow(f, ids))
            nomes = [w for w in re.findall(r"[A-Za-z_]\w*", f) if w in ids]
            nums = [int(x) for x in re.findall(r"\b\d+\b", f) if int(x) <= 10]
            out.append((p, nomes, nums))
        return out

    def _unicas(self, vis, cl):
        p, nomes, nums = cl
        r = []
        for s in vis["sitios"]:
            ov = len({s["esq"], s["dir"]} & set(nomes))
            for vi, v in enumerate(T.VALORES):
                if T.CLASSE_VALOR[v] != s["classe"] or v == s["atual"]:
                    continue
                pv = p[vi]
                if v.startswith("k") and nums:
                    pv = pv + (1.0 if int(v[1:]) == nums[-1] else 0.0)
                r.append((ov, pv, -s["i"], {"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": v}]}))
        r.sort(key=lambda x: (-x[0], -x[1], -x[2]))
        return [x[3] for x in r]

    def ranking(self, vis):
        cls = [c for c in self._clausulas(vis) if c[0].index(max(c[0])) < len(T.VALORES)] or self._clausulas(vis)
        return [T.chave_plano(p) for p in self._unicas(vis, cls[0])] if cls else []

    def propor(self, vis):
        pd = _prob(self.mod["decisao"], _bow(vis["instrucao"], _ids(vis["fonte"])))
        d = DEC[pd.index(max(pd))]
        cls = [c for c in self._clausulas(vis) if c[0].index(max(c[0])) < len(T.VALORES)]
        listas = [self._unicas(vis, c)[:6] for c in cls]
        planos = []
        if d == "editar2" and len(listas) >= 2:
            for i in range(3):
                for j in range(3):
                    if i < len(listas[0]) and j < len(listas[1]):
                        e1, e2 = listas[0][i]["edicoes"][0], listas[1][j]["edicoes"][0]
                        if e1["sitio"] != e2["sitio"]:
                            planos.append({"decisao": "editar", "edicoes": sorted([e1, e2], key=lambda e: e["sitio"])})
        elif d in ("pedir_contexto", "abster"):
            planos.append({"decisao": d, "edicoes": []})
        for l in listas:
            planos += l
        if not planos:
            planos.append({"decisao": "abster", "edicoes": []})
        return planos


# ------------------------------------------------------------------ busca determinística e aleatória
def tabela_frequencia(treino):
    c = {}
    for t in treino:
        for e in t["plano_ouro"]["edicoes"]:
            c[e["valor"]] = c.get(e["valor"], 0) + 1
    return c


def busca(freq):
    def propor(vis):
        r = []
        for s in vis["sitios"]:
            for v in T.VALORES:
                if T.CLASSE_VALOR[v] == s["classe"] and v != s["atual"]:
                    r.append((-freq.get(v, 0), s["i"], {"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": v}]}))
        r.sort(key=lambda x: (x[0], x[1]))
        return [x[2] for x in r]
    return propor


def aleatorio(vis):
    from . import e9_runtime as RT
    ps = RT.pool({"instrucao": vis["instrucao"]}, vis["sitios"])
    random.Random(vis["fonte"] + vis["instrucao"]).shuffle(ps)
    return ps

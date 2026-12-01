"""E11b: política própria que escolhe a próxima AÇÃO a partir de pedido + critérios, sítios do código, estado e feedback de execução
(docs/avaliacao/E11.md §8 e adendo §12). A rede só propõe; o runtime (e11b_ambiente) valida, executa e decide.

Codificação (uma sequência por estado):
  [ESTADO] + tokens do texto (pedido + critérios; nomes anonimizados: <f>, <p0>.., números ≤ 20 literais) + um token por sítio do original.
  * ESTADO: relação de cada visível (4×5), critérios presentes/violados, passa nos visíveis, decisão do V3 (abstém/rejeita), nº de edições,
    pode desfazer, passo, última ação e se ela melhorou/piorou o nº de visíveis ok;
  * SÍTIO: classe, valor original, valor atual, editado, já tentado, comando da linha, papéis dos operandos (parâmetro i / variável /
    número / composto), marcas da linha (%, len, range, append, return, break, unário -, max/min), posição.
Variantes (ablações): sem_pedido (texto removido), sem_estado (sítios só com posição), sem_feedback (feedback e histórico zerados).
Saídas: ação (4), sítio (ponteiro), valor (22, por sítio). Na inferência, só ações válidas pelas pré-condições do runtime e edições
ainda não tentadas no episódio."""
import json, math, os, random, re, resource, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e9_tarefas as T9, e11b_ambiente as E

VERSAO = "lia-e11b-modelo/1"
VARIANTES = ("completo", "sem_pedido", "sem_estado", "sem_feedback")
D, CAMADAS, CABECAS, FF = 96, 3, 4, 192
MAX_TXT = 96
CMDS = ("if", "while", "return", "for", "atrib", "outro")
PAPEIS = ("p0", "p1", "p2", "p3", "var", "num", "comp", "nada")
MARCAS = ("%", "len(", "range(", "append(", "return", "break", "-1", "max(", "min(", "[")
F_SITIO = 4 + 22 + 22 + 1 + 1 + len(CMDS) + 2 * len(PAPEIS) + len(MARCAS) + 4
F_ESTADO = 4 * 5 + 3 + 3 + 1 + 3 + 3 + 1 + E.ORCAMENTO + 4 + 3
torch.set_num_threads(2)


# ------------------------------------------------------------------ visão serializável (o que vai para os exemplos de treino)
def visao(amb, est):
    """só o que o runtime mostra: pedido, critérios (texto), nome, parâmetros, sítios do original com a linha, estado e feedback"""
    linhas = amb.v["fonte"].split("\n")
    hist = est["historico"]
    ult = hist[-1] if hist else None
    melhora = 0
    if ult and ult["valida"] and ult["acao"].get("acao") in ("editar", "desfazer") and len(hist) >= 1:
        antes = None
        for h in reversed(hist[:-1]):
            if h["fb"] is not None:
                antes = h["fb"]; break
        antes = antes or amb.feedback({})
        a, b = sum(x == "ok" for x in antes["rel"]), sum(x == "ok" for x in est["feedback"]["rel"])
        melhora = (b > a) - (b < a)
    tentados = {}
    for h in hist:
        if h["acao"].get("acao") == "editar":
            tentados[h["acao"].get("sitio")] = tentados.get(h["acao"].get("sitio"), 0) + 1
    return {"pedido": amb.v["pedido"], "criterios": [c["texto"] for c in amb.v["criterios"]], "crit_ids": [c["id"] for c in amb.v["criterios"]],
            "nome": amb.v["nome"], "params": amb.v["params"],
            "sitios": [{k: s[k] for k in ("i", "classe", "atual", "cmd", "esq", "dir", "terco", "sob_not", "aug")} for s in amb.sts],
            "linhas": [linhas[s["ln"] - 1] for s in amb.sts], "n_linhas": len(linhas),
            "edicoes": est["edicoes"], "pode_desfazer": bool(est["pilha"]), "passo": len(hist), "feedback": est["feedback"],
            "ultima": (ult["acao"].get("acao") if ult and ult["valida"] else ("invalida" if ult else None)), "melhora": melhora,
            "tentados": {str(k): v for k, v in tentados.items()}}


# ------------------------------------------------------------------ texto
def palavras(vis):
    mapa = {vis["nome"]: "<f>"}
    for i, p in enumerate(vis["params"]):
        mapa[p] = "<p%d>" % i
    out = []
    for txt in [vis["pedido"]] + vis["criterios"]:
        for w in re.findall(r"[\wà-úÀ-Ú]+|[^\s\w]", txt.lower()):
            if w in mapa:
                out.append(mapa[w])
            elif w.isdigit():
                out.append(w if int(w) <= 20 else "<num>")
            else:
                out.append(w)
        out.append("<sep>")
    return out[:MAX_TXT]


def vocabulario(exemplos, minimo=3):
    cont = {}
    for x in exemplos:
        for w in palavras(x["visao"]):
            cont[w] = cont.get(w, 0) + 1
    vs = ["<pad>", "<desc>", "<estado>", "<sem>"] + sorted(w for w, n in cont.items() if n >= minimo)
    return {w: i for i, w in enumerate(vs)}


# ------------------------------------------------------------------ features
def _papel(op, vis):
    if op is None:
        return "nada"
    if op in vis["params"]:
        return "p%d" % min(3, vis["params"].index(op))
    if re.fullmatch(r"-?\d+", str(op)):
        return "num"
    if re.fullmatch(r"\w+", str(op)):
        return "var"
    return "comp"


def _oh(n, i):
    v = [0.0] * n
    if i is not None and 0 <= i < n:
        v[i] = 1.0
    return v


def feats_sitio(vis, j, variante):
    s = vis["sitios"][j]
    n = len(vis["sitios"])
    pos = [j / max(1, n - 1), s["terco"] / 2.0, 1.0 if j == 0 else 0.0, 1.0 if j == n - 1 else 0.0]
    if variante == "sem_estado":
        return [0.0] * (F_SITIO - 4) + pos
    atual = vis["edicoes"].get(str(s["i"]), s["atual"])
    lin = vis["linhas"][j]
    tent = 0.0 if variante == "sem_feedback" else min(1.0, vis["tentados"].get(str(s["i"]), 0) / 2.0)
    return (_oh(4, T9.CLASSES.index(s["classe"])) + _oh(22, T9.VALORES.index(s["atual"])) + _oh(22, T9.VALORES.index(atual))
            + [1.0 if str(s["i"]) in vis["edicoes"] else 0.0, tent] + _oh(len(CMDS), CMDS.index(s["cmd"]) if s["cmd"] in CMDS else 5)
            + _oh(len(PAPEIS), PAPEIS.index(_papel(s["esq"], vis))) + _oh(len(PAPEIS), PAPEIS.index(_papel(s["dir"], vis)))
            + [1.0 if m in lin else 0.0 for m in MARCAS] + pos)


def feats_estado(vis, variante):
    fb = vis["feedback"]
    sem_fb = variante == "sem_feedback"
    rel = []
    for x in (fb["rel"] + ["ok"] * 4)[:4]:
        rel += [0.0] * 5 if sem_fb else _oh(5, E.RELS.index(x))
    pres = [1.0 if j < len(vis["crit_ids"]) else 0.0 for j in range(E.MAX_CRIT)]
    viol = [0.0 if sem_fb else float((fb["crit"] + [0] * 3)[j]) for j in range(E.MAX_CRIT)]
    passa = [0.0 if sem_fb else float(fb["passa"])]
    v3 = [0.0] * 3 if sem_fb else _oh(3, {None: 0, "abstem": 1, "rejeita": 2}.get(fb.get("v3"), 0))
    ned = _oh(3, len(vis["edicoes"]))
    desf = [float(vis["pode_desfazer"])]
    passo = _oh(E.ORCAMENTO, vis["passo"])
    ult = [0.0] * 4 if sem_fb else _oh(4, {None: 0, "editar": 1, "desfazer": 2, "invalida": 3}.get(vis["ultima"], 0))
    mel = [0.0] * 3 if sem_fb else _oh(3, vis["melhora"] + 1)
    return rel + pres + viol + passa + v3 + ned + desf + passo + ult + mel


def codificar(vis, vocab, variante):
    toks = ["<sem>"] if variante == "sem_pedido" else palavras(vis)
    ids = [vocab["<estado>"]] + [vocab.get(w, vocab["<desc>"]) for w in toks]
    return {"txt": ids, "sitios": [feats_sitio(vis, j, variante) for j in range(len(vis["sitios"]))], "estado": feats_estado(vis, variante)}


# ------------------------------------------------------------------ rede
class Rede(nn.Module):
    def __init__(self, nvocab):
        super().__init__()
        self.emb = nn.Embedding(nvocab, D, padding_idx=0)
        self.pos = nn.Embedding(MAX_TXT + 2, D)
        self.sit = nn.Sequential(nn.Linear(F_SITIO, D), nn.GELU(), nn.Linear(D, D))
        self.est = nn.Sequential(nn.Linear(F_ESTADO, D), nn.GELU(), nn.Linear(D, D))
        self.tipo = nn.Embedding(3, D)
        cam = nn.TransformerEncoderLayer(D, CABECAS, FF, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, CAMADAS, enable_nested_tensor=False)
        self.h_acao = nn.Linear(D, len(E.ACOES))
        self.h_sitio = nn.Linear(2 * D, 1)
        self.h_valor = nn.Linear(2 * D, len(T9.VALORES))

    def forward(self, txt, mtxt, sit, msit, est):
        B, L = txt.shape
        S = sit.shape[1]
        pos = torch.arange(L).clamp(max=MAX_TXT + 1).unsqueeze(0).expand(B, L)
        xt = self.emb(txt) + self.pos(pos) + self.tipo.weight[0]
        xt[:, 0] = self.est(est) + self.tipo.weight[1]
        xs = self.sit(sit) + self.tipo.weight[2]
        x = torch.cat([xt, xs], 1)
        pad = torch.cat([~mtxt, ~msit], 1)
        h = self.enc(x, src_key_padding_mask=pad)
        g = h[:, 0]
        hs = h[:, L:]
        gg = g.unsqueeze(1).expand(-1, S, -1)
        z = torch.cat([hs, gg], -1)
        ls = self.h_sitio(z).squeeze(-1).masked_fill(~msit, -1e9)
        return self.h_acao(g), ls, self.h_valor(z)


def _lote(cods):
    B = len(cods)
    L = max(len(c["txt"]) for c in cods); S = max(len(c["sitios"]) for c in cods)
    txt = torch.zeros(B, L, dtype=torch.long); mtxt = torch.zeros(B, L, dtype=torch.bool)
    sit = torch.zeros(B, S, F_SITIO); msit = torch.zeros(B, S, dtype=torch.bool)
    est = torch.tensor([c["estado"] for c in cods], dtype=torch.float)
    for b, c in enumerate(cods):
        txt[b, :len(c["txt"])] = torch.tensor(c["txt"]); mtxt[b, :len(c["txt"])] = True
        sit[b, :len(c["sitios"])] = torch.tensor(c["sitios"]); msit[b, :len(c["sitios"])] = True
    return txt, mtxt, sit, msit, est


def perda(rede, cods, alvos):
    la, ls, lv = rede(*_lote(cods))
    ya = torch.tensor([E.ACOES.index(a["acao"]) for a in alvos])
    loss = F.cross_entropy(la, ya)
    ed = [b for b, a in enumerate(alvos) if a["acao"] == "editar"]
    if ed:
        ys = torch.tensor([alvos[b]["sitio"] for b in ed]); yv = torch.tensor([T9.VALORES.index(alvos[b]["valor"]) for b in ed])
        loss = loss + F.cross_entropy(ls[ed], ys) + F.cross_entropy(lv[ed, ys], yv)
    return loss


# ------------------------------------------------------------------ política
def escolher(rede, vocab, variante, amb, est):
    vis = visao(amb, est)
    with torch.no_grad():
        la, ls, lv = rede(*_lote([codificar(vis, vocab, variante)]))
    pa = F.log_softmax(la[0], -1); ps = F.log_softmax(ls[0], -1); pv = lv[0]
    tentados = {(h["acao"].get("sitio"), h["acao"].get("valor")) for h in est["historico"] if h["acao"].get("acao") == "editar"}
    opcoes = []
    melhor_ed = None
    for s in amb.sts:
        vals = [v for v in E.valores_validos(s, est["edicoes"].get(str(s["i"]))) if (s["i"], v) not in tentados]
        vals = [v for v in vals if E.validar_acao({"acao": "editar", "sitio": s["i"], "valor": v}, amb, est) is None]
        if not vals:
            continue
        lpv = F.log_softmax(pv[s["i"], [T9.VALORES.index(v) for v in vals]], -1)
        j = int(lpv.argmax())
        sc = float(ps[s["i"]] + lpv[j])
        if melhor_ed is None or sc > melhor_ed[0]:
            melhor_ed = (sc, {"acao": "editar", "sitio": s["i"], "valor": vals[j]})
    if melhor_ed:
        opcoes.append((float(pa[0]), melhor_ed[1]))
    if est["pilha"]:
        opcoes.append((float(pa[1]), {"acao": "desfazer"}))
    opcoes.append((float(pa[2]), {"acao": "pedir_contexto"}))
    opcoes.append((float(pa[3]), {"acao": "abster"}))
    return max(opcoes, key=lambda x: x[0])[1]


def politica(rede, vocab, variante):
    rede.eval()
    return lambda amb, est: escolher(rede, vocab, variante, amb, est)


# ------------------------------------------------------------------ treino
def _rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def exatidao_passos(rede, vocab, variante, exemplos):
    """fração de passos do especialista no dev em que a ação (e sítio+valor, se editar) prevista é a do especialista (sem máscara)"""
    rede.eval()
    ok = 0
    with torch.no_grad():
        for i in range(0, len(exemplos), 128):
            bl = exemplos[i:i + 128]
            la, ls, lv = rede(*_lote([codificar(x["visao"], vocab, variante) for x in bl]))
            for b, x in enumerate(bl):
                a = x["alvo"]
                if E.ACOES[int(la[b].argmax())] != a["acao"]:
                    continue
                if a["acao"] == "editar":
                    s = int(ls[b].argmax())
                    if s != a["sitio"] or T9.VALORES[int(lv[b, s].argmax())] != a["valor"]:
                        continue
                ok += 1
    rede.train()
    return ok / max(1, len(exemplos))


def treinar(treino, dev, saida, semente, variante, passos=6000, lote=64, lr=2e-3, avaliar_cada=500, limite_s=55 * 60, limite_rss=2048, log=print):
    random.seed(semente); torch.manual_seed(semente)
    vocab = vocabulario(treino)
    rede = Rede(len(vocab))
    opt = torch.optim.AdamW(rede.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda p: min(1.0, (p + 1) / 200) * 0.5 * (1 + math.cos(math.pi * min(1.0, p / passos))))
    t0 = time.time()
    melhor, hist, abortado = -1.0, [], None
    os.makedirs(saida, exist_ok=True)
    r = random.Random(semente)
    idx = list(range(len(treino)))
    p = 0
    perdas = []
    while p < passos:
        r.shuffle(idx)
        for i in range(0, len(idx) - lote + 1, lote):
            bl = [treino[j] for j in idx[i:i + lote]]
            loss = perda(rede, [codificar(x["visao"], vocab, variante) for x in bl], [x["alvo"] for x in bl])
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); sched.step()
            perdas.append(float(loss)); p += 1
            if p % avaliar_cada == 0 or p == passos:
                ex = exatidao_passos(rede, vocab, variante, dev)
                with torch.no_grad():
                    rede.eval()
                    pd = [float(perda(rede, [codificar(x["visao"], vocab, variante) for x in dev[k:k + 128]], [x["alvo"] for x in dev[k:k + 128]]))
                          for k in range(0, len(dev), 128)]
                    rede.train()
                reg = {"passo": p, "perda_treino": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4),
                       "perda_dev": round(sum(pd) / len(pd), 4), "exata_dev": round(ex, 4), "segundos": round(time.time() - t0, 1), "rss_mb": _rss()}
                hist.append(reg); log(json.dumps(reg))
                if ex > melhor:
                    melhor = ex
                    torch.save({"estado": rede.state_dict(), "vocab": vocab, "variante": variante, "passo": p}, os.path.join(saida, "politica.pt"))
            if time.time() - t0 > limite_s:
                abortado = "tempo"
            elif _rss() > limite_rss:
                abortado = "rss"
            if abortado or p >= passos:
                break
        if abortado:
            break
    import hashlib
    info = {"versao": VERSAO, "variante": variante, "semente": semente, "passos": p, "melhor_exata_dev": melhor, "historico": hist,
            "segundos": round(time.time() - t0, 1), "rss_mb": _rss(), "abortado": abortado, "vocab": len(vocab),
            "sha256_politica": hashlib.sha256(open(os.path.join(saida, "politica.pt"), "rb").read()).hexdigest()}
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


def carregar(cam):
    d = torch.load(os.path.join(cam, "politica.pt"), weights_only=False)
    rede = Rede(len(d["vocab"]))
    rede.load_state_dict(d["estado"]); rede.eval()
    return rede, d["vocab"], d["variante"]

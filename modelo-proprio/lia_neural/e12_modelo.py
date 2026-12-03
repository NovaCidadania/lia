"""E12: política pequena que escolhe a próxima ação (testar, editar, desfazer, pedir contexto, abster) a partir da visão observável
(docs/avaliacao/E12.md §5 e §7). A rede só propõe; o runtime (e12_ambiente) valida, executa e decide.

Sequência: [GLOBAL] + tokens do código atual (com o valor de cada sítio no lugar) + uma linha por exemplo/teste.
  GLOBAL: propriedades do pedido, propriedades violadas, resposta do verificador e nº de rivais (faixa), passo, nº de edições,
          pode desfazer, nº de testes revelados, última ação e se ela reduziu as falhas conhecidas.
  SÍTIO (somado ao token do valor): classe, papel, valor de D, valor atual, editado, tentado.
  LINHA: tipo (exemplo/revelado/não revelado), estatísticas da entrada em relação a k, esperado (se conhecido), observado agora e
         antes da última ação, diferença, passa, mudou.
Variantes: completo e imitacao (mesma codificação), sem_feedback, sem_pedido, sem_estado (§5)."""
import hashlib, json, math, os, random, resource, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e12_ambiente as E, e12_tarefas as T

VERSAO = "lia-e12-modelo/1"
VARIANTES = ("completo", "imitacao", "sem_feedback", "sem_pedido", "sem_estado")
D, CAMADAS, CABECAS, FF = 96, 3, 4, 192
NV = 17
F_SITIO, F_LINHA, F_GLOBAL = 45, 41, 45
ULTIMAS = (None, "previa", "editar", "desfazer", "testar", "invalida", "outro")
torch.set_num_threads(2)


def val_idx(classe, v, vd):
    if classe == "cmp":
        return T.CMPS.index(v)
    if classe == "arit":
        return 6 + T.ARITS.index(v)
    if classe == "minmax":
        return 8 + T.MINMAX.index(v)
    if classe == "resto":
        return 10 + T.RESTOS.index(v)
    return 12 + max(0, min(4, v - vd + 2))


def idx_val(classe, j, vd):
    if classe == "cmp":
        return T.CMPS[j] if j < 6 else None
    if classe == "arit":
        return T.ARITS[j - 6] if 6 <= j < 8 else None
    if classe == "minmax":
        return T.MINMAX[j - 8] if 8 <= j < 10 else None
    if classe == "resto":
        return T.RESTOS[j - 10] if 10 <= j < 12 else None
    return vd + (j - 14) if 12 <= j < 17 else None


def _oh(n, i):
    v = [0.0] * n
    if i is not None and 0 <= i < n:
        v[i] = 1.0
    return v


def _enc(v):
    if v is None or v == "erro":
        return [0.0, 0.0]
    return [max(-3.0, min(3.0, v / 20.0)), math.copysign(math.log1p(abs(v)), v) / 3.0]


def feats_linha(ln, variante):
    xs, k = ln["xs"], ln["k"]
    n = len(xs)
    inp = [k / 5.0, n / 8.0, float(n == 0)] + [sum(x == k + d for x in xs) / 3.0 for d in range(-3, 4)]
    inp += [sum(x > k for x in xs) / 8.0, sum(x < k for x in xs) / 8.0, sum(x % 2 == 0 for x in xs) / 8.0, sum(x % 2 == 1 for x in xs) / 8.0,
            sum(x < 0 for x in xs) / 8.0, sum(xs) / 20.0, sum(x * x for x in xs) / 100.0, (min(xs) - k) / 10.0 if xs else 0.0,
            (max(xs) - k) / 10.0 if xs else 0.0]
    tipo = _oh(3, ("exemplo", "revelado", "nao_revelado").index(ln["tipo"]))
    esp = ln["esperado"]
    if (variante == "sem_feedback" and ln["tipo"] == "revelado") or (variante == "sem_pedido" and ln["tipo"] == "exemplo"):
        esp = None
    obs, oa, passa = ln["obs"], ln["obs_antes"], ln["passa"]
    if variante == "sem_feedback":
        obs = oa = passa = None
    f_esp = [float(esp is not None)] + _enc(esp)
    f_obs = [float(obs is not None), float(obs == "erro")] + _enc(obs)
    f_oa = [float(oa is not None), float(oa == "erro")] + _enc(oa)
    if esp is not None and obs is not None and obs != "erro":
        dv = obs - esp
        f_dif = _enc(dv) + _oh(3, (dv > 0) - (dv < 0) + 1)
    else:
        f_dif = [0.0] * 5
    f_p = [float(passa is True), float(passa is False)]
    f_m = [float(obs is not None and oa is not None and obs != oa)]
    return tipo + inp + f_esp + f_obs + f_oa + f_dif + f_p + f_m


def feats_sitio(s, variante):
    if variante == "sem_estado":
        return [0.0] * F_SITIO
    return (_oh(5, T.CLASSES_SITIO.index(s["classe"])) + _oh(4, T.PAPEIS.index(s["papel"]))
            + _oh(NV, val_idx(s["classe"], s["valor_d"], s["valor_d"])) + _oh(NV, val_idx(s["classe"], s["valor"], s["valor_d"]))
            + [float(s["editado"]), min(1.0, s["tentado"] / 2.0)])


def feats_global(vis, variante):
    sf = variante == "sem_feedback"
    props = [0.0] * 8 if variante == "sem_pedido" else [float(p in vis["props"]) for p in T.PROP_IDS]
    viol = [0.0] * 8 if sf else [float(p in vis["props_violadas"]) for p in T.PROP_IDS]
    ver = [0.0] * 3 if sf else _oh(3, {None: 0, "abstem": 1, "rejeita": 2}.get(vis["verificador"], 0))
    r = vis["rivais"]
    riv = [0.0] * 4 if sf else _oh(4, 0 if r == 0 else 1 if r == 1 else 2 if r <= 3 else 3)
    ult = vis["ultima"] if vis["ultima"] in ULTIMAS else "outro"
    mel = [0.0] * 3 if sf else _oh(3, vis["melhora"] + 1)
    return (props + viol + ver + riv + _oh(7, vis["passo"]) + _oh(3, vis["n_edicoes"]) + [float(vis["pode_desfazer"])]
            + [len(vis["revelados"]) / 6.0] + _oh(7, ULTIMAS.index(ult)) + mel)


def vocabulario(exemplos):
    vs = {"<pad>", "<desc>", "<sitio>"}
    for x in exemplos:
        vs.update(x["visao"]["tokens"])
    vs = ["<pad>", "<desc>", "<sitio>"] + sorted(vs - {"<pad>", "<desc>", "<sitio>"})
    return {w: i for i, w in enumerate(vs)}


def codificar(vis, vocab, variante):
    if variante == "sem_estado":
        tok = [vocab["<sitio>"]] * len(vis["sitios"])
        pos = list(range(len(vis["sitios"])))
    else:
        tok = [vocab.get(w, vocab["<desc>"]) for w in vis["tokens"]]
        pos = list(vis["pos_sitios"])
    ne = sum(ln["tipo"] == "exemplo" for ln in vis["linhas"])
    return {"tok": torch.tensor(tok, dtype=torch.long), "pos": torch.tensor(pos, dtype=torch.long),
            "sit": torch.tensor([feats_sitio(s, variante) for s in vis["sitios"]], dtype=torch.float),
            "lin": torch.tensor([feats_linha(ln, variante) for ln in vis["linhas"]], dtype=torch.float),
            "glob": torch.tensor(feats_global(vis, variante), dtype=torch.float), "ne": ne, "nt": len(vis["linhas"]) - ne}


def alvo_tensor(vis, a):
    t = {"tipo": E.ACOES.index(a["acao"]), "sitio": -1, "valor": -1, "teste": -1}
    if a["acao"] == "editar":
        s = vis["sitios"][a["sitio"]]
        t["sitio"], t["valor"] = a["sitio"], val_idx(s["classe"], a["valor"], s["valor_d"])
    elif a["acao"] == "testar":
        t["teste"] = a["teste"]
    return t


# ------------------------------------------------------------------ rede
class Rede(nn.Module):
    def __init__(self, nvocab):
        super().__init__()
        self.emb = nn.Embedding(nvocab, D, padding_idx=0)
        self.pos = nn.Embedding(128, D)
        self.sit = nn.Sequential(nn.Linear(F_SITIO, D), nn.GELU(), nn.Linear(D, D))
        self.lin = nn.Sequential(nn.Linear(F_LINHA, D), nn.GELU(), nn.Linear(D, D))
        self.glob = nn.Sequential(nn.Linear(F_GLOBAL, D), nn.GELU(), nn.Linear(D, D))
        self.tipo = nn.Embedding(3, D)
        cam = nn.TransformerEncoderLayer(D, CABECAS, FF, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, CAMADAS, enable_nested_tensor=False)
        self.h_acao = nn.Linear(D, len(E.ACOES))
        self.h_sitio = nn.Linear(2 * D, 1)
        self.h_valor = nn.Linear(2 * D, NV)
        self.h_teste = nn.Linear(2 * D, 1)

    def forward(self, b):
        tok, mtok, pos, msit, sit, lin, mlin, glob, tidx, mtest = (b[k] for k in ("tok", "mtok", "pos", "msit", "sit", "lin", "mlin", "glob",
                                                                                     "tidx", "mtest"))
        B, L = tok.shape
        R = lin.shape[1]
        xt = self.emb(tok) + self.pos(torch.arange(L).clamp(max=127)).unsqueeze(0) + self.tipo.weight[0]
        xt = xt.scatter_add(1, pos.unsqueeze(-1).expand(-1, -1, D), self.sit(sit) * msit.unsqueeze(-1))
        xg = (self.glob(glob) + self.tipo.weight[1]).unsqueeze(1)
        xl = self.lin(lin) + self.tipo.weight[2]
        x = torch.cat([xg, xt, xl], 1)
        pad = torch.cat([torch.zeros(B, 1, dtype=torch.bool), ~mtok, ~mlin], 1)
        h = self.enc(x, src_key_padding_mask=pad)
        g = h[:, 0]
        ht = h[:, 1:1 + L]
        hl = h[:, 1 + L:]
        hs = torch.gather(ht, 1, pos.unsqueeze(-1).expand(-1, -1, D))
        S = hs.shape[1]
        zs = torch.cat([hs, g.unsqueeze(1).expand(-1, S, -1)], -1)
        ht2 = torch.gather(hl, 1, tidx.unsqueeze(-1).expand(-1, -1, D))
        zt = torch.cat([ht2, g.unsqueeze(1).expand(-1, ht2.shape[1], -1)], -1)
        ls = self.h_sitio(zs).squeeze(-1).masked_fill(~msit, -1e9)
        lt = self.h_teste(zt).squeeze(-1).masked_fill(~mtest, -1e9)
        return self.h_acao(g), ls, self.h_valor(zs), lt


def lote(cods):
    B = len(cods)
    L = max(len(c["tok"]) for c in cods); S = max(len(c["pos"]) for c in cods); R = max(len(c["lin"]) for c in cods)
    NT = max(max(1, c["nt"]) for c in cods)
    b = {"tok": torch.zeros(B, L, dtype=torch.long), "mtok": torch.zeros(B, L, dtype=torch.bool), "pos": torch.zeros(B, S, dtype=torch.long),
         "msit": torch.zeros(B, S, dtype=torch.bool), "sit": torch.zeros(B, S, F_SITIO), "lin": torch.zeros(B, R, F_LINHA),
         "mlin": torch.zeros(B, R, dtype=torch.bool), "glob": torch.stack([c["glob"] for c in cods]),
         "tidx": torch.zeros(B, NT, dtype=torch.long), "mtest": torch.zeros(B, NT, dtype=torch.bool)}
    for i, c in enumerate(cods):
        n = len(c["tok"]); b["tok"][i, :n] = c["tok"]; b["mtok"][i, :n] = True
        s = len(c["pos"]); b["pos"][i, :s] = c["pos"]; b["msit"][i, :s] = True; b["sit"][i, :s] = c["sit"]
        r = len(c["lin"]); b["lin"][i, :r] = c["lin"]; b["mlin"][i, :r] = True
        b["tidx"][i, :c["nt"]] = torch.arange(c["ne"], c["ne"] + c["nt"]); b["mtest"][i, :c["nt"]] = True
    return b


def perda(rede, cods, alvos):
    la, ls, lv, lt = rede(lote(cods))
    ya = torch.tensor([a["tipo"] for a in alvos])
    loss = F.cross_entropy(la, ya)
    ed = [i for i, a in enumerate(alvos) if a["sitio"] >= 0]
    if ed:
        ys = torch.tensor([alvos[i]["sitio"] for i in ed]); yv = torch.tensor([alvos[i]["valor"] for i in ed])
        loss = loss + F.cross_entropy(ls[ed], ys) + F.cross_entropy(lv[ed, ys], yv)
    te = [i for i, a in enumerate(alvos) if a["teste"] >= 0]
    if te:
        loss = loss + F.cross_entropy(lt[te], torch.tensor([alvos[i]["teste"] for i in te]))
    return loss


# ------------------------------------------------------------------ política (só ações válidas pelas pré-condições do runtime)
def escolher(rede, vocab, variante, mu, est, vis=None):
    vis = vis or E.visao(mu, est)
    with torch.no_grad():
        la, ls, lv, lt = rede(lote([codificar(vis, vocab, variante)]))
    pa = F.log_softmax(la[0], -1)
    validas = E.acoes_validas(mu, est)
    tipos = {a["acao"] for a in validas}
    op = []
    if "editar" in tipos:
        ps = F.log_softmax(ls[0], -1)
        melhor = None
        for a in validas:
            if a["acao"] != "editar":
                continue
            s = vis["sitios"][a["sitio"]]
            vi = val_idx(s["classe"], a["valor"], s["valor_d"])
            sc = float(ps[a["sitio"]] + F.log_softmax(lv[0, a["sitio"]], -1)[vi])
            if melhor is None or sc > melhor[0]:
                melhor = (sc, a)
        op.append((float(pa[0]) + melhor[0], melhor[1]))
    if "desfazer" in tipos:
        op.append((float(pa[1]), {"acao": "desfazer"}))
    if "testar" in tipos:
        pt = F.log_softmax(lt[0], -1)
        js = [a["teste"] for a in validas if a["acao"] == "testar"]
        j = max(js, key=lambda j: float(pt[j]))
        op.append((float(pa[2]) + float(pt[j]), {"acao": "testar", "teste": j}))
    op.append((float(pa[3]), {"acao": "pedir_contexto"}))
    op.append((float(pa[4]), {"acao": "abster"}))
    return max(op, key=lambda x: x[0])[1]


def politica(rede, vocab, variante):
    rede.eval()
    return lambda mu, est: escolher(rede, vocab, variante, mu, est)


# ------------------------------------------------------------------ treino
def _rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def preparar(exemplos, vocab, variante):
    """exemplos: lista de dicts ou caminho de um .jsonl (lido em streaming para não manter as visões em memória)"""
    if isinstance(exemplos, str):
        cods, alvos = [], []
        with open(exemplos) as f:
            for l in f:
                x = json.loads(l)
                cods.append(codificar(x["visao"], vocab, variante)); alvos.append(alvo_tensor(x["visao"], x["alvo"]))
        return cods, alvos
    return [codificar(x["visao"], vocab, variante) for x in exemplos], [alvo_tensor(x["visao"], x["alvo"]) for x in exemplos]


def vocabulario_arquivo(cam):
    vs = set()
    with open(cam) as f:
        for l in f:
            vs.update(json.loads(l)["visao"]["tokens"])
    return vocabulario([{"visao": {"tokens": sorted(vs)}}])


def exatidao(rede, cods, alvos):
    """fração de passos em que a ação completa prevista (tipo + sítio/valor ou teste), sem máscara, é a do especialista"""
    rede.eval()
    ok = 0
    with torch.no_grad():
        for i in range(0, len(cods), 256):
            la, ls, lv, lt = rede(lote(cods[i:i + 256]))
            for b, a in enumerate(alvos[i:i + 256]):
                if int(la[b].argmax()) != a["tipo"]:
                    continue
                if a["sitio"] >= 0:
                    s = int(ls[b].argmax())
                    if s != a["sitio"] or int(lv[b, s].argmax()) != a["valor"]:
                        continue
                if a["teste"] >= 0 and int(lt[b].argmax()) != a["teste"]:
                    continue
                ok += 1
    rede.train()
    return ok / max(1, len(cods))


def treinar(treino, valid, saida, semente, variante, passos=9000, lote_n=64, lr=2e-3, avaliar_cada=1000, limite_s=50 * 60,
            limite_rss=2048, log=print):
    random.seed(semente); torch.manual_seed(semente)
    enc_var = "completo" if variante == "imitacao" else variante
    vocab = vocabulario_arquivo(treino) if isinstance(treino, str) else vocabulario(treino)
    ctr, atr = preparar(treino, vocab, enc_var)
    cva, ava = preparar(valid, vocab, enc_var)
    rede = Rede(len(vocab))
    opt = torch.optim.AdamW(rede.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda p: min(1.0, (p + 1) / 300) * 0.5 * (1 + math.cos(math.pi * min(1.0, p / passos))))
    t0 = time.time()
    melhor, hist, abortado = -1.0, [], None
    os.makedirs(saida, exist_ok=True)
    r = random.Random(semente)
    idx = list(range(len(ctr)))
    p, perdas = 0, []
    while p < passos and not abortado:
        r.shuffle(idx)
        for i in range(0, len(idx) - lote_n + 1, lote_n):
            bl = idx[i:i + lote_n]
            loss = perda(rede, [ctr[j] for j in bl], [atr[j] for j in bl])
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); sched.step()
            perdas.append(loss.item()); p += 1
            if p % avaliar_cada == 0 or p == passos:
                ex = exatidao(rede, cva, ava)
                with torch.no_grad():
                    rede.eval()
                    pv = [perda(rede, cva[k:k + 256], ava[k:k + 256]).item() for k in range(0, len(cva), 256)]
                    rede.train()
                reg = {"passo": p, "perda_treino": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4),
                       "perda_validacao": round(sum(pv) / len(pv), 4), "exata_validacao": round(ex, 4), "segundos": round(time.time() - t0, 1),
                       "rss_mb": _rss()}
                hist.append(reg); log(json.dumps(reg))
                if ex > melhor:
                    melhor = ex
                    torch.save({"estado": rede.state_dict(), "vocab": vocab, "variante": variante, "enc": enc_var, "passo": p},
                               os.path.join(saida, "politica.pt"))
            if time.time() - t0 > limite_s:
                abortado = "tempo"
            elif _rss() > limite_rss:
                abortado = "rss"
            if abortado or p >= passos:
                break
    info = {"versao": VERSAO, "variante": variante, "semente": semente, "passos": p, "melhor_exata_validacao": melhor, "historico": hist,
            "segundos": round(time.time() - t0, 1), "rss_mb": _rss(), "abortado": abortado, "vocab": len(vocab), "exemplos_treino": len(ctr),
            "sha256_politica": hashlib.sha256(open(os.path.join(saida, "politica.pt"), "rb").read()).hexdigest(),
            "sha256_dados": hashlib.sha256(open(treino, "rb").read()).hexdigest() if isinstance(treino, str) else None,
            "sha256_validacao": hashlib.sha256(open(valid, "rb").read()).hexdigest() if isinstance(valid, str) else None}
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


def carregar(cam):
    d = torch.load(os.path.join(cam, "politica.pt"), weights_only=False)
    rede = Rede(len(d["vocab"]))
    rede.load_state_dict(d["estado"]); rede.eval()
    return rede, d["vocab"], d["enc"]

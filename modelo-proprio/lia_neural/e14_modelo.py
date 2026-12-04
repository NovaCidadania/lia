"""E14: rede que pontua movimentos de edição AST (P-rank, P-traj, P-RL) e parser neural do pedido (docs/avaliacao/E14.md §5).

Política: [G] + tokens da IR de D (nomes anonimizados) + linhas do contrato → transformer (2 camadas, d=64). Movimento = contexto do
nó + classe/rótulo/novo valor + tipo (aplicar/substituir/remover) + features do resultado SE o programa resultante já foi executado.
Variantes: completo, sem_pedido, sem_estado, sem_feedback. Nenhum rótulo do avaliador entra na codificação."""
import hashlib, json, math, os, random, resource, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e14_ambiente as E, e14_ir as IR, e14_pedido as PD

VERSAO = "lia-e14-modelo/1"
D, CAMADAS, CABECAS, FF = 64, 2, 4, 128
MAXEX = 6
F_LIN, F_MOV, F_GLOB = 28, 8, 12 + len(PD.TODAS_PROPS) + 2 + 2
CLASSES = IR.CLASSES_EDICAO
torch.set_num_threads(2)


def _rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def _enc(v):
    if v is None or v == "erro":
        return [0.0, 0.0, 0.0, 0.0]
    if isinstance(v, bool):
        return [1.0, float(v), 0.0, 0.0]
    if isinstance(v, list):
        return [0.0, len(v) / 8.0, (sum(v) / 20.0) if v else 0.0, 1.0]
    return [0.0, max(-3.0, min(3.0, v / 10.0)), math.copysign(math.log1p(abs(v)), v) / 4.0, 0.0]


def _args(a):
    f = []
    for x in (a + [None, None, None])[:3]:
        if isinstance(x, list):
            f += [1.0, len(x) / 8.0, (sum(x) / 20.0) if x else 0.0, ((min(x) / 10.0) if x else 0.0)]
        elif x is None:
            f += [0.0] * 4
        else:
            f += [0.0, 0.0, 0.0, x / 10.0]
    return f + [0.0] * (16 - len(f))


# ------------------------------------------------------------------ tarefa estática
def rotulo_valor(mu, e, nomes):
    n = e["novo"]
    cl = e["classe"]
    if cl in ("cmp", "arit", "log"):
        return "op:" + n[1]
    if cl == "const":
        return "i%d" % max(-5, min(20, n[1]))
    if cl == "var":
        return "var:" + nomes.get(n[1], "v?")
    if cl == "minmax":
        return "fn:" + n[1]
    if cl == "bool":
        return "T" if n[1] else "F"
    return cl + ":" + e["rotulo"]


def estatica(mu):
    toks, pos, nomes = IR.tokens(mu.fn_d)
    eds = []
    for e in mu.eds:
        eds.append([pos.get(tuple(e["caminho"]), 0), CLASSES.index(e["classe"]), e["rotulo"], rotulo_valor(mu, e, nomes)])
    ex = [[_args(a), _enc(y)] for a, y in mu.ex[:MAXEX]]
    return {"id": mu.t["id"], "toks": toks, "eds": eds, "ex": ex, "props": list(mu.props), "lang": mu.L, "nchecks": mu.nchecks}


def vocabulario(estats):
    vs, rs = set(), set()
    for s in estats:
        vs.update(s["toks"])
        for _, _, rot, val in s["eds"]:
            rs.add(rot); vs.add(val)
    v = ["<pad>", "<desc>", "<cod>"] + sorted(vs)
    r = ["<desc>"] + sorted(rs)
    return {"tok": {w: i for i, w in enumerate(v)}, "rot": {w: i for i, w in enumerate(r)}}


class TarefaT:
    def __init__(self, s, vocab):
        tv, rv = vocab["tok"], vocab["rot"]
        self.s = s
        self.tok = torch.tensor([tv.get(w, 1) for w in s["toks"]], dtype=torch.long)
        self.E = len(s["eds"])
        self.epos = torch.tensor([e[0] for e in s["eds"]], dtype=torch.long)
        self.ecl = torch.tensor([e[1] for e in s["eds"]], dtype=torch.long)
        self.erot = torch.tensor([rv.get(e[2], 0) for e in s["eds"]], dtype=torch.long)
        self.eval = torch.tensor([tv.get(e[3], 1) for e in s["eds"]], dtype=torch.long)
        self.ne = len(s["ex"])
        self.exs = s["ex"]


def dinamica(mu, est):
    """resumo observável do estado: só programas executados"""
    S = tuple(est["S"])
    k = mu.idx[S]
    ex = set(est["exec"])
    tent = est["tentados"].get(json.dumps(list(S)), [])
    movs = []
    for a in range(2 * mu.E):
        S2 = mu.mover(S, a)
        if S2 is None:
            movs.append(None); continue
        k2 = mu.idx[S2]
        tipo = 2 if a >= mu.E else (1 if any(mu.cam[s] == mu.cam[a] for s in S) else 0)
        if k2 in ex:
            movs.append([tipo, 1, mu.checks[k2], int(a in tent)])
        else:
            movs.append([tipo, 0, -1, int(a in tent)])
    linhas = []
    for j in range(min(mu.ne, MAXEX)):
        y = mu.ex[j][1]
        oc = mu.tab[k][0][j]
        melhor = any(mu.ok_ex[x][j] for x in ex)
        linhas.append([int(mu.ok_ex[0][j]), int(mu.ok_ex[k][j]), int(melhor), oc])
    props = [int(v) for v in mu.tab[k][1]]
    return {"S": list(S), "aplicadas": list(S), "movs": movs, "linhas": linhas, "props_ok": props, "checks": mu.checks[k], "melhor": est["melhor"],
            "execucoes": est["execucoes"], "movimentos": est["movimentos"]}


def codificar(tt, dy, variante):
    sf, sp, se = variante == "sem_feedback", variante == "sem_pedido", variante == "sem_estado"
    s = tt.s
    nc = max(1, s["nchecks"])
    lin = []
    for j in range(tt.ne):
        args, y = tt.exs[j]
        d0, dc, db, oc = dy["linhas"][j]
        estat = [0.0] * 20 if sp else args + y
        din = [0.0] * 8 if sf else [float(d0), float(dc), float(db), float(oc == "erro")] + _enc(None if isinstance(oc, str) else oc)
        lin.append(estat + din)
    movs = dy["movs"]
    M = len(movs)
    mf = torch.zeros(M, F_MOV)
    mtipo = torch.zeros(M, dtype=torch.long)
    valid = torch.zeros(M, dtype=torch.bool)
    for a, m in enumerate(movs):
        if m is None:
            continue
        valid[a] = True
        tipo, exe, chk, tent = m
        mtipo[a] = tipo
        mf[a, 0] = float(tent)
        mf[a, 1] = float(a < tt.E and a in dy["aplicadas"])
        if not sf and exe:
            mf[a, 2] = 1.0
            mf[a, 3] = chk / nc
            mf[a, 4] = (chk - dy["checks"]) / nc
            mf[a, 5] = float(chk == s["nchecks"])
            mf[a, 6] = float(chk > dy["checks"])
            mf[a, 7] = float(chk < dy["checks"])
    pr = [0.0] * len(PD.TODAS_PROPS)
    if not sp:
        for p in s["props"]:
            pr[PD.TODAS_PROPS.index(p)] = 1.0
    pok = [0.0, 0.0]
    if not sf:
        for i, v in enumerate(dy["props_ok"][:2]):
            pok[i] = float(v)
    glob = [dy["execucoes"] / 12.0, dy["movimentos"] / 24.0, 0.0 if sf else dy["checks"] / nc, 0.0 if sf else dy["melhor"] / nc,
            len(dy["aplicadas"]) / 2.0, float(s["lang"] == "py"), float(s["lang"] == "js"), tt.ne / 6.0, len(s["props"]) / 2.0 if not sp else 0.0,
            float(dy["movimentos"] == 0), 0.0, 0.0] + pr + pok + [0.0, 0.0]
    return {"tok": torch.full_like(tt.tok, 2) if se else tt.tok, "lin": torch.tensor(lin, dtype=torch.float).reshape(-1, F_LIN),
            "mlin": torch.ones(tt.ne, dtype=torch.bool) if not sp else torch.zeros(tt.ne, dtype=torch.bool),
            "glob": torch.tensor(glob, dtype=torch.float), "mf": mf, "mtipo": mtipo, "valid": valid, "E": tt.E, "epos": tt.epos, "ecl": tt.ecl,
            "erot": tt.erot, "eval": tt.eval, "se": se}


class Rede(nn.Module):
    def __init__(self, nt, nr):
        super().__init__()
        self.emb = nn.Embedding(nt, D, padding_idx=0)
        self.pemb = nn.Embedding(256, D)
        self.tipo = nn.Embedding(3, D)
        self.lin = nn.Sequential(nn.Linear(F_LIN, D), nn.GELU(), nn.Linear(D, D))
        self.glob = nn.Sequential(nn.Linear(F_GLOB, D), nn.GELU(), nn.Linear(D, D))
        cam = nn.TransformerEncoderLayer(D, CABECAS, FF, dropout=0.0, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, CAMADAS, enable_nested_tensor=False)
        self.ecl = nn.Embedding(len(CLASSES), D)
        self.erot = nn.Embedding(nr, D)
        self.mtipo = nn.Embedding(3, D)
        self.mf = nn.Sequential(nn.Linear(F_MOV, D), nn.GELU(), nn.Linear(D, D))
        self.sc = nn.Sequential(nn.Linear(2 * D, D), nn.GELU(), nn.Linear(D, 1))

    def forward(self, b):
        B, L = b["tok"].shape
        xt = self.emb(b["tok"]) + self.pemb(torch.arange(L).clamp(max=255)).unsqueeze(0) + self.tipo.weight[0]
        xl = self.lin(b["lin"]) + self.tipo.weight[1]
        xg = (self.glob(b["glob"]) + self.tipo.weight[2]).unsqueeze(1)
        mask = torch.cat([torch.zeros(B, 1, dtype=torch.bool), ~b["mtok"], ~b["mlin"]], 1)
        h = self.enc(torch.cat([xg, xt, xl], 1), src_key_padding_mask=mask)
        g = h[:, 0]
        ht = h[:, 1:1 + L]
        E_ = b["epos"].shape[1]
        ctx = torch.gather(ht, 1, b["epos"].unsqueeze(-1).expand(-1, -1, D)) * b["ctx_on"].view(B, 1, 1)
        ed = ctx + self.ecl(b["ecl"]) + self.erot(b["erot"]) + self.emb(b["eval"])  # B,E,D
        mv = torch.cat([ed, ed], 1) + self.mtipo(b["mtipo"]) + self.mf(b["mf"])  # B,2E,D
        sc = self.sc(torch.cat([mv, g.unsqueeze(1).expand(-1, 2 * E_, -1)], -1)).squeeze(-1)
        return sc.masked_fill(~b["valid"], -1e9)


def lote(cods):
    B = len(cods)
    L = max(len(c["tok"]) for c in cods); R = max(1, max(len(c["lin"]) for c in cods)); E_ = max(c["E"] for c in cods)
    b = {"tok": torch.zeros(B, L, dtype=torch.long), "mtok": torch.zeros(B, L, dtype=torch.bool), "lin": torch.zeros(B, R, F_LIN),
         "mlin": torch.zeros(B, R, dtype=torch.bool), "glob": torch.stack([c["glob"] for c in cods]), "epos": torch.zeros(B, E_, dtype=torch.long),
         "ecl": torch.zeros(B, E_, dtype=torch.long), "erot": torch.zeros(B, E_, dtype=torch.long), "eval": torch.zeros(B, E_, dtype=torch.long),
         "mtipo": torch.zeros(B, 2 * E_, dtype=torch.long), "mf": torch.zeros(B, 2 * E_, F_MOV), "valid": torch.zeros(B, 2 * E_, dtype=torch.bool),
         "ctx_on": torch.tensor([0.0 if c["se"] else 1.0 for c in cods])}
    for i, c in enumerate(cods):
        n = len(c["tok"]); b["tok"][i, :n] = c["tok"]; b["mtok"][i, :n] = True
        r = len(c["lin"]); b["lin"][i, :r] = c["lin"]; b["mlin"][i, :r] = c["mlin"]
        e = c["E"]
        b["epos"][i, :e] = c["epos"]; b["ecl"][i, :e] = c["ecl"]; b["erot"][i, :e] = c["erot"]; b["eval"][i, :e] = c["eval"]
        for parte, off in ((slice(0, e), 0), (slice(e, 2 * e), E_)):
            b["mtipo"][i, off:off + e] = c["mtipo"][parte]; b["mf"][i, off:off + e] = c["mf"][parte]; b["valid"][i, off:off + e] = c["valid"][parte]
    return b, E_


def idx_lote(a, E, E_):
    return a if a < E else E_ + (a - E)


def de_lote(a, E, E_):
    return a if a < E_ else E + (a - E_)


# ------------------------------------------------------------------ política
class Politica:
    def __init__(self, rede, vocab, variante, modo, amostrar=False, semente=0):
        self.rede, self.vocab, self.variante, self.modo = rede, vocab, variante, modo
        self.amostrar = amostrar
        self.r = random.Random(semente)
        self._tt = {}
        self.rede.eval()
        self._hill = E.hill(self._ordenar)

    def _tarefa(self, mu):
        k = mu.t["id"]
        if k not in self._tt:
            if len(self._tt) > 64:
                self._tt.clear()
            self._tt[k] = TarefaT(estatica(mu), self.vocab)
        return self._tt[k]

    def escores(self, mu, est):
        tt = self._tarefa(mu)
        c = codificar(tt, dinamica(mu, est), self.variante)
        with torch.no_grad():
            b, E_ = lote([c])
            lg = self.rede(b)[0]
        return torch.cat([lg[:tt.E], lg[E_:E_ + tt.E]])

    def _ordenar(self, mu, est, vs):
        s = self.escores(mu, est)
        return sorted(vs, key=lambda a: -float(s[a]))

    def __call__(self, mu, est):
        if self.modo == "rank":
            return self._hill(mu, est)
        s = self.escores(mu, est)
        vs = mu.validos(tuple(est["S"]))
        if not vs:
            return None
        if self.amostrar:
            p = torch.softmax(torch.stack([s[a] for a in vs]), 0)
            return vs[int(torch.multinomial(p, 1))]
        return max(vs, key=lambda a: float(s[a]))


def carregar(cam, amostrar=False):
    d = torch.load(os.path.join(cam, "politica.pt"), weights_only=False)
    rede = Rede(len(d["vocab"]["tok"]), len(d["vocab"]["rot"]))
    rede.load_state_dict(d["estado"]); rede.eval()
    return Politica(rede, d["vocab"], d["enc"], d["modo"], amostrar=amostrar)


# ------------------------------------------------------------------ treino supervisionado (rank: multi-positivo; traj: especialista)
def perda_sup(rede, cods, alvos, modo):
    b, E_ = lote(cods)
    lg = rede(b)
    loss = 0.0
    for i, (c, al) in enumerate(zip(cods, alvos)):
        if modo == "rank":
            idx = torch.tensor([idx_lote(a, c["E"], E_) for a in al])
            loss = loss + torch.logsumexp(lg[i], 0) - torch.logsumexp(lg[i, idx], 0)
        else:
            loss = loss + torch.logsumexp(lg[i], 0) - lg[i, idx_lote(al, c["E"], E_)]
    return loss / len(cods)


def acerto(rede, tts, estados, variante, modo):
    rede.eval()
    ok = 0
    with torch.no_grad():
        for i in range(0, len(estados), 64):
            bl = estados[i:i + 64]
            cods = [codificar(tts[s["t"]], s["dy"], variante) for s in bl]
            b, E_ = lote(cods)
            lg = rede(b)
            for k, (c, s) in enumerate(zip(cods, bl)):
                a = de_lote(int(lg[k].argmax()), c["E"], E_)
                ok += (a in s["pos"]) if modo == "rank" else (a == s["esp"])
    rede.train()
    return ok / max(1, len(estados))


def treinar(estats, estados, estats_val, est_val, saida, semente, variante, modo, passos=8000, lote_n=32, lr=1e-3, avaliar_cada=500,
            limite_s=40 * 60, limite_rss=2048, log=None, extra=None):
    log = log or (lambda s: print(s, flush=True))
    random.seed(semente); torch.manual_seed(semente)
    vocab = vocabulario(estats)
    tts = {s["id"]: TarefaT(s, vocab) for s in estats}
    ttv = {s["id"]: TarefaT(s, vocab) for s in estats_val}
    rede = Rede(len(vocab["tok"]), len(vocab["rot"]))
    opt = torch.optim.AdamW(rede.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda p: min(1.0, (p + 1) / 200) * 0.5 * (1 + math.cos(math.pi * min(1.0, p / passos))))
    os.makedirs(saida, exist_ok=True)
    r = random.Random(semente)
    us = [s for s in estados if (s["pos"] if modo == "rank" else s["esp"] is not None)]
    t0, p, perdas, melhor, hist, abort = time.time(), 0, [], -1.0, [], None
    while p < passos and not abort:
        r.shuffle(us)
        for i in range(0, len(us) - lote_n + 1, lote_n):
            bl = us[i:i + lote_n]
            cods = [codificar(tts[s["t"]], s["dy"], variante) for s in bl]
            loss = perda_sup(rede, cods, [s["pos"] if modo == "rank" else s["esp"] for s in bl], modo)
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); sched.step()
            perdas.append(loss.item()); p += 1
            if p % avaliar_cada == 0 or p == passos:
                v = acerto(rede, ttv, est_val, variante, modo)
                reg = {"passo": p, "perda": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4), "acerto_validacao": round(v, 4),
                       "segundos": round(time.time() - t0, 1), "rss_mb": _rss()}
                hist.append(reg); log(json.dumps(reg))
                if v > melhor:
                    melhor = v
                    torch.save({"estado": rede.state_dict(), "vocab": vocab, "enc": variante, "modo": modo, "passo": p}, os.path.join(saida, "politica.pt"))
            if time.time() - t0 > limite_s:
                abort = "tempo"
            elif _rss() > limite_rss:
                abort = "rss"
            if abort or p >= passos:
                break
    info = {"versao": VERSAO, "variante": variante, "modo": modo, "semente": semente, "passos": p, "melhor_acerto_validacao": melhor, "historico": hist,
            "segundos": round(time.time() - t0, 1), "rss_mb": _rss(), "abortado": abort, "estados": len(us),
            "sha256_politica": hashlib.sha256(open(os.path.join(saida, "politica.pt"), "rb").read()).hexdigest()}
    info.update(extra or {})
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


# ------------------------------------------------------------------ piloto de RL (REINFORCE com linha de base de grupo)
def treinar_rl(cam_ini, mundos, saida, semente, avaliar_fn, minutos=15, grupo=4, lote_tarefas=8, lr=2e-4, ent=0.01, avaliar_cada=40, log=None):
    """mundos: lista de Mundo de TREINO (recompensa: 1 se verificada − 0,02 por execução; nunca ocultos). avaliar_fn(pol) → sucesso na validação."""
    log = log or (lambda s: print(s, flush=True))
    random.seed(semente); torch.manual_seed(semente)
    d = torch.load(os.path.join(cam_ini, "politica.pt"), weights_only=False)
    rede = Rede(len(d["vocab"]["tok"]), len(d["vocab"]["rot"]))
    rede.load_state_dict(d["estado"])
    vocab, variante = d["vocab"], d["enc"]
    opt = torch.optim.AdamW(rede.parameters(), lr=lr)
    pol = Politica(rede, vocab, variante, "traj")
    os.makedirs(saida, exist_ok=True)
    r = random.Random(semente)
    t0, it, hist, melhor = time.time(), 0, [], -1.0
    v0 = avaliar_fn(pol); rede.train()
    hist.append({"iteracao": 0, "sucesso_validacao": v0}); log(json.dumps(hist[-1]))
    torch.save({"estado": rede.state_dict(), "vocab": vocab, "enc": variante, "modo": "traj", "passo": 0}, os.path.join(saida, "politica.pt"))
    melhor = v0
    while time.time() - t0 < minutos * 60:
        it += 1
        perdas, recs = [], []
        for mu in r.sample(mundos, lote_tarefas):
            tt = pol._tarefa(mu)
            trajs = []
            for g in range(grupo):
                est = E.estado_inicial(mu)
                logps, ents = [], []
                while est["decisao"] is None:
                    vs = mu.validos(tuple(est["S"]))
                    if not vs:
                        break
                    c = codificar(tt, dinamica(mu, est), variante)
                    b, E_ = lote([c])
                    lg = rede(b)[0]
                    sel = torch.stack([lg[idx_lote(a, tt.E, E_)] for a in vs])
                    lp = torch.log_softmax(sel, 0)
                    j = int(torch.multinomial(lp.exp().detach(), 1))
                    logps.append(lp[j]); ents.append(-(lp.exp() * lp).sum())
                    est = E.passo(mu, est, vs[j])
                rec = (1.0 if est["decisao"] == "verificada" else 0.0) - 0.02 * est["execucoes"]
                trajs.append((rec, logps, ents))
            m = sum(x[0] for x in trajs) / grupo
            sd = (sum((x[0] - m) ** 2 for x in trajs) / grupo) ** 0.5 + 1e-6
            for rec, logps, ents in trajs:
                if logps:
                    perdas.append(-((rec - m) / sd) * torch.stack(logps).sum() - ent * torch.stack(ents).sum())
                recs.append(rec)
        if perdas:
            loss = torch.stack(perdas).mean()
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step()
        reg = {"iteracao": it, "recompensa_media": round(sum(recs) / len(recs), 4), "segundos": round(time.time() - t0, 1)}
        if it % avaliar_cada == 0:
            rede.eval(); reg["sucesso_validacao"] = avaliar_fn(pol); rede.train()
            if reg["sucesso_validacao"] > melhor:
                melhor = reg["sucesso_validacao"]
                torch.save({"estado": rede.state_dict(), "vocab": vocab, "enc": variante, "modo": "traj", "passo": it}, os.path.join(saida, "politica.pt"))
        hist.append(reg)
        if it % 10 == 0 or "sucesso_validacao" in reg:
            log(json.dumps(reg))
    info = {"versao": VERSAO, "modo": "rl", "semente": semente, "iteracoes": it, "sucesso_validacao_inicial": v0, "melhor_sucesso_validacao": melhor,
            "historico": hist, "segundos": round(time.time() - t0, 1), "rss_mb": _rss(),
            "sha256_politica": hashlib.sha256(open(os.path.join(saida, "politica.pt"), "rb").read()).hexdigest()}
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


# ------------------------------------------------------------------ parser neural
CLASSES_FRASE = ("abertura", "ruido", "exemplo") + tuple("prop:" + p for p in PD.TODAS_PROPS)
PAPEIS = ("arg0", "arg1", "arg2", "saida", "nenhum")


def _val_feat(v):
    if isinstance(v, bool):
        return [0.0, 0.0, 1.0, float(v), 0.0]
    if isinstance(v, list):
        return [1.0, 0.0, 0.0, len(v) / 8.0, 0.0]
    return [0.0, 1.0, 0.0, 0.0, v / 10.0]


def exemplos_parser(ts):
    """frases rotuladas a partir das tarefas (rótulos do gerador; só treino/validação)"""
    out = []
    for t in ts:
        f, pn = t["fn_d"]["nome"], [n for n, _ in t["params"]]
        frases = t["pedido_texto"].split("\n")
        for fr, m in zip(frases, t["frases"]):
            toks, vals = PD.tokenizar(fr, f, pn)
            cl = m["tipo"] if m["tipo"] != "prop" else "prop:" + m["prop"]
            papeis = list(m["papeis"]) if m["tipo"] == "exemplo" else ["nenhum"] * len(vals)
            assert len(papeis) == len(vals), (fr, papeis)
            out.append({"toks": toks, "vals": [v for _, v in vals], "vpos": [p for p, _ in vals], "classe": cl, "papeis": papeis, "n": len(pn)})
    return out


class RedeParser(nn.Module):
    def __init__(self, nv):
        super().__init__()
        self.emb = nn.Embedding(nv, D, padding_idx=0)
        self.pemb = nn.Embedding(96, D)
        self.vf = nn.Linear(5, D)
        cam = nn.TransformerEncoderLayer(D, CABECAS, FF, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, CAMADAS, enable_nested_tensor=False)
        self.cls = nn.Linear(D, len(CLASSES_FRASE))
        self.papel = nn.Linear(D, len(PAPEIS))

    def forward(self, tok, vf, m):
        L = tok.shape[1]
        x = self.emb(tok) + self.pemb(torch.arange(L).clamp(max=95)).unsqueeze(0) + self.vf(vf)
        h = self.enc(x, src_key_padding_mask=~m)
        return self.cls(h[:, 0]), self.papel(h)


def _cod_frase(fr, vocab):
    toks = ["<cls>"] + fr["toks"]
    ids = [vocab.get(w, 1) for w in toks]
    vf = [[0.0] * 5 for _ in toks]
    for p, v in zip(fr["vpos"], fr["vals"]):
        vf[p + 1] = _val_feat(v)
    return ids[:96], vf[:96]


def _lote_frases(frs, vocab):
    cods = [_cod_frase(f, vocab) for f in frs]
    L = max(len(c[0]) for c in cods)
    tok = torch.zeros(len(frs), L, dtype=torch.long); vf = torch.zeros(len(frs), L, 5); m = torch.zeros(len(frs), L, dtype=torch.bool)
    for i, (ids, v) in enumerate(cods):
        tok[i, :len(ids)] = torch.tensor(ids); vf[i, :len(ids)] = torch.tensor(v); m[i, :len(ids)] = True
    return tok, vf, m


def treinar_parser(frases_tr, ts_val, saida, semente, minutos=10, passos=4000, log=None):
    log = log or (lambda s: print(s, flush=True))
    random.seed(semente); torch.manual_seed(semente)
    vs = sorted({w for f in frases_tr for w in f["toks"]})
    vocab = {w: i for i, w in enumerate(["<pad>", "<unk>", "<cls>"] + vs)}
    rede = RedeParser(len(vocab))
    opt = torch.optim.AdamW(rede.parameters(), lr=1e-3, weight_decay=0.01)
    r = random.Random(semente)
    os.makedirs(saida, exist_ok=True)
    t0, p, melhor, hist = time.time(), 0, -1.0, []
    while p < passos and time.time() - t0 < minutos * 60:
        bl = r.sample(frases_tr, 64)
        # substitui palavras por <unk> com prob. 0,1 (robustez a palavras não vistas)
        bl2 = [dict(f, toks=[(w if r.random() > 0.1 or w.startswith("<") else "<unk>") for w in f["toks"]]) for f in bl]
        tok, vf, m = _lote_frases(bl2, vocab)
        lc, lp = rede(tok, vf, m)
        loss = F.cross_entropy(lc, torch.tensor([CLASSES_FRASE.index(f["classe"]) for f in bl]))
        alvo, sel = [], []
        for i, f in enumerate(bl):
            for vp, pp in zip(f["vpos"], f["papeis"]):
                if vp + 1 < 96:
                    sel.append((i, vp + 1)); alvo.append(PAPEIS.index(pp))
        if sel:
            ii = torch.tensor([s[0] for s in sel]); jj = torch.tensor([s[1] for s in sel])
            loss = loss + F.cross_entropy(lp[ii, jj], torch.tensor(alvo))
        opt.zero_grad(); loss.backward(); opt.step(); p += 1
        if p % 250 == 0:
            rede.eval()
            acc = sum(PD.contrato_igual(parse_neural(rede, vocab, t["pedido_texto"], t["fn_d"]["nome"], [n for n, _ in t["params"]]), t["contrato"]) for t in ts_val) / len(ts_val)
            rede.train()
            hist.append({"passo": p, "perda": round(loss.item(), 4), "contrato_exato_validacao": round(acc, 4), "segundos": round(time.time() - t0, 1)})
            log(json.dumps(hist[-1]))
            if acc > melhor:
                melhor = acc
                torch.save({"estado": rede.state_dict(), "vocab": vocab}, os.path.join(saida, "parser.pt"))
    info = {"versao": VERSAO, "semente": semente, "passos": p, "melhor_validacao": melhor, "historico": hist, "segundos": round(time.time() - t0, 1),
            "sha256": hashlib.sha256(open(os.path.join(saida, "parser.pt"), "rb").read()).hexdigest()}
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


def parse_neural(rede, vocab, texto, f, params):
    c = PD.contrato_vazio()
    frs = []
    for fr in texto.split("\n"):
        toks, vals = PD.tokenizar(fr, f, params)
        frs.append({"toks": toks, "vals": [v for _, v in vals], "vpos": [p for p, _ in vals]})
    with torch.no_grad():
        tok, vf, m = _lote_frases(frs, vocab)
        lc, lp = rede(tok, vf, m)
    n = len(params)
    for i, fr in enumerate(frs):
        cl = CLASSES_FRASE[int(lc[i].argmax())]
        if cl.startswith("prop:"):
            c["props"].append(cl[5:])
        elif cl == "exemplo":
            pap = {}
            for vp, v in zip(fr["vpos"], fr["vals"]):
                if vp + 1 >= 96:
                    continue
                nome = PAPEIS[int(lp[i, vp + 1].argmax())]
                if nome != "nenhum" and nome not in pap:
                    pap[nome] = v
            if all(("arg%d" % j) in pap for j in range(n)) and "saida" in pap:
                c["exemplos"].append(([pap["arg%d" % j] for j in range(n)], pap["saida"]))
    c["props"] = sorted(set(c["props"]))
    return c


def carregar_parser(cam):
    d = torch.load(os.path.join(cam, "parser.pt"), weights_only=False)
    rede = RedeParser(len(d["vocab"]))
    rede.load_state_dict(d["estado"]); rede.eval()
    return rede, d["vocab"]

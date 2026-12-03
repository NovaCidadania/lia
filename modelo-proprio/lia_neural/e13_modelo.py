"""E13: rede pequena que ORDENA as ações enumeradas pelo runtime (executar candidato tipado, revelar teste) — docs/avaliacao/E13.md §6.

Representação compacta por tarefa (calculada uma vez a partir do runtime) + estado pequeno (executados, revelados, verificador, passo).
Os esperados dos testes de aceitação ficam na tarefa compacta só para calcular o resultado dos testes JÁ revelados; um teste automático
confere que mudar esperados não revelados não muda a codificação.

Rede: codificador (2 camadas, d=64) sobre [GLOBAL] + código de D (sítios marcados) + linhas; candidato = soma, sobre suas edições, do
embedding contextual do sítio + embedding do valor + MLP das features de execução; atenção do candidato sobre os já executados;
teste = linha + features de discordância. Uma softmax sobre todas as ações válidas.
Variantes: completo, pref (mesma rede, perda de preferência), sem_pedido, sem_estado, sem_feedback."""
import hashlib, json, math, os, random, resource, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e12_modelo as M12, e13_ambiente as E, e13_tarefas as T

VERSAO = "lia-e13-modelo/1"
D, CAMADAS, CABECAS, FF = 64, 2, 4, 128
NV = 17
MAXR = 10
ERRO = -(10 ** 9)
F_SIT, F_LIN, F_DIN, F_TST, F_GLOB = 5 + 5 + NV, 3 + 19 + 3 + 3 + 5 + 2, 1 + MAXR + 4, 3, 9 + 3 + 2 + 8 + 2
torch.set_num_threads(2)


def _oh(n, i):
    v = [0.0] * n
    if i is not None and 0 <= i < n:
        v[i] = 1.0
    return v


def _inp(xs, k):
    n = len(xs)
    f = [k / 5.0, n / 8.0, float(n == 0)] + [sum(x == k + d for x in xs) / 3.0 for d in range(-3, 4)]
    f += [sum(x > k for x in xs) / 8.0, sum(x < k for x in xs) / 8.0, sum(x % 2 == 0 for x in xs) / 8.0, sum(x % 2 != 0 for x in xs) / 8.0,
          sum(x < 0 for x in xs) / 8.0, sum(xs) / 20.0, sum(x * x for x in xs) / 100.0, (min(xs) - k) / 10.0 if xs else 0.0,
          (max(xs) - k) / 10.0 if xs else 0.0]
    return f


def _num(v):
    return ERRO if v == "erro" else int(v)


# ------------------------------------------------------------------ tarefa compacta (a partir do runtime; sem ocultos)
def compacto(mu):
    toks, pos = T.tokens_codigo(mu.t_esq, mu.sts, mu.d, mu.lang, mu.t["nomes"])
    R = mu.ne + mu.nt
    linhas = [(list(xs), k, y, mu.saida(mu.iD, j)) for j, (xs, k, y) in enumerate(mu.ex)]
    linhas += [(list(xs), k, mu.esperado(j), mu.saida(mu.iD, mu.ne + j)) for j, (xs, k) in enumerate(mu.tx)]
    ced = []
    for i in mu.cands:
        ced.append([[s, M12.val_idx(mu.sts[s]["classe"], v, mu.d[s])] for s, v in mu.edicoes[i]])
    return {"id": mu.t["id"], "familia": mu.t["familia"], "lang": mu.lang, "tokens": toks, "pos": pos,
            "sitios": [[s["classe"], s["papel"], M12.val_idx(s["classe"], mu.d[i], mu.d[i])] for i, s in enumerate(mu.sts)],
            "props": list(mu.props), "ne": mu.ne, "nt": mu.nt, "linhas": linhas, "cand_ed": ced,
            "cand_out": [[mu.tab.out[i][j] for j in range(R)] for i in mu.cands], "cand_pv": [len(mu.pviol[i]) for i in mu.cands]}


def estado_compacto(mu, est):
    pos = {i: n for n, i in enumerate(mu.cands)}
    return {"executados": [pos[i] for i in est["executados"]], "revelados": list(est["revelados"]), "verificador": est["verificador"],
            "passo": len(est["historico"])}


class TarefaT:
    """tensores estáticos de uma tarefa compacta"""

    def __init__(self, c, vocab):
        self.c = c
        self.ne, self.nt = c["ne"], c["nt"]
        self.R = self.ne + self.nt
        self.tok = torch.tensor([vocab.get(w, vocab["<desc>"]) for w in c["tokens"]], dtype=torch.long)
        self.tok_sem = torch.full((len(c["pos"]),), vocab["<sitio>"], dtype=torch.long)
        self.pos = torch.tensor(c["pos"], dtype=torch.long)
        self.sit = torch.tensor([_oh(5, T.CLASSES_SITIO.index(a)) + _oh(5, T.PAPEIS.index(b)) + _oh(NV, v) for a, b, v in c["sitios"]], dtype=torch.float)
        self.rin = torch.tensor([_inp(xs, k) for xs, k, _, _ in c["linhas"]], dtype=torch.float)
        self.esp = [y for _, _, y, _ in c["linhas"]]
        self.obs = [o for _, _, _, o in c["linhas"]]
        N = len(c["cand_ed"])
        self.N = N
        self.cs = torch.full((N, 2), -1, dtype=torch.long); self.cv = torch.zeros(N, 2, dtype=torch.long)
        for n, ed in enumerate(c["cand_ed"]):
            for e, (s, v) in enumerate(ed[:2]):
                self.cs[n, e] = s; self.cv[n, e] = v
        self.cne = torch.tensor([len(ed) for ed in c["cand_ed"]], dtype=torch.long)
        self.out = torch.tensor([[_num(v) for v in o] for o in c["cand_out"]], dtype=torch.long) if N else torch.zeros(0, self.R, dtype=torch.long)
        espv = torch.tensor([_num(v) for v in self.esp], dtype=torch.long)
        self.eq = self.out == espv.unsqueeze(0)
        self.agree_d = self.out == torch.tensor([_num(v) for v in self.obs], dtype=torch.long).unsqueeze(0)
        self.pv = torch.tensor(c["cand_pv"], dtype=torch.float)
        self.props = [float(p in c["props"]) for p in T.PROP_IDS]
        self.lang = _oh(2, T.LINGUAGENS.index(c["lang"]))


def _enc2(v):
    return M12._enc(v)


def codificar(tt, st, variante):
    """tensores de um estado; usa esperado de teste só se revelado"""
    sf, sp, se = variante == "sem_feedback", variante == "sem_pedido", variante == "sem_estado"
    ne, nt, R = tt.ne, tt.nt, tt.R
    rev = set(st["revelados"])
    conhecido = [not sp for _ in range(ne)] + [j in rev for j in range(nt)]
    lin, mlin = [], []
    for r in range(R):
        tipo = 0 if r < ne else (1 if (r - ne) in rev else 2)
        esp = tt.esp[r] if conhecido[r] and not (sf and tipo == 1) else None
        obs = None if sf else tt.obs[r]
        f_esp = [float(esp is not None)] + _enc2(esp)
        f_obs = [float(obs is not None), float(obs == "erro")] + _enc2(obs if obs != "erro" else None)[:1]
        if esp is not None and obs is not None and obs != "erro" and esp != "erro":
            dv = obs - esp
            f_dif = _enc2(dv) + _oh(3, (dv > 0) - (dv < 0) + 1)
        else:
            f_dif = [0.0] * 5
        f_p = [float(esp is not None and obs is not None and obs == esp), float(esp is not None and obs is not None and obs != esp)]
        lin.append(_oh(3, tipo) + tt.rin[r].tolist() + f_esp + f_obs + f_dif + f_p)
        mlin.append(not (sp and r < ne))
    N = tt.N
    exe = st["executados"]
    din = torch.zeros(N, F_DIN)
    if N:
        din[exe, 0] = 1.0
        if not sf and exe:
            kn = torch.tensor(conhecido, dtype=torch.bool)
            eqk = tt.eq[exe][:, :R].float() * 2 - 1
            eqk = eqk * kn.float()
            pad = torch.zeros(len(exe), MAXR)
            pad[:, :R] = eqk
            din[exe, 1:1 + MAXR] = pad
            nk = max(1, int(kn.sum()))
            falhas = ((~tt.eq[exe]) & kn).sum(1).float()
            din[exe, 1 + MAXR] = falhas / nk
            din[exe, 2 + MAXR] = (falhas == 0).float()
            din[exe, 3 + MAXR] = 0.0 if sp else (tt.pv[exe] > 0).float()
            din[exe, 4 + MAXR] = tt.agree_d[exe][:, ne:].float().mean(1) if nt else 0.0
    # testes não revelados: discordância entre executados que passam no conhecido; algum aprovado concorda com D
    tst = torch.zeros(nt, F_TST)
    if not sf and exe:
        kn = torch.tensor(conhecido, dtype=torch.bool)
        ok = [e for e in exe if bool(((tt.eq[e]) | ~kn).all()) and (sp or tt.pv[e] == 0)]
        for j in range(nt):
            tst[j, 2] = float(j in rev)
            if ok:
                vals = {int(tt.out[e, ne + j]) for e in ok}
                tst[j, 0] = min(1.0, (len(vals) - 1) / 3.0)
                tst[j, 1] = float(any(bool(tt.agree_d[e, ne + j]) for e in ok))
    else:
        for j in range(nt):
            tst[j, 2] = float(j in rev)
    ver = None if sf else st["verificador"]
    glob = (_oh(9, min(8, st["passo"])) + _oh(3, {None: 0, "separaveis": 1}.get(ver, 2)) + [len(exe) / 8.0, len(rev) / 6.0]
            + ([0.0] * 8 if sp else tt.props) + tt.lang)
    valid = torch.ones(N + nt, dtype=torch.bool)
    if exe:
        valid[exe] = False
    for j in rev:
        valid[N + j] = False
    return {"tok": tt.tok_sem if se else tt.tok, "pos": torch.arange(len(tt.pos)) if se else tt.pos,
            "sit": torch.zeros_like(tt.sit) if se else tt.sit, "lin": torch.tensor(lin, dtype=torch.float), "mlin": torch.tensor(mlin, dtype=torch.bool),
            "glob": torch.tensor(glob, dtype=torch.float), "cs": tt.cs if not se else torch.full_like(tt.cs, -1), "cv": tt.cv,
            "cne": tt.cne if not se else torch.zeros_like(tt.cne), "din": din, "tst": tst, "exe": torch.tensor(exe, dtype=torch.long),
            "valid": valid, "ne": ne, "nt": nt, "N": N}


# ------------------------------------------------------------------ rede
class Rede(nn.Module):
    def __init__(self, nvocab):
        super().__init__()
        self.emb = nn.Embedding(nvocab, D, padding_idx=0)
        self.pemb = nn.Embedding(160, D)
        self.sit = nn.Linear(F_SIT, D)
        self.lin = nn.Sequential(nn.Linear(F_LIN, D), nn.GELU(), nn.Linear(D, D))
        self.glob = nn.Sequential(nn.Linear(F_GLOB, D), nn.GELU(), nn.Linear(D, D))
        self.tipo = nn.Embedding(3, D)
        cam = nn.TransformerEncoderLayer(D, CABECAS, FF, dropout=0.0, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, CAMADAS, enable_nested_tensor=False)
        self.vemb = nn.Embedding(NV, D)
        self.nemb = nn.Embedding(3, D)
        self.din = nn.Sequential(nn.Linear(F_DIN, D), nn.GELU(), nn.Linear(D, D))
        self.att = nn.MultiheadAttention(D, CABECAS, batch_first=True)
        self.nada = nn.Parameter(torch.zeros(1, 1, D))
        self.sc_c = nn.Sequential(nn.Linear(3 * D, D), nn.GELU(), nn.Linear(D, 1))
        self.tst = nn.Sequential(nn.Linear(F_TST, D), nn.GELU(), nn.Linear(D, D))
        self.sc_t = nn.Sequential(nn.Linear(2 * D, D), nn.GELU(), nn.Linear(D, 1))

    def forward(self, b):
        B, L = b["tok"].shape
        R, N, NT = b["lin"].shape[1], b["cs"].shape[1], b["tst"].shape[1]
        xt = self.emb(b["tok"]) + self.pemb(torch.arange(L).clamp(max=159)).unsqueeze(0) + self.tipo.weight[0]
        xt = xt.scatter_add(1, b["pos"].unsqueeze(-1).expand(-1, -1, D), self.sit(b["sit"]) * b["msit"].unsqueeze(-1))
        xg = (self.glob(b["glob"]) + self.tipo.weight[1]).unsqueeze(1)
        xl = self.lin(b["lin"]) + self.tipo.weight[2]
        h = self.enc(torch.cat([xg, xt, xl], 1), src_key_padding_mask=torch.cat([torch.zeros(B, 1, dtype=torch.bool), ~b["mtok"], ~b["mlin"]], 1))
        g = h[:, 0]
        ht, hl = h[:, 1:1 + L], h[:, 1 + L:]
        hs = torch.gather(ht, 1, b["pos"].unsqueeze(-1).expand(-1, -1, D))  # B,S,D
        S = hs.shape[1]
        cs = b["cs"]
        cand = self.nemb(b["cne"].clamp(max=2)) + self.din(b["din"])
        for e in range(2):
            m = (cs[:, :, e] >= 0).unsqueeze(-1).float()
            idx = cs[:, :, e].clamp(min=0)
            cand = cand + m * (torch.gather(hs, 1, idx.unsqueeze(-1).expand(-1, -1, D)) + self.vemb(b["cv"][:, :, e]))
        # atenção sobre executados (+ token "nada")
        E_ = b["exe"].shape[1]
        if E_:
            ke = torch.gather(cand, 1, b["exe"].clamp(min=0).unsqueeze(-1).expand(-1, -1, D))
        else:
            ke = torch.zeros(B, 0, D)
        kv = torch.cat([self.nada.expand(B, -1, -1), ke], 1)
        kpm = torch.cat([torch.zeros(B, 1, dtype=torch.bool), b["exe"] < 0], 1)
        a, _ = self.att(cand, kv, kv, key_padding_mask=kpm)
        sc = self.sc_c(torch.cat([cand, a, g.unsqueeze(1).expand(-1, N, -1)], -1)).squeeze(-1)
        ht2 = torch.gather(hl, 1, b["tidx"].unsqueeze(-1).expand(-1, -1, D)) + self.tst(b["tst"])
        st = self.sc_t(torch.cat([ht2, g.unsqueeze(1).expand(-1, NT, -1)], -1)).squeeze(-1)
        logits = torch.cat([sc.masked_fill(~b["mcand"], -1e9), st.masked_fill(~b["mtest"], -1e9)], 1)
        return logits.masked_fill(~b["valid"], -1e9)


def lote(cods):
    B = len(cods)
    L = max(len(c["tok"]) for c in cods); S = max(len(c["pos"]) for c in cods); R = max(len(c["lin"]) for c in cods)
    N = max(max(1, c["N"]) for c in cods); NT = max(max(1, c["nt"]) for c in cods); E_ = max(len(c["exe"]) for c in cods)
    b = {"tok": torch.zeros(B, L, dtype=torch.long), "mtok": torch.zeros(B, L, dtype=torch.bool), "pos": torch.zeros(B, S, dtype=torch.long),
         "sit": torch.zeros(B, S, F_SIT), "msit": torch.zeros(B, S, dtype=torch.bool), "lin": torch.zeros(B, R, F_LIN),
         "mlin": torch.zeros(B, R, dtype=torch.bool), "glob": torch.stack([c["glob"] for c in cods]), "cs": torch.full((B, N, 2), -1, dtype=torch.long),
         "cv": torch.zeros(B, N, 2, dtype=torch.long), "cne": torch.zeros(B, N, dtype=torch.long), "din": torch.zeros(B, N, F_DIN),
         "mcand": torch.zeros(B, N, dtype=torch.bool), "tst": torch.zeros(B, NT, F_TST), "tidx": torch.zeros(B, NT, dtype=torch.long),
         "mtest": torch.zeros(B, NT, dtype=torch.bool), "exe": torch.full((B, E_), -1, dtype=torch.long), "valid": torch.zeros(B, N + NT, dtype=torch.bool)}
    for i, c in enumerate(cods):
        n = len(c["tok"]); b["tok"][i, :n] = c["tok"]; b["mtok"][i, :n] = True
        s = len(c["pos"]); b["pos"][i, :s] = c["pos"]; b["sit"][i, :s] = c["sit"]; b["msit"][i, :s] = True
        r = len(c["lin"]); b["lin"][i, :r] = c["lin"]; b["mlin"][i, :r] = c["mlin"]
        k = c["N"]
        b["cs"][i, :k] = c["cs"]; b["cv"][i, :k] = c["cv"]; b["cne"][i, :k] = c["cne"]; b["din"][i, :k] = c["din"]; b["mcand"][i, :k] = True
        t = c["nt"]; b["tst"][i, :t] = c["tst"]; b["tidx"][i, :t] = torch.arange(c["ne"], c["ne"] + t); b["mtest"][i, :t] = True
        e = len(c["exe"]); b["exe"][i, :e] = c["exe"]
        b["valid"][i, :k] = c["valid"][:k]; b["valid"][i, N:N + t] = c["valid"][k:k + t]
    return b, N


def _idx_lote(c, a, N):
    """índice da ação a (no espaço da tarefa: candidatos 0..N_c-1, testes N_c..) no espaço do lote (candidatos 0..N-1, testes N..)"""
    return a if a < c["N"] else N + (a - c["N"])


def perda_imitacao(rede, cods, positivos):
    b, N = lote(cods)
    lg = rede(b)
    loss = 0.0
    for i, (c, ps) in enumerate(zip(cods, positivos)):
        idx = torch.tensor([_idx_lote(c, a, N) for a in ps])
        loss = loss + torch.logsumexp(lg[i], 0) - torch.logsumexp(lg[i, idx], 0)
    return loss / len(cods)


def perda_preferencia(rede, cods, prefs):
    b, N = lote(cods)
    lg = rede(b)
    termos = []
    for i, (c, pr) in enumerate(zip(cods, prefs)):
        for (a1, r1) in pr:
            for (a2, r2) in pr:
                if r1 > r2:
                    termos.append(-F.logsigmoid(lg[i, _idx_lote(c, a1, N)] - lg[i, _idx_lote(c, a2, N)]))
    if not termos:
        return lg.sum() * 0.0
    return torch.stack(termos).mean()


# ------------------------------------------------------------------ política
class Politica:
    def __init__(self, rede, vocab, variante, estatica=False):
        self.rede, self.vocab, self.variante, self.estatica = rede, vocab, variante, estatica
        self.rede.eval()
        self._tt, self._ordem = {}, {}

    def _tarefa(self, mu):
        k = mu.t["id"]
        if k not in self._tt:
            if len(self._tt) > 64:
                self._tt.clear(); self._ordem.clear()
            self._tt[k] = TarefaT(compacto(mu), self.vocab)
        return self._tt[k]

    def escores(self, mu, est):
        tt = self._tarefa(mu)
        c = codificar(tt, estado_compacto(mu, est), self.variante)
        with torch.no_grad():
            b, N = lote([c])
            lg = self.rede(b)[0]
        return torch.cat([lg[:tt.N], lg[N:N + tt.nt]])

    def __call__(self, mu, est):
        tt = self._tarefa(mu)
        if self.estatica:
            k = mu.t["id"]
            if k not in self._ordem:
                e0 = E.estado_inicial(mu)
                self._ordem[k] = torch.argsort(self.escores(mu, e0), descending=True).tolist()
            validas = {E.acao_para_indice(mu, a) for a in E.acoes_validas(mu, est)}
            for a in self._ordem[k]:
                if a in validas:
                    return E.indice_para_acao(mu, a)
        s = self.escores(mu, est)
        validas = [E.acao_para_indice(mu, a) for a in E.acoes_validas(mu, est)]
        return E.indice_para_acao(mu, max(validas, key=lambda a: float(s[a])))


# ------------------------------------------------------------------ treino
def _rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def vocabulario(compactos):
    vs = set()
    for c in compactos:
        vs.update(c["tokens"])
    vs = ["<pad>", "<desc>", "<sitio>"] + sorted(vs - {"<pad>", "<desc>", "<sitio>"})
    return {w: i for i, w in enumerate(vs)}


def top1_positivo(rede, tts, estados, variante):
    rede.eval()
    ok = 0
    with torch.no_grad():
        for i in range(0, len(estados), 64):
            bl = estados[i:i + 64]
            cods = [codificar(tts[s["t"]], s, variante) for s in bl]
            b, N = lote(cods)
            lg = rede(b)
            for k, (c, s) in enumerate(zip(cods, bl)):
                a = int(lg[k].argmax())
                a = a if a < N else c["N"] + (a - N)
                ok += a in s["positivos"]
    rede.train()
    return ok / max(1, len(estados))


def treinar(compactos, estados, comp_val, est_val, saida, semente, variante, perda="imitacao", passos=6000, lote_n=32, lr=1e-3,
            avaliar_cada=500, limite_s=40 * 60, limite_rss=2048, log=print, extra_info=None):
    random.seed(semente); torch.manual_seed(semente)
    enc_var = "completo" if variante in ("completo", "pref") else variante
    vocab = vocabulario(compactos)
    tts = {c["id"]: TarefaT(c, vocab) for c in compactos}
    ttv = {c["id"]: TarefaT(c, vocab) for c in comp_val}
    rede = Rede(len(vocab))
    opt = torch.optim.AdamW(rede.parameters(), lr=lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda p: min(1.0, (p + 1) / 200) * 0.5 * (1 + math.cos(math.pi * min(1.0, p / passos))))
    usaveis = [s for s in estados if (s["positivos"] if perda == "imitacao" else len({r for _, r in s["pref"]}) > 1)]
    t0 = time.time()
    melhor, hist, abortado = -1.0, [], None
    os.makedirs(saida, exist_ok=True)
    r = random.Random(semente)
    p, perdas = 0, []
    while p < passos and not abortado:
        r.shuffle(usaveis)
        for i in range(0, len(usaveis) - lote_n + 1, lote_n):
            bl = usaveis[i:i + lote_n]
            cods = [codificar(tts[s["t"]], s, enc_var) for s in bl]
            if perda == "imitacao":
                loss = perda_imitacao(rede, cods, [s["positivos"] for s in bl])
            else:
                loss = perda_preferencia(rede, cods, [s["pref"] for s in bl])
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); sched.step()
            perdas.append(loss.item()); p += 1
            if p % avaliar_cada == 0 or p == passos:
                v = top1_positivo(rede, ttv, est_val, enc_var)
                reg = {"passo": p, "perda_treino": round(sum(perdas[-avaliar_cada:]) / len(perdas[-avaliar_cada:]), 4), "top1_positivo_validacao": round(v, 4),
                       "segundos": round(time.time() - t0, 1), "rss_mb": _rss()}
                hist.append(reg); log(json.dumps(reg), flush=True) if log is print else log(json.dumps(reg))
                if v > melhor:
                    melhor = v
                    torch.save({"estado": rede.state_dict(), "vocab": vocab, "variante": variante, "enc": enc_var, "passo": p}, os.path.join(saida, "politica.pt"))
            if time.time() - t0 > limite_s:
                abortado = "tempo"
            elif _rss() > limite_rss:
                abortado = "rss"
            if abortado or p >= passos:
                break
    info = {"versao": VERSAO, "variante": variante, "perda": perda, "semente": semente, "passos": p, "melhor_top1_validacao": melhor, "historico": hist,
            "segundos": round(time.time() - t0, 1), "rss_mb": _rss(), "abortado": abortado, "vocab": len(vocab), "estados_usados": len(usaveis),
            "sha256_politica": hashlib.sha256(open(os.path.join(saida, "politica.pt"), "rb").read()).hexdigest()}
    info.update(extra_info or {})
    json.dump(info, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    log(json.dumps({k: v for k, v in info.items() if k != "historico"}))
    return info


def carregar(cam, estatica=False):
    d = torch.load(os.path.join(cam, "politica.pt"), weights_only=False)
    rede = Rede(len(d["vocab"]))
    rede.load_state_dict(d["estado"]); rede.eval()
    return Politica(rede, d["vocab"], d["enc"], estatica=estatica)

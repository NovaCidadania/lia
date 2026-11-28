"""E2: calibração e abstenção do localizador. CALIBRAR NÃO É APRENDER A PROGRAMAR: aqui só se mede e se usa a confiança do modelo para
decidir quando NÃO responder. O que o modelo acerta (a capacidade) é fixado pelos pesos; este módulo não os altera.
Protocolo: temperatura/limiar/combinador são ajustados SÓ na partição 'cal' (famílias novas); o relatório vem da partição 'cego' (famílias novas
e distintas), sem nenhuma decisão tomada olhando para ela. Decisões comparadas (K = 5 candidatas):
  topo1        : propõe a candidata de maior pontuação; só a confiança decide aceitar.
  topo1+vis    : aceita se a confiança passa E a suíte visível passa (regra do runtime = o único que conclui).
  laco+vis     : a primeira das K melhores que passa a suíte visível; confiança = a dela.
Um acerto é 'testes ocultos aprovados' (não 'a troca exata'): uma troca equivalente que resolve conta como acerto."""
import math, random

import torch

from . import repair_avaliacao as RA, repair_dados as RD, repair_modelo as M, repair_treino as T

K = 5
DECISOES = ("topo1", "topo1+vis", "laco+vis")


@torch.no_grad()
def logits_exemplo(modelo, ex):
    """logits sobre [nulo?] + candidatas (nulo na posição 0 se o modelo tem a classe 'não sei'); None se não cabe no contexto"""
    c = M.codificar(ex["pedido"], ex["codigo"], ex["candidatos"], modelo.config["contexto"], getattr(modelo, "bpe", None))
    if c is None:
        return None
    ids, lens, pos, toks, mask, _ = T.lote([(c, 0)], modelo.config.get("pad", M.PAD))
    modelo.eval()
    return modelo(ids, lens, pos, toks, mask)[0].tolist()


def coletar(modelo, exemplos, log=print):
    """por exemplo: logits, ordem das candidatas e o julgamento (visível/oculto) das K melhores. Pesado: roda as suítes sintéticas."""
    nulo = bool(modelo is not None and modelo.config.get("nulo"))
    out = []
    for n, e in enumerate(exemplos):
        esp = RA._saidas(e["correto"], e, e["visivel"] + e["oculto"])
        if modelo is None:                                     # B0: ordem de fonte, sem confiança
            lg, ordem = None, RA.ordem_fonte(e)
        else:
            lg = logits_exemplo(modelo, e)
            if lg is None:
                out.append(None); continue
            sc = lg[1:] if nulo else lg
            ordem = sorted(range(len(sc)), key=lambda i: -sc[i])
        jul = [RA.julgar(e, i, esp) for i in ordem[:K]]
        out.append({"id": e["id"], "familia": e["familia"], "oos": bool(e.get("fora_do_escopo")), "alvo": e["alvo"], "n_cands": len(e["candidatos"]),
                    "logits": lg, "nulo": nulo, "ordem": ordem[:K], "vis": [j["visivel_ok"] for j in jul], "ocu": [j["oculto_ok"] for j in jul]})
        if (n + 1) % 200 == 0:
            log("  coletado %d/%d" % (n + 1, len(exemplos)))
    return out


def _probs(r, T):
    t = torch.tensor(r["logits"]) / T
    return torch.softmax(t, 0)


def escolha(r, decisao):
    """índice na lista de K melhores (0..K-1) da candidata proposta, ou None se o sistema não tem o que propor (abstém sem precisar de limiar)"""
    if r is None or not r["ordem"]:
        return None
    if decisao == "topo1":
        return 0
    for j, v in enumerate(r["vis"]):
        if v:
            return j if decisao == "laco+vis" else (0 if j == 0 else None)
    return None


def caracteristicas(r, j, T):
    """features da candidata j-ésima: log p, margem, entropia, log nº candidatas, p_nulo (0 se o modelo não tem classe nula)"""
    p = _probs(r, T); off = 1 if r["nulo"] else 0
    pc = float(p[off + r["ordem"][j]]); srt = sorted(p[off:].tolist(), reverse=True)
    marg = srt[0] - (srt[1] if len(srt) > 1 else 0.0)
    ent = -float((p * (p + 1e-12).log()).sum())
    return [math.log(pc + 1e-9), marg, ent, math.log(r["n_cands"]), float(p[0]) if r["nulo"] else 0.0, pc]


def ajustar_temperatura(rs):
    """T que minimiza a NLL do alvo EXATO nos exemplos DENTRO do escopo da partição de calibração (padrão: temperature scaling)"""
    dentro = [r for r in rs if r and not r["oos"] and r["alvo"] >= 0]
    def nll(T):
        s = 0.0
        for r in dentro:
            p = _probs(r, T); off = 1 if r["nulo"] else 0
            s -= math.log(float(p[off + r["alvo"]]) + 1e-9)
        return s / max(1, len(dentro))
    grade = [0.5 + 0.25 * i for i in range(0, 60)]
    return min(grade, key=nll), {"nll_T1": round(nll(1.0), 4), "nll_T": round(min(nll(t) for t in grade), 4), "n": len(dentro)}


def pares(rs, decisao, T, pontuador):
    """lista (score, acerto, oos, familia, idx) das candidatas propostas; o score vem de `pontuador(r, j, T)`"""
    out = []
    for i, r in enumerate(rs):
        j = escolha(r, decisao)
        if j is None:
            continue
        out.append((pontuador(r, j, T), bool(r["ocu"][j]), r["oos"], r["familia"], i))
    return out


PONTUADORES = {"p": lambda r, j, T: caracteristicas(r, j, T)[5], "margem": lambda r, j, T: caracteristicas(r, j, T)[1],
               "neg_entropia": lambda r, j, T: -caracteristicas(r, j, T)[2], "1-p_nulo": lambda r, j, T: 1.0 - caracteristicas(r, j, T)[4]}


def wilson_inf(k, n, z=1.96):
    if n == 0:
        return 0.0
    p = k / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def curva(ps, n_total):
    """risco-cobertura: aceita do mais confiante ao menos confiante. -> lista de (limiar, cobertura, precisão, erros, aceitas)"""
    ps = sorted(ps, key=lambda x: -x[0]); out = []; ok = 0
    for k, p in enumerate(ps, 1):
        ok += p[1]
        if k == len(ps) or ps[k][0] != p[0]:
            out.append((p[0], k / n_total, ok / k, k - ok, k))
    return out


def aurc(ps, n_total):
    """área sob o risco(cobertura) com cobertura em relação a TODAS as tarefas (quem não tem proposta conta como não coberto). Menor = melhor."""
    c = curva(ps, n_total)
    if not c:
        return 1.0
    area, ant = 0.0, 0.0
    for _, cov, prec, _, _ in c:
        area += (1 - prec) * (cov - ant); ant = cov
    return area / max(ant, 1e-9)


def escolher_limiar(ps, n_total, minimo=20, alvo=0.95):
    """MENOR limiar (maior cobertura) cuja precisão na CALIBRAÇÃO é ≥ alvo com limite inferior de Wilson (95 %) e ≥ `minimo` aceitas;
    se nenhum existe, devolve None (o sistema se abstém sempre — não se força o resultado)."""
    achou = None
    for lim, cov, prec, err, k in curva(ps, n_total):
        if k >= minimo and wilson_inf(k - err, k) >= alvo:
            achou = (lim, cov, prec, err, k)
    return achou


def resumo(ps, n_total, lim):
    """métricas a um limiar: cobertura, precisão das aceitas, taxa de erro, erros em fora-do-escopo e por família"""
    ac = [p for p in ps if lim is not None and p[0] >= lim]
    k, ok = len(ac), sum(p[1] for p in ac)
    fam = {}
    for p in ps:
        f = fam.setdefault(p[3], {"n": 0, "aceitas": 0, "acertos": 0}); f["n"] += 1
        if lim is not None and p[0] >= lim:
            f["aceitas"] += 1; f["acertos"] += p[1]
    return {"aceitas": k, "cobertura": round(k / n_total, 4), "precisao": round(ok / k, 4) if k else None, "erros_aceitos": k - ok,
            "taxa_erro_entre_aceitas": round((k - ok) / k, 4) if k else None, "resolvidas": ok, "resolvidas_pct_de_todas": round(100.0 * ok / n_total, 2),
            "aceitas_fora_do_escopo": sum(p[2] for p in ac), "precisao_lim_inf_wilson": round(wilson_inf(ok, k), 4) if k else None}


def ece(ps, bins=10):
    """erro de calibração esperado do score (como probabilidade) contra acerto; bins de massa igual"""
    ps = sorted(ps, key=lambda x: x[0]); n = len(ps)
    if not n:
        return None
    tot = 0.0
    for b in range(bins):
        sl = ps[b * n // bins:(b + 1) * n // bins]
        if sl:
            tot += len(sl) / n * abs(sum(x[0] for x in sl) / len(sl) - sum(x[1] for x in sl) / len(sl))
    return round(tot, 4)


def brier(ps):
    return round(sum((p[0] - p[1]) ** 2 for p in ps) / len(ps), 4) if ps else None


def logistica(X, y, l2=1e-2):
    """regressão logística (LBFGS) com features padronizadas; devolve (média, desvio, pesos, viés)"""
    X = torch.tensor(X, dtype=torch.float32); y = torch.tensor(y, dtype=torch.float32)
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Z = (X - mu) / sd
    w = torch.zeros(Z.shape[1], requires_grad=True); b = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([w, b], max_iter=200)
    def f():
        opt.zero_grad()
        l = torch.nn.functional.binary_cross_entropy_with_logits(Z @ w + b, y) + l2 * (w * w).sum()
        l.backward(); return l
    opt.step(f)
    return mu, sd, w.detach(), b.detach()


def pontuador_logistico(modelo_lr):
    mu, sd, w, b = modelo_lr
    def f(r, j, T):
        x = (torch.tensor(caracteristicas(r, j, T)[:5], dtype=torch.float32) - mu) / sd
        return float(torch.sigmoid(x @ w + b))
    return f


def ajustar_logistico(rs_cal, decisao, T):
    """ajusta na CALIBRAÇÃO: P(acerto oculto | features da candidata proposta)"""
    X, y = [], []
    for r in rs_cal:
        j = escolha(r, decisao)
        if j is not None:
            X.append(caracteristicas(r, j, T)[:5]); y.append(float(r["ocu"][j]))
    return logistica(X, y) if len(set(y)) == 2 else None


def bootstrap_familias(por_familia, lim, n=1000, semente=11):
    """IC 95 % (percentis) da precisão aceita e da cobertura reamostrando FAMÍLIAS com reposição (a família é a unidade de generalização).
    por_familia: {familia: (aceitas, acertos_aceitos, total)}"""
    r = random.Random(semente); fams = list(por_familia); prec, cov = [], []
    for _ in range(n):
        am = [por_familia[r.choice(fams)] for _ in fams]
        a = sum(x[0] for x in am); k = sum(x[1] for x in am); t = sum(x[2] for x in am)
        if a:
            prec.append(k / a)
        cov.append(a / t)
    prec.sort(); cov.sort()
    q = lambda v, f: round(v[min(len(v) - 1, int(f * len(v)))], 4) if v else None  # noqa: E731
    return {"precisao_ic95": [q(prec, 0.025), q(prec, 0.975)], "cobertura_ic95": [q(cov, 0.025), q(cov, 0.975)]}


def _pares_logistico_lofo(rs, decisao, T):
    """pontuação logística da calibração por leave-one-family-out (sem ver a própria família): AURC honesta para ESCOLHER o pontuador"""
    fams = sorted({r["familia"] for r in rs if r}); out = []
    for f in fams:
        mlr = ajustar_logistico([r for r in rs if r and r["familia"] != f], decisao, T)
        if mlr is None:
            continue
        sub = [r for r in rs if r and r["familia"] == f]
        out += pares(sub, decisao, T, pontuador_logistico(mlr))
    return out


def analisar(rs_cal, rs_cego, log=print, alvo=0.95):
    """tudo que se ajusta (T, combinador, pontuador, decisão, limiar) usa SÓ rs_cal; rs_cego só é medido."""
    n_cal, n_cego = len(rs_cal), len(rs_cego)
    rc, rg = [r for r in rs_cal if r], [r for r in rs_cego if r]
    sem_modelo = not rc or rc[0]["logits"] is None
    rel = {"n_cal": n_cal, "n_cego": n_cego, "nao_cabem_cal": n_cal - len(rc), "nao_cabem_cego": n_cego - len(rg)}
    if sem_modelo:   # B0: sem confiança; só a regra do runtime (suíte visível) decide
        rel["decisoes"] = {d: {"sem_abstencao_cego": resumo(pares(rg, d, 1.0, lambda *_: 1.0), n_cego, 0.0),
                               "sem_abstencao_cal": resumo(pares(rc, d, 1.0, lambda *_: 1.0), n_cal, 0.0)} for d in DECISOES}
        return rel
    T, info_T = ajustar_temperatura(rc)
    rel["temperatura"] = {"T": T, **info_T}
    nulo = rc[0]["nulo"]
    rel["decisoes"] = {}
    for d in DECISOES:
        cand = {"p(T=1)": lambda r, j, _T: caracteristicas(r, j, 1.0)[5], "p(T)": PONTUADORES["p"], "margem(T)": PONTUADORES["margem"],
                "neg_entropia(T)": PONTUADORES["neg_entropia"]}
        if nulo:
            cand["1-p_nulo(T)"] = PONTUADORES["1-p_nulo"]
        ps_cal = {k: pares(rc, d, T, f) for k, f in cand.items()}
        ps_cal["logistico"] = _pares_logistico_lofo(rc, d, T)
        mlr = ajustar_logistico(rc, d, T)
        if mlr is not None:
            cand["logistico"] = pontuador_logistico(mlr)
        else:
            ps_cal.pop("logistico")
        aurcs_cal = {k: round(aurc(v, n_cal), 4) for k, v in ps_cal.items()}
        escolhido = min(aurcs_cal, key=aurcs_cal.get)
        # o limiar do logístico é escolhido nas pontuações LOFO (honestas), as mesmas que escolheram o pontuador
        lim = escolher_limiar(ps_cal[escolhido], n_cal, alvo=alvo)
        ps_g = {k: pares(rg, d, T, f) for k, f in cand.items()}
        pg = ps_g[escolhido]
        dentro = [p for p in pg if not p[2]]; n_dentro = sum(1 for r in rg if not r["oos"]) + (n_cego - len(rg))
        fam = {}
        for p in pg:
            f = fam.setdefault(p[3], [0, 0, 0]); f[0] += (lim is not None and p[0] >= lim[0]); f[1] += (lim is not None and p[0] >= lim[0] and p[1])
        tot_f = {}
        for r in rg:
            tot_f[r["familia"]] = tot_f.get(r["familia"], 0) + 1
        por_fam = {k: (fam.get(k, [0, 0])[0], fam.get(k, [0, 0])[1], tot_f[k]) for k in tot_f}
        prob_like = [k for k in ps_g if k.startswith("p(") or k == "logistico"]
        rel["decisoes"][d] = {
            "aurc_cal": aurcs_cal, "aurc_cego_descritivo": {k: round(aurc(v, n_cego), 4) for k, v in ps_g.items()},
            "pontuador_escolhido_na_cal": escolhido,
            "limiar_cal": None if lim is None else {"limiar": lim[0], "cobertura_cal": round(lim[1], 4), "precisao_cal": round(lim[2], 4), "aceitas_cal": lim[4]},
            "sem_abstencao_cal": resumo(ps_cal[escolhido], n_cal, -1e9), "sem_abstencao_cego": resumo(pg, n_cego, -1e9),
            "cego_no_limiar": resumo(pg, n_cego, None if lim is None else lim[0]),
            "cego_no_limiar_so_dentro_do_escopo": resumo(dentro, n_dentro, None if lim is None else lim[0]),
            "cego_fora_do_escopo": {"n": sum(r["oos"] for r in rg), "aceitas_no_limiar": sum(1 for p in pg if p[2] and lim is not None and p[0] >= lim[0]),
                                    "aceitas_sem_abstencao": sum(1 for p in pg if p[2])},
            "bootstrap_familias_cego": bootstrap_familias(por_fam, lim) if lim else None,
            "por_familia_cego": {k: {"n": v[2], "aceitas": v[0], "acertos_aceitos": v[1], "precisao": round(v[1] / v[0], 3) if v[0] else None,
                                     "cobertura": round(v[0] / v[2], 3)} for k, v in sorted(por_fam.items())},
            "calibracao": {k: {"ece_cal": ece(pares(rc, d, T, cand[k])), "ece_cego": ece(ps_g[k]), "brier_cal": brier(pares(rc, d, T, cand[k])),
                               "brier_cego": brier(ps_g[k])} for k in prob_like},
            "curva_cego": [(round(a, 4), round(b, 4), round(c, 4), e, k) for a, b, c, e, k in curva(pg, n_cego)][::max(1, len(pg) // 60)],
        }
        x = rel["decisoes"][d]
        log("  %-10s pont=%s lim=%s | cego: cob=%.3f prec=%s err=%d resolv=%.1f%% | sem abst: prec=%s" % (
            d, escolhido, x["limiar_cal"], x["cego_no_limiar"]["cobertura"], x["cego_no_limiar"]["precisao"], x["cego_no_limiar"]["erros_aceitos"],
            x["cego_no_limiar"]["resolvidas_pct_de_todas"], x["sem_abstencao_cego"]["precisao"]))
    # política: a decisão com maior cobertura NA CALIBRAÇÃO respeitando a meta; empate/nenhuma → menor AURC na calibração
    ok = {d: v["limiar_cal"]["cobertura_cal"] for d, v in rel["decisoes"].items() if v["limiar_cal"]}
    rel["politica_escolhida_na_cal"] = max(ok, key=ok.get) if ok else min(rel["decisoes"], key=lambda d: min(rel["decisoes"][d]["aurc_cal"].values()))
    return rel

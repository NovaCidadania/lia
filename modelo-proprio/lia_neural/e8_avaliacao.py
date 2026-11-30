"""E8: métricas contrafactuais, diferenças pareadas e o PORTÃO pré-registrado (docs/avaliacao/E8.md §6).

PORTÃO NO DEV, por semente k ∈ {1, 2} (qualquer falha → teste fechado, sem treino longo):
  1. usa_pedido(Ck) ≥ 0,60 e IC 95 % (bootstrap de pares) com limite inferior > 0,5;
  2. usa_pedido(Ck) − usa_pedido(Rk) com IC 95 % pareado acima de 0;
  3. resolvidas Ck − freq_sk e Ck − fonte com IC 95 % por família acima de 0; e usa_pedido(Ck) − usa_pedido(Kk) com IC pareado acima de 0;
  4. patches inválidos Ck ≤ freq_sk e falsos "concluído" Ck ≤ freq_sk."""
import json, os, random

from . import e6_avaliacao as X6

VERSAO = "lia-e8-avaliacao/1"
PORTAO = {"usa_pedido_min": 0.60, "ic_inferior_acima_de": 0.5}


def postos_da_ordem(ordem, cand_ids):
    """posto (1 = primeiro) de cada candidato enumerado; candidato fora da ordem (ex.: intenção inválida → ordem vazia) fica depois de todos"""
    p = {c: i + 1 for i, c in enumerate(ordem)}
    return {c: p.get(c, len(cand_ids) + 1) for c in cand_ids}


def _pares(ts):
    d = {}
    for t in ts:
        if t.get("contrafactual") == "mesmo_codigo":
            d.setdefault(t["par"], []).append(t)
    return [sorted(v, key=lambda t: t["id"]) for v in d.values() if len(v) == 2]


def _cmp(p_own, p_other):
    return 1.0 if p_own < p_other else 0.5 if p_own == p_other else 0.0


def por_par(postos, ts):
    """[(família, [v_a, v_b])]: v = 1 se o conserto do próprio pedido fica mais bem colocado sob o próprio pedido do que sob o do par"""
    out = []
    for a, b in _pares(ts):
        pa, pb = postos[a["id"]], postos[b["id"]]
        out.append((a["familia"], [_cmp(pa[a["correto"]], pb[a["correto"]]), _cmp(pb[b["correto"]], pa[b["correto"]])]))
    return out


def _media(vs):
    return sum(sum(v) for v in vs) / max(1, sum(len(v) for v in vs))


def _ic(stat, unidades, n_boot=4000, semente=0):
    r = random.Random(semente)
    bs = sorted(stat([r.choice(unidades) for _ in unidades]) for _ in range(n_boot))
    return [round(bs[int(0.025 * n_boot)], 4), round(bs[int(0.975 * n_boot) - 1], 4)]


def usa_pedido(postos, ts, n_boot=4000):
    pp = por_par(postos, ts)
    vs = [v for _, v in pp]
    fam = {}
    for f, v in pp:
        fam.setdefault(f, []).append(v)
    return {"usa_pedido": round(_media(vs), 4), "ic95_pares": _ic(_media, vs, n_boot) if vs else None,
            "ic95_familias": _ic(lambda fs: _media([v for f in fs for v in f]), list(fam.values()), n_boot) if fam else None,
            "pares": len(vs), "familias": len(fam)}


def diferenca_usa_pedido(postos_x, postos_y, ts, n_boot=4000):
    """usa_pedido(x) − usa_pedido(y) nos mesmos pares, IC por bootstrap de pares"""
    px, py = por_par(postos_x, ts), por_par(postos_y, ts)
    d = [(sum(a[1]) - sum(b[1])) / 2 for a, b in zip(px, py)]
    m = lambda v: sum(v) / max(1, len(v))  # noqa: E731
    return {"diferenca": round(m(d), 4), "ic95": _ic(m, d, n_boot) if d else None, "pares": len(d)}


def acerto_pareado(postos, ts):
    """sob cada pedido, o conserto certo fica acima do conserto do outro pedido"""
    v = []
    for a, b in _pares(ts):
        pa, pb = postos[a["id"]], postos[b["id"]]
        v += [_cmp(pa[a["correto"]], pa[b["correto"]]), _cmp(pb[b["correto"]], pb[a["correto"]])]
    return round(sum(v) / max(1, len(v)), 4)


def ranking(postos, ts):
    ps = sorted(postos[t["id"]][t["correto"]] for t in ts)
    return {"mrr": round(sum(1 / p for p in ps) / max(1, len(ps)), 4), "posto_mediano": ps[len(ps) // 2] if ps else None,
            "top1": round(sum(p == 1 for p in ps) / max(1, len(ps)), 4), "top5": round(sum(p <= 5 for p in ps) / max(1, len(ps)), 4)}


def mesmo_pedido(postos, ts):
    v = [postos[t["id"]][t["correto"]] for t in ts if t.get("contrafactual") == "mesmo_pedido"]
    return {"n": len(v), "top1": round(sum(p == 1 for p in v) / max(1, len(v)), 4), "top5": round(sum(p <= 5 for p in v) / max(1, len(v)), 4)}


def por_grupo(postos, ts, rs, chave):
    out = {}
    res = {r["id"]: r for r in rs} if rs else {}
    for t in ts:
        g = out.setdefault(t[chave], {"n": 0, "top1": 0, "resolvidas": 0})
        g["n"] += 1; g["top1"] += postos[t["id"]][t["correto"]] == 1; g["resolvidas"] += bool(res.get(t["id"], {}).get("resolvido"))
    return out


def criterios(S, D, k):
    """critérios 1–4 da semente k sobre os sistemas S (nome -> resumo) e as comparações pareadas D"""
    c, f = "C%d" % k, "freq_s%d" % k
    u = S[c]["usa_pedido"]
    return {"1_usa_pedido": u["usa_pedido"] >= PORTAO["usa_pedido_min"] and u["ic95_pares"][0] > PORTAO["ic_inferior_acima_de"],
            "2_acima_de_R": D["%s_menos_R%d_usa_pedido" % (c, k)]["ic95"][0] > 0,
            "3_nao_e_atalho": D["%s_menos_%s_resolvidas" % (c, f)]["ic95_pp"][0] > 0 and D["%s_menos_fonte_resolvidas" % c]["ic95_pp"][0] > 0
            and D["%s_menos_K%d_usa_pedido" % (c, k)]["ic95"][0] > 0,
            "4_invalidos_e_falsos": S[c]["runtime"]["patches_invalidos_pct"] <= S[f]["runtime"]["patches_invalidos_pct"]
            and S[c]["runtime"]["falsos_concluido"] <= S[f]["runtime"]["falsos_concluido"]}


def portao(dev_dir, sementes=(1, 2)):
    """aplica a regra pré-registrada ao resultado do `e8_cli dev` -> (detalhe, passa)"""
    rel = json.load(open(os.path.join(dev_dir, "dev.json")))
    out = {}
    for k in sementes:
        crit = criterios(rel["sistemas"], rel["comparacoes"], k)
        out["semente_%d" % k] = {"criterios": crit, "passa": all(crit.values())}
    return out, all(v["passa"] for v in out.values())


def comparacoes(s, ts, k):
    """diferenças pareadas da semente k sobre os resultados completos s (nome -> saída do avaliador) nas tarefas ts"""
    D, c = {}, "C%d" % k
    for y in ("R%d" % k, "K%d" % k, "freq_s%d" % k, "fonte", "aleatorio"):
        D["%s_menos_%s_usa_pedido" % (c, y)] = diferenca_usa_pedido(s[c]["postos"], s[y]["postos"], ts)
    for y in ("freq_s%d" % k, "fonte", "K%d" % k, "R%d" % k, "aleatorio"):
        D["%s_menos_%s_resolvidas" % (c, y)] = diferenca_resolvidas(s[c]["resultados"], s[y]["resultados"])
    D["D%d_menos_freq_s%d_resolvidas" % (k, k)] = diferenca_resolvidas(s["D%d" % k]["resultados"], s["freq_s%d" % k]["resultados"])
    D["Coraculo%d_menos_%s_usa_pedido" % (k, c)] = diferenca_usa_pedido(s["Coraculo%d" % k]["postos"], s[c]["postos"], ts)
    return D


def diferenca_resolvidas(rs_x, rs_y):
    return X6.bootstrap_familias(rs_x, rs_y)

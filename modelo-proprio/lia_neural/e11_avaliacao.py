"""E11a: métricas do verificador e PORTÃO A pré-registrado (docs/avaliacao/E11.md §6–§7)."""
import random

from . import e4_avaliacao as A4

VERSAO = "lia-e11-avaliacao/1"
PROPOSITORES = ("ouro", "busca", "exaustivo")
LIM_FALSO_ACEITE = 0.01
LIM_ACEITE_INDETERMINADO = 0.02
LIM_P95_SEGUNDOS = 30.0
LIM_TIMEOUTS = 0.01


def _pct(a, b):
    return round(100.0 * a / max(1, b), 2)


def unidades(rs):
    return [dict(u, familia=r["familia"], nivel=r["nivel"], tipo=r["tipo"], classes=r["classes_defeito"]) for r in rs for u in r["unidades"]]


def resumo_verificador(rs, nm):
    us = unidades(rs)
    n = len(us)
    cnt = lambda d, ok: sum(u[nm] == d and u["ok"] == ok for u in us)  # noqa: E731
    out = {"unidades": n, "aceita_ok": cnt("aceita", True), "falso_aceite": cnt("aceita", False), "falso_rejeite": cnt("rejeita", True),
           "rejeita_errado": cnt("rejeita", False), "abstem_ok": cnt("abstem", True), "abstem_errado": cnt("abstem", False)}
    out["falso_aceite_pct"] = _pct(out["falso_aceite"], n)
    out["falso_rejeite_pct"] = _pct(out["falso_rejeite"], n)
    out["abstencao_pct"] = _pct(out["abstem_ok"] + out["abstem_errado"], n)
    ind = [u for u in us if u["indeterminado"]]
    out["indeterminadas"] = len(ind)
    out["aceite_indeterminado_pct"] = _pct(sum(u[nm] == "aceita" for u in ind), len(ind))
    out["falso_aceite_ic_wilson95"] = A4._wilson(out["falso_aceite"], n)
    pipes = {}
    for pr in PROPOSITORES:
        ds = [r["pipelines"][nm][pr] for r in rs]
        pipes[pr] = {"verificada_ok": sum(d["decisao"] == "verificada" and d["ok"] for d in ds),
                     "falsos_concluidos": sum(d["decisao"] == "verificada" and not d["ok"] for d in ds),
                     "so_visiveis": sum(d["decisao"] == "so_visiveis" for d in ds), "abstem": sum(d["decisao"] == "abstem" for d in ds), "n": len(ds)}
        pipes[pr]["verificada_ok_pct"] = _pct(pipes[pr]["verificada_ok"], len(ds))
    out["pipelines"] = pipes
    por = {}
    for chave in ("nivel", "tipo"):
        por[chave] = {}
        for val in sorted({u[chave] for u in us}):
            g = [u for u in us if u[chave] == val]
            gr = [r for r in rs if r[chave] == val]
            por[chave][val] = {"unidades": len(g), "falso_aceite": sum(u[nm] == "aceita" and not u["ok"] for u in g),
                               "aceita_ok": sum(u[nm] == "aceita" and u["ok"] for u in g), "tarefas": len(gr),
                               "ouro_verificada_ok_pct": _pct(sum(r["pipelines"][nm]["ouro"]["decisao"] == "verificada" and r["pipelines"][nm]["ouro"]["ok"]
                                                                  for r in gr), len(gr))}
    por["classe_defeito"] = {}
    for cl in ("cmp", "arit", "minmax", "const"):
        gr = [r for r in rs if cl in r["classes_defeito"]]
        por["classe_defeito"][cl] = {"tarefas": len(gr), "ouro_verificada_ok_pct": _pct(sum(r["pipelines"][nm]["ouro"]["decisao"] == "verificada"
                                                                                           and r["pipelines"][nm]["ouro"]["ok"] for r in gr), len(gr))}
    fams = sorted({r["familia"] for r in rs})
    por["familias_com_ouro_verificado_pct"] = _pct(sum(any(r["pipelines"][nm]["ouro"]["decisao"] == "verificada" and r["pipelines"][nm]["ouro"]["ok"]
                                                           for r in rs if r["familia"] == f) for f in fams), len(fams))
    out["por"] = por
    return out


def dif_familias(pares, n=4000, semente=0):
    """pares: [(familia, x, y)] -> diferença x − y (pp sobre o total de itens) com IC 95 % reamostrando FAMÍLIAS"""
    fam = {}
    for f, x, y in pares:
        fam.setdefault(f, []).append((int(x), int(y)))
    ks = sorted(fam)
    r = random.Random(semente)
    tot = lambda sel: (sum(x - y for k in sel for x, y in fam[k]), sum(len(fam[k]) for k in sel))  # noqa: E731
    d, m = tot(ks)
    ds = sorted((lambda s: s[0] / max(1, s[1]))(tot([r.choice(ks) for _ in ks])) for _ in range(n))
    return {"diferenca_pp": round(100 * d / max(1, m), 2), "ic95_pp": [round(100 * ds[int(0.025 * n)], 2), round(100 * ds[int(0.975 * n) - 1], 2)],
            "x_soma": sum(x for k in ks for x, _ in fam[k]), "y_soma": sum(y for k in ks for _, y in fam[k]), "familias": len(ks), "n": m}


def comparacoes(rs):
    us = unidades(rs)
    D = {}
    for nm in ("V1", "V2", "V3"):
        D["falso_aceite_V0_menos_%s" % nm] = dif_familias([(u["familia"], u["V0"] == "aceita" and not u["ok"], u[nm] == "aceita" and not u["ok"]) for u in us])
        D["ouro_verificada_ok_%s_menos_V0" % nm] = dif_familias([(r["familia"], r["pipelines"][nm]["ouro"]["decisao"] == "verificada" and r["pipelines"][nm]["ouro"]["ok"],
                                                                  r["pipelines"]["V0"]["ouro"]["decisao"] == "verificada" and r["pipelines"]["V0"]["ouro"]["ok"])
                                                                 for r in rs])
    return D


def custo(rs):
    seg = sorted(r["segundos_runtime"] or 0 for r in rs)
    p = lambda q: seg[min(len(seg) - 1, int(q * len(seg)))] if seg else 0  # noqa: E731
    return {"segundos_runtime_p50": p(0.5), "segundos_runtime_p95": p(0.95), "segundos_runtime_max": seg[-1] if seg else 0,
            "segundos_total_medio": round(sum(r["segundos"] for r in rs) / max(1, len(rs)), 3),
            "tarefas_com_timeout": sum(r["timeouts"] > 0 for r in rs), "n_C_medio": round(sum(r["n_C"] for r in rs) / max(1, len(rs)), 1),
            "n_vp_medio": round(sum(r["n_vp"] for r in rs) / max(1, len(rs)), 2), "n_vp_max": max((r["n_vp"] for r in rs), default=0)}


def resumo(rs):
    return {"tarefas": len(rs), "familias": len({r["familia"] for r in rs}), "ouro_em_vp": sum(r["ouro_em_vp"] for r in rs),
            "ref_viola_criterio": sum(r["ref_viola_criterio"] or r["ref_viola_det"] for r in rs),
            "verificadores": {nm: resumo_verificador(rs, nm) for nm in ("V0", "V1", "V2", "V3")}, "comparacoes": comparacoes(rs), "custo": custo(rs)}


def portao_a(Rd, Ro, rss_mb):
    """Rd/Ro = resumo(dev)/resumo(dev_ood). Critérios fixados antes de gerar os dados (E11.md §7)."""
    vd, vo = Rd["verificadores"], Ro["verificadores"]
    c = {}
    c["A1_falso_aceite"] = (vd["V3"]["falso_aceite"] <= LIM_FALSO_ACEITE * vd["V3"]["unidades"] and vo["V3"]["falso_aceite"] <= LIM_FALSO_ACEITE * vo["V3"]["unidades"]
                            and Rd["comparacoes"]["falso_aceite_V0_menos_V3"]["ic95_pp"][0] > 0)
    c["A2_mais_verificados"] = (Rd["comparacoes"]["ouro_verificada_ok_V3_menos_V0"]["ic95_pp"][0] > 0
                                and Ro["comparacoes"]["ouro_verificada_ok_V3_menos_V0"]["ic95_pp"][0] > 0)
    c["A3_sem_elevar_falsos_concluidos"] = all(v["V3"]["pipelines"][pr]["falsos_concluidos"] <= v["V0"]["pipelines"][pr]["falsos_concluidos"]
                                               for v in (vd, vo) for pr in PROPOSITORES)
    c["A4_abstencao_quando_indeterminado"] = all(v["V3"]["aceite_indeterminado_pct"] <= 100 * LIM_ACEITE_INDETERMINADO for v in (vd, vo))
    c["A5_criterios_validos"] = Rd["ref_viola_criterio"] == 0 and Ro["ref_viola_criterio"] == 0
    c["A6_custo"] = (all(R["custo"]["segundos_runtime_p95"] <= LIM_P95_SEGUNDOS and R["custo"]["tarefas_com_timeout"] <= LIM_TIMEOUTS * R["tarefas"]
                         for R in (Rd, Ro)) and rss_mb <= 2048)
    return {"criterios": c, "passa": all(c.values())}

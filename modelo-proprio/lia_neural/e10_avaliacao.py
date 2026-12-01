"""E10: métricas e PORTÃO pré-registrado (docs/avaliacao/E10.md §6–§7)."""
import random

from . import e4_avaliacao as A4

VERSAO = "lia-e10-avaliacao/1"
LIMIAR_DECISAO = 0.90
SIMPLES = ("K%d", "T%d", "busca", "aleatorio")


def _pct(a, b):
    return round(100.0 * a / max(1, b), 2)


def resumo(rs):
    n = len(rs)
    k = sum(r["sucesso"] for r in rs); ke = sum(r["sucesso_estrito"] for r in rs)
    grupo = lambda f: [r for r in rs if f(r)]  # noqa: E731
    amb = grupo(lambda r: r["estado_ouro"] in ("ambiguo", "insuficiente"))
    con = grupo(lambda r: r["estado_ouro"] == "contraditorio")
    fora = grupo(lambda r: r["estado_ouro"] == "fora_escopo")
    cons = grupo(lambda r: r["estado_ouro"] == "consistente")
    por = lambda chave: {str(v): {"n": len(g), "sucesso_pct": _pct(sum(r["sucesso"] for r in g), len(g)),  # noqa: E731
                                  "estrito_pct": _pct(sum(r["sucesso_estrito"] for r in g), len(g)), "falsos": sum(r["falso_concluido"] for r in g)}
                         for v in sorted({str(r[chave]) for r in rs}) for g in [[r for r in rs if str(r[chave]) == v]]}
    comp = {c: sum(r["componentes"][c] for r in rs) for c in ("papel", "relacao", "sitios", "valor")}
    ncl = sum(r["componentes"]["n"] for r in rs)
    prop = sum(r["propostas"] for r in rs)
    pares = {}
    for r in rs:
        if r["par"]:
            pares.setdefault(r["par"], []).append(r["sucesso_estrito"])
    return {"n": n, "sucesso": k, "sucesso_pct": _pct(k, n), "ic_wilson95": A4._wilson(k, n),
            "estrito": ke, "estrito_pct": _pct(ke, n), "estrito_ic_wilson95": A4._wilson(ke, n),
            "falsos_concluidos": sum(r["falso_concluido"] for r in rs),
            "pedir_ok": round(sum(r["decisao"] == "pedir_esclarecimento" and r["estado"] == r["estado_ouro"] for r in amb) / max(1, len(amb)), 4),
            "pedir_n": len(amb),
            "contradicao_ok": round(sum(r["decisao"] == "abster" and r["estado"] == "contraditorio" for r in con) / max(1, len(con)), 4),
            "contradicao_n": len(con),
            "fora_ok": round(sum(r["decisao"] == "abster" and r["estado"] == "fora_escopo" for r in fora) / max(1, len(fora)), 4),
            "execucao": round(sum(r["tentou_editar"] and r["decisao"] not in ("pedir_esclarecimento", "abster") for r in cons) / max(1, len(cons)), 4),
            "execucao_n": len(cons),
            "edicao_pct": _pct(sum(r["sucesso"] for r in cons), len(cons)),
            "interp_exata_pct": _pct(sum(r["interp_exata"] for r in rs), n),
            "componentes_pct": {c: _pct(v, ncl) for c, v in comp.items()},
            "interp_invalidas_pct": _pct(sum(r["interp_invalidas"] for r in rs), prop),
            "planos_invalidos_pct": _pct(sum(r["planos_invalidos"] for r in rs), prop), "propostas": prop,
            "pares": len(pares), "pares_ambos_pct": _pct(sum(all(v) and len(v) == 2 for v in pares.values()), len(pares)),
            "por_tipo": por("tipo"), "por_estrutura": por("estrutura"), "por_combo_reservado": por("combo_reservado"),
            "decisoes": {d: sum(r["decisao"] == d for r in rs) for d in ("verificada", "so_visiveis", "pedir_esclarecimento", "abster", "abstem")},
            "tentativas_media": round(sum(r["tentativas"] for r in rs) / max(1, n), 2),
            "segundos_por_tarefa": round(sum(r["segundos"] for r in rs) / max(1, n), 4)}


def dif_familias(rx, ry, chave="sucesso_estrito", n=4000, semente=0):
    """x − y pareado por tarefa; IC 95 % reamostrando FAMÍLIAS"""
    fam = {}
    for a, b in zip(rx, ry):
        assert a["id"] == b["id"]
        fam.setdefault(a["familia"], []).append((int(a[chave]), int(b[chave])))
    ks = sorted(fam); r = random.Random(semente)
    tot = lambda sel: (sum(x - y for k in sel for x, y in fam[k]), sum(len(fam[k]) for k in sel))  # noqa: E731
    d, m = tot(ks)
    ds = sorted((lambda s: s[0] / s[1])(tot([r.choice(ks) for _ in ks])) for _ in range(n))
    return {"diferenca_pp": round(100 * d / m, 2), "ic95_pp": [round(100 * ds[int(0.025 * n)], 2), round(100 * ds[int(0.975 * n) - 1], 2)],
            "so_x": sum(x and not y for k in ks for x, y in fam[k]), "so_y": sum(y and not x for k in ks for x, y in fam[k]), "familias": len(ks), "n": m,
            "chave": chave}


def melhor_simples(S, k):
    nomes = [x % k if "%" in x else x for x in SIMPLES]
    return max(nomes, key=lambda nm: (S[nm]["runtime"]["estrito_pct"], nm))


def atribuicao(rx, ro):
    """falhas de x atribuídas a gerador/oráculo, verificador, runtime ou modelo (usa o `ouro` como referência)"""
    out = {"gerador_oraculo": 0, "verificador": 0, "runtime": 0, "modelo": 0}
    for a, o in zip(rx, ro):
        assert a["id"] == o["id"]
        if a["sucesso_estrito"]:
            continue
        if not o["sucesso"]:
            out["verificador" if o["decisao"] == "so_visiveis" else "gerador_oraculo"] += 1
        elif a["interp_decisiva_exata"]:
            out["runtime"] += 1
        else:
            out["modelo"] += 1
    return out


def comparacoes(S, k):
    """S: nome -> {resultados, runtime}"""
    p = "P%d" % k
    D = {}
    for y in ("K%d" % k, "T%d" % k, "busca", "aleatorio") + tuple("%s_%s" % (p, v) for v in ("sem_pedido", "sem_estado", "sem_historico", "sem_composicao")):
        if y in S:
            D["%s_menos_%s_estrito" % (p, y)] = dif_familias(S[p]["resultados"], S[y]["resultados"])
    for v in ("sem_pedido", "sem_estado", "sem_historico", "sem_composicao"):
        y = "%s_%s" % (p, v)
        if y in S:
            D["%s_menos_%s_exata" % (p, y)] = dif_familias(S[p]["resultados"], S[y]["resultados"], "interp_exata")
    b = melhor_simples(S, k)
    D["%s_melhor_simples" % p] = b
    D["%s_menos_melhor_simples_estrito" % p] = dif_familias(S[p]["resultados"], S[b]["resultados"])
    if "ouro" in S:
        D["%s_atribuicao" % p] = atribuicao(S[p]["resultados"], S["ouro"]["resultados"])
    return D


def criterios(Sd, Dd, So, Do, k, auditoria_ok):
    p = "P%d" % k
    r = Sd[p]["runtime"]
    return {"1_zero_falsos": r["falsos_concluidos"] == 0 and So[p]["runtime"]["falsos_concluidos"] == 0,
            "2_decisoes": r["pedir_ok"] >= LIMIAR_DECISAO and r["contradicao_ok"] >= LIMIAR_DECISAO and r["execucao"] >= LIMIAR_DECISAO,
            "3_acima_da_melhor_simples": Dd["%s_menos_melhor_simples_estrito" % p]["ic95_pp"][0] > 0,
            "4_ood_acima_da_melhor_simples": Do["%s_menos_melhor_simples_estrito" % p]["ic95_pp"][0] > 0,
            "5_sem_pedido_degrada": Dd["%s_menos_%s_sem_pedido_exata" % (p, p)]["ic95_pp"][0] > 0,
            "6_auditoria": bool(auditoria_ok)}

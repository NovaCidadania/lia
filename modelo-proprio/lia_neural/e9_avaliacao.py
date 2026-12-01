"""E9: métricas (sucesso estrito, falsos concluídos, abstenção, validade, usa_pedido nos pares, decomposição) e o PORTÃO pré-registrado
(docs/avaliacao/E9.md §7). Por semente k ∈ {1, 2}, na partição `dev`:
  1. sucesso Pk − Kk com IC 95 % por família acima de 0;
  2. usa_pedido(Pk) com limite inferior do IC 95 % (pares) acima de 0,5;
  3. planos inválidos de Pk < 5 % dos planos propostos;
  4. zero falso concluído de Pk (oráculo + indevido);
  5. usa_pedido(Pk) − usa_pedido(Pk_sem_texto) com IC pareado acima de 0 e sucesso Pk − Pk_sem_estado com IC por família acima de 0."""
import random

from . import e4_avaliacao as A4, e8_avaliacao as A8

VERSAO = "lia-e9-avaliacao/1"
LIMITE_INVALIDOS_PCT = 5.0


def resumo(rs):
    ed = [r for r in rs if r["tipo"] in ("uma", "duas", "distrator")]
    ab = [r for r in rs if r["tipo"] not in ("uma", "duas", "distrator")]
    k = sum(r["sucesso"] for r in rs)
    prop = sum(r["propostas"] for r in rs)
    por_tipo = {}
    for r in rs:
        g = por_tipo.setdefault(r["tipo"], {"n": 0, "sucesso": 0, "verificadas": 0, "falsos": 0})
        g["n"] += 1; g["sucesso"] += r["sucesso"]; g["verificadas"] += r["decisao"] == "verificada"; g["falsos"] += r["falso_oraculo"] or r["indevido"]
    duas = [r for r in rs if r["tipo"] == "duas"]
    return {"n": len(rs), "sucesso": k, "sucesso_pct": round(100.0 * k / max(1, len(rs)), 2), "ic_wilson95": A4._wilson(k, len(rs)),
            "sucesso_edicao_pct": round(100.0 * sum(r["sucesso"] for r in ed) / max(1, len(ed)), 2),
            "abstencao_correta_pct": round(100.0 * sum(r["sucesso"] for r in ab) / max(1, len(ab)), 2),
            "cobertura_edicao": round(sum(r["decisao"] == "verificada" for r in ed) / max(1, len(ed)), 4),
            "falsos_oraculo": sum(r["falso_oraculo"] for r in rs), "concluidos_indevidos": sum(r["indevido"] for r in rs),
            "falsos_total": sum(r["falso_oraculo"] or r["indevido"] for r in rs),
            "so_visiveis": sum(r["decisao"] == "so_visiveis" for r in rs), "ambiguas": sum(r["motivo"] == "ambigua" for r in rs),
            "abstencoes": {d: sum(r["decisao"] == d for r in rs) for d in ("abstem", "abster", "pedir_contexto")},
            "planos_propostos": prop, "planos_invalidos": sum(r["invalidos"] for r in rs),
            "planos_invalidos_pct": round(100.0 * sum(r["invalidos"] for r in rs) / max(1, prop), 2),
            "sequencias_completas_duas": round(sum(bool(r["primeiro_plano"]) and isinstance(r["primeiro_plano"], dict)
                                                   and len(r["primeiro_plano"].get("edicoes", [])) == 2 for r in duas) / max(1, len(duas)), 4),
            "por_tipo": por_tipo, "por_profundidade": {
                "1": round(100.0 * sum(r["sucesso"] for r in ed if r["tipo"] != "duas") / max(1, sum(r["tipo"] != "duas" for r in ed)), 2),
                "2": round(100.0 * sum(r["sucesso"] for r in duas) / max(1, len(duas)), 2)},
            "tentativas_media": round(sum(r["tentativas"] for r in rs) / max(1, len(rs)), 2),
            "segundos_por_tarefa": round(sum(r["segundos"] for r in rs) / max(1, len(rs)), 3)}


def por_classes(rs):
    out = {}
    for r in rs:
        g = out.setdefault("%s|%s" % (r["tipo"], r["classes"]), [0, 0]); g[0] += r["sucesso"]; g[1] += 1
    return out


def dif_familias(rx, ry, n=4000, semente=0):
    """sucesso(x) − sucesso(y) pareado por tarefa, IC 95 % reamostrando FAMÍLIAS"""
    fam = {}
    for a, b in zip(rx, ry):
        assert a["id"] == b["id"]
        fam.setdefault(a["familia"], []).append((a["sucesso"], b["sucesso"]))
    ks = sorted(fam); r = random.Random(semente)
    tot = lambda sel: (sum(x - y for k in sel for x, y in fam[k]), sum(len(fam[k]) for k in sel))  # noqa: E731
    d, m = tot(ks)
    ds = sorted((lambda s: s[0] / s[1])(tot([r.choice(ks) for _ in ks])) for _ in range(n))
    return {"diferenca_pp": round(100 * d / m, 2), "ic95_pp": [round(100 * ds[int(0.025 * n)], 2), round(100 * ds[int(0.975 * n) - 1], 2)],
            "so_x": sum(x and not y for k in ks for x, y in fam[k]), "so_y": sum(y and not x for k in ks for x, y in fam[k]), "familias": len(ks), "n": m}


def postos(rankings, ts):
    """rankings: id -> lista de chaves (edições únicas) em ordem; -> id -> {chave: posto} para as chaves-ouro do próprio par"""
    out = {}
    for t in ts:
        if t.get("contrafactual") != "mesmo_codigo":
            continue
        lst = rankings.get(t["id"], [])
        p = {k: i + 1 for i, k in enumerate(lst)}
        out[t["id"]] = p
    return out


def _chave(pl):
    from . import e9_tarefas as T
    return T.chave_plano(pl)


def _postos_a8(rankings, ts):
    """converte para o formato do E8: postos[id][correto] com `correto` = chave do plano-ouro"""
    ps = postos(rankings, ts)
    tt = []
    for t in ts:
        if t.get("contrafactual") != "mesmo_codigo":
            continue
        n = len(rankings.get(t["id"], [])) + 1
        own, other = _chave(t["plano_ouro"]), _chave(t["par_ouro"])
        ps[t["id"]] = {own: ps[t["id"]].get(own, n), other: ps[t["id"]].get(other, n)}
        tt.append({"id": t["id"], "familia": t["familia"], "contrafactual": "mesmo_codigo", "par": t["par"], "correto": own})
    return ps, tt


def usa_pedido(rankings, ts):
    ps, tt = _postos_a8(rankings, ts)
    return A8.usa_pedido(ps, tt)


def dif_usa_pedido(rx, ry, ts):
    px, tt = _postos_a8(rx, ts)
    py, _ = _postos_a8(ry, ts)
    return A8.diferenca_usa_pedido(px, py, tt)


def criterios(S, D, k):
    p = "P%d" % k
    return {"1_acima_de_K": D["%s_menos_K%d_sucesso" % (p, k)]["ic95_pp"][0] > 0,
            "2_usa_pedido": S[p]["usa_pedido"]["ic95_pares"] is not None and S[p]["usa_pedido"]["ic95_pares"][0] > 0.5,
            "3_invalidos": S[p]["runtime"]["planos_invalidos_pct"] < LIMITE_INVALIDOS_PCT,
            "4_zero_falsos": S[p]["runtime"]["falsos_total"] == 0,
            "5_ablacoes": D["%s_menos_%s_sem_texto_usa_pedido" % (p, p)]["ic95"][0] > 0 and D["%s_menos_%s_sem_estado_sucesso" % (p, p)]["ic95_pp"][0] > 0}


def comparacoes(s, ts, k):
    """s: nome -> {resultados, rankings}; ts: tarefas da partição"""
    p = "P%d" % k
    D = {}
    for y in ("K%d" % k, "busca", "aleatorio", "%s_sem_texto" % p, "%s_sem_estado" % p, "exaustiva", "ouro"):
        D["%s_menos_%s_sucesso" % (p, y)] = dif_familias(s[p]["resultados"], s[y]["resultados"])
    for y in ("K%d" % k, "%s_sem_texto" % p, "%s_sem_estado" % p, "busca"):
        D["%s_menos_%s_usa_pedido" % (p, y)] = dif_usa_pedido(s[p]["rankings"], s[y]["rankings"], ts)
    return D

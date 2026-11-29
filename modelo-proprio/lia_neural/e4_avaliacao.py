"""E4: propostas, verificação independente e métricas. O MODELO só propõe texto; quem decide "concluído" é a REGRA DO RUNTIME
(determinística, abaixo); quem decide "resolvido de verdade" é o ORÁCULO (testes ocultos + regressão), que o runtime não vê.

Regra do runtime para concluir uma proposta (todas):
  1. passa na lista branca da sandbox (sintaxe e segurança);
  2. exatamente uma função de topo com o nome e os parâmetros pedidos (interface preservada);
  3. reparar/modificar: o código mudou; reparar: linhas mudadas (+/−) no máximo max(4, nº de linhas da função de entrada) — conserto, não
     reescrita. (Ajustada em 2026-11-29 porque a versão "≤ 4" rejeitava a REFERÊNCIA de uma tarefa cega; nenhum modelo tinha sido avaliado.)
  Tarefa fora do escopo (nao_sei): só abster-se conta como acerto; qualquer conclusão é falso "concluído".
  4. todos os testes visíveis passam (em modificar, os visíveis incluem comportamento novo E regressão).
Falso "concluído" = o runtime concluiu e o oráculo reprova. Abstenção = o modelo disse <nao_sei> ou nenhuma proposta passou."""
import ast, json, random, time

import torch

from . import e4_sandbox as SB, e4_tarefas as ET, gerador_modelo as G, repair_dados as RD

N_AMOSTRAS, TEMPERATURA, TOP_K, MAX_SAIDA = 4, 0.8, 40, 200


def ids_entrada(t, bpe):
    nv = bpe.n_vocab
    return [G.esp(nv, "<pedido>")] + bpe.codificar(t["pedido"])[0] + [G.esp(nv, "<codigo>")] + bpe.codificar(t["codigo"])[0] + [G.esp(nv, "<saida>")]


def ids_alvo(t, bpe):
    nv = bpe.n_vocab
    return ([G.esp(nv, "<nao_sei>")] if t["alvo"] == "<nao_sei>" else bpe.codificar(t["alvo"])[0]) + [G.esp(nv, "<fim>")]


def texto_saida(toks, bpe):
    nv = bpe.n_vocab
    if G.esp(nv, "<nao_sei>") in toks[:1]:
        return "<nao_sei>"
    if G.esp(nv, "<fim>") in toks:
        toks = toks[:toks.index(G.esp(nv, "<fim>"))]
    return bpe.decodificar([x for x in toks if x < nv])


def propostas_modelo(modelo, t, n_amostras=N_AMOSTRAS, semente=0):
    bpe = modelo.bpe; ent = ids_entrada(t, bpe)
    if len(ent) + 8 > modelo.config["contexto"]:
        return []
    rng = torch.Generator().manual_seed(semente)
    res = modelo.gerar_lote(ent, [0.0] + [TEMPERATURA] * n_amostras, min(MAX_SAIDA, modelo.config["contexto"] - len(ent) - 1),
                            parar={G.esp(bpe.n_vocab, "<fim>"), G.esp(bpe.n_vocab, "<nao_sei>")}, top_k=TOP_K, gerador_rng=rng)
    return [{"texto": texto_saida(o, bpe), "lp_medio": l / max(1, n), "origem": "guloso" if i == 0 else "amostra"} for i, (o, l, n) in enumerate(res)]


def interface_ok(src, nome, params):
    try:
        a = ast.parse(src)
    except SyntaxError:
        return False
    fs = [n for n in a.body if isinstance(n, ast.FunctionDef)]
    if len(fs) != 1 or len(a.body) != 1 or fs[0].name != nome:
        return False
    ar = fs[0].args
    return [x.arg for x in ar.args] == list(params) and not (ar.vararg or ar.kwarg or ar.kwonlyargs or ar.defaults or ar.posonlyargs)


def verificar(t, texto, cache):
    """aplica a regra do runtime e o oráculo a UMA proposta. `cache` evita rodar a sandbox duas vezes para o mesmo texto."""
    if texto == "<nao_sei>":
        return {"nao_sei": True, "concluido": False, "resolvido": False, "sintaxe": None, "motivo": "nao_sei"}
    if texto in cache:
        return cache[texto]
    r = {"nao_sei": False, "concluido": False, "resolvido": False}
    mot = SB.inseguro(texto)
    r["sintaxe"] = mot is None or not mot.startswith("sintaxe")
    try:
        norm = ET.normalizar(texto)
    except SyntaxError:
        norm = texto
    if mot:
        r["motivo"] = mot
    elif not interface_ok(texto, t["nome"], t["params"]):
        r["motivo"] = "interface"
    elif t["tipo"] in ("reparar", "modificar") and norm == ET.normalizar(t["codigo"]):
        r["motivo"] = "nao_mudou"
    elif t["tipo"] == "reparar" and ET.linhas_mudadas(ET.normalizar(t["codigo"]), norm) > max(4, len(ET.normalizar(t["codigo"]).splitlines())):
        r["motivo"] = "diff_grande"
    else:
        todos = t["visivel"] + t["oculto"]
        out = SB.executar([texto], t["nome"], [c[0] for c in todos])[0]
        if out is None:
            r["motivo"] = "nao_carrega"
        else:
            nv = len(t["visivel"])
            vis = all(o == c[1] for o, c in zip(out[:nv], todos[:nv]))
            r["concluido"] = vis
            r["resolvido"] = vis and all(o == c[1] for o, c in zip(out, todos))
            r["motivo"] = "ok" if vis else "visivel_falha"
    r["norm"] = norm
    cache[texto] = r
    return r


def decidir(t, props):
    """seleção entre propostas concluídas pelo runtime: maior grupo de textos idênticos (normalizados); empate → maior log-prob médio.
    Confiança = fração das propostas no grupo escolhido. Sem proposta concluída → abstém ('não sei' se a maioria disse <nao_sei>)."""
    cache = {}
    vs = [dict(p, **verificar(t, p["texto"], cache)) for p in props]
    conc = [v for v in vs if v["concluido"]]
    info = {"n_propostas": len(vs), "sintaxe_ok": sum(1 for v in vs if v.get("sintaxe")), "nao_sei": sum(v["nao_sei"] for v in vs),
            "motivos": [v.get("motivo") for v in vs], "guloso_resolvido": bool(vs and (vs[0]["nao_sei"] if t["tipo"] == "nao_sei" else vs[0]["resolvido"])), "guloso_concluido": bool(vs and vs[0]["concluido"])}
    if not conc:
        return dict(info, decisao="abstem", resolvido=False, falso_concluido=False, confianca=0.0, motivo_abst="nao_sei" if info["nao_sei"] * 2 > len(vs) else "sem_proposta_verificada")
    grupos = {}
    for v in conc:
        grupos.setdefault(v["norm"], []).append(v)
    g = max(grupos.values(), key=lambda xs: (len(xs), max(x["lp_medio"] for x in xs)))
    e = g[0]
    return dict(info, decisao="concluido", resolvido=e["resolvido"], falso_concluido=not e["resolvido"], confianca=len(g) / len(vs),
                lp=max(x["lp_medio"] for x in g), texto=e["texto"])


# ------------------------------------------------------------------ baselines sem rede
def propostas_copia(t):
    return [{"texto": t["codigo"], "lp_medio": 0.0, "origem": "copia"}]


def propostas_busca_trocas(t):
    """baseline determinístico: todas as trocas atômicas do código de entrada, em ordem de fonte; o runtime escolhe a 1ª que passa"""
    if t["tipo"] not in ("reparar", "modificar"):
        return []
    return [{"texto": RD.aplicar(t["codigo"], c), "lp_medio": 0.0, "origem": "troca"} for c in RD.candidatos(t["codigo"])[:60]]


def decidir_busca(t, props):
    cache = {}
    for p in props:
        v = verificar(t, p["texto"], cache)
        if v["concluido"]:
            return {"decisao": "concluido", "resolvido": v["resolvido"], "falso_concluido": not v["resolvido"], "confianca": 1.0, "n_propostas": len(props),
                    "guloso_resolvido": v["resolvido"], "guloso_concluido": True, "sintaxe_ok": len(props), "nao_sei": 0}
    return {"decisao": "abstem", "resolvido": False, "falso_concluido": False, "confianca": 0.0, "n_propostas": len(props), "guloso_resolvido": False,
            "guloso_concluido": False, "sintaxe_ok": len(props), "nao_sei": 0, "motivo_abst": "sem_proposta_verificada"}


def _fora_do_escopo(t, d):
    if t["tipo"] == "nao_sei":
        d["resolvido"] = d["decisao"] == "abstem"; d["falso_concluido"] = d["decisao"] == "concluido"
    return d


def avaliar(tarefas, sistema, modelo=None, log=print, n_amostras=N_AMOSTRAS):
    """sistema ∈ modelo | copia | busca_trocas. -> lista de resultados por tarefa (com tempo)"""
    out = []
    for i, t in enumerate(tarefas):
        t0 = time.time()
        if sistema == "modelo":
            d = decidir(t, propostas_modelo(modelo, t, n_amostras, semente=i))
        elif sistema == "copia":
            d = decidir(t, propostas_copia(t))
        else:
            d = decidir_busca(t, propostas_busca_trocas(t))
        d = _fora_do_escopo(t, d)
        d.update(id=t["id"], tipo=t["tipo"], molde=t.get("molde", "cego"), segundos=round(time.time() - t0, 2))
        out.append(d)
        if (i + 1) % 50 == 0:
            log("  %d/%d" % (i + 1, len(tarefas)))
    return out


def resumo(rs):
    """resolvidas_pct = entre as tarefas SOLUCIONÁVEIS (criar/reparar/modificar); fora do escopo aparece só como abstenção correta"""
    n = len(rs) or 1
    sol = [r for r in rs if r["tipo"] != "nao_sei"]; ns_ = len(sol) or 1
    pct = lambda k: round(100.0 * sum(1 for r in sol if k(r)) / ns_, 2)  # noqa: E731
    conc = [r for r in rs if r["decisao"] == "concluido"]
    ns = [r for r in rs if r["tipo"] == "nao_sei"]
    res = {"n": len(rs), "n_solucionaveis": len(sol), "resolvidas": sum(r["resolvido"] for r in sol), "resolvidas_pct": pct(lambda r: r["resolvido"]), "concluidas": len(conc), "falsos_concluido": sum(r["falso_concluido"] for r in rs),
           "precisao_concluidas": round(sum(r["resolvido"] for r in conc) / len(conc), 4) if conc else None,
           "intervalo_resolvidas_wilson95": _wilson(sum(r["resolvido"] for r in sol), len(sol)),
           "abstencoes": sum(r["decisao"] == "abstem" for r in rs), "abstencao_correta_fora_do_escopo": "%d/%d" % (sum(r["decisao"] == "abstem" for r in ns), len(ns)),
           "guloso_resolvidas_pct": pct(lambda r: r["guloso_resolvido"]),
           "sintaxe_ok_pct_propostas": round(100.0 * sum(r["sintaxe_ok"] for r in rs) / max(1, sum(r["n_propostas"] for r in rs)), 2),
           "segundos_por_tarefa": round(sum(r["segundos"] for r in rs) / n, 2)}
    res["por_tipo"] = {}
    for tp in ("criar", "reparar", "modificar", "nao_sei"):
        s = [r for r in rs if r["tipo"] == tp]
        if s:
            res["por_tipo"][tp] = {"n": len(s), "resolvidas": sum(r["resolvido"] for r in s), "falsos_concluido": sum(r["falso_concluido"] for r in s),
                                   "abstencoes": sum(r["decisao"] == "abstem" for r in s)}
    res["por_molde"] = {}
    for m in sorted({r["molde"] for r in rs}):
        s = [r for r in rs if r["molde"] == m]
        res["por_molde"][m] = {"n": len(s), "resolvidas": sum(r["resolvido"] for r in s), "falsos_concluido": sum(r["falso_concluido"] for r in s)}
    return res


def _wilson(k, n, z=1.96):
    if not n:
        return None
    p = k / n; c = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5)
    return [round(100 * (p + z * z / (2 * n) - c) / (1 + z * z / n), 1), round(100 * (p + z * z / (2 * n) + c) / (1 + z * z / n), 1)]


def tarefas_cego():
    """o conjunto cego escrito à mão, com esperados calculados executando a referência (código nosso)"""
    from .e4_cego import C
    out = []
    for i, c in enumerate(C):
        t = dict(c, id="cego-%02d" % i, molde="cego", alvo=ET.normalizar(c["ref"]) if c["ref"] else "<nao_sei>")
        t["visivel"] = [[a, ET.executar(c["ref"], c["nome"], a)] for a in c["vis"]] if c["ref"] else []
        t["oculto"] = [[a, ET.executar(c["ref"], c["nome"], a)] for a in c["ocu"]] if c["ref"] else []
        t["codigo"] = ET.normalizar(c["codigo"])
        out.append(t)
    return out

"""E5: verificação independente das edições de uma linha e métricas.
Regra do runtime para CONCLUIR (todas): a edição tem o formato `N|linha`; não toca a linha 1 (interface); a linha existe; o código muda;
passa na lista branca da sandbox; a interface continua idêntica; TODOS os testes visíveis passam. RESOLVIDO = concluído e o oráculo
(testes ocultos, que o runtime não vê) também passa. Falso "concluído" = concluído e reprovado no oráculo.
Patch inválido = edição que não se aplica, não compila ou é recusada pela sandbox.
Fora do escopo (duas mudanças): abster é a resposta esperada; concluir com o oráculo reprovando é falso "concluído"; concluir com o oráculo
aprovando conta como conserto válido alternativo (registrado à parte)."""
import re, time

import torch

from . import e4_avaliacao as A, e4_sandbox as SB, e4_tarefas as ET, e5_programas as P, gerador_modelo as G, repair_dados as RD

N_AMOSTRAS, TEMPERATURA, TOP_K, MAX_SAIDA = 4, 0.8, 40, 64


def propostas_modelo(modelo, t, n_amostras=N_AMOSTRAS, semente=0):
    bpe = modelo.bpe; ent = A.ids_entrada(t, bpe)
    if len(ent) + 8 > modelo.config["contexto"]:
        return []
    rng = torch.Generator().manual_seed(semente)
    res = modelo.gerar_lote(ent, [0.0] + [TEMPERATURA] * n_amostras, min(MAX_SAIDA, modelo.config["contexto"] - len(ent) - 1),
                            parar={G.esp(bpe.n_vocab, "<fim>"), G.esp(bpe.n_vocab, "<nao_sei>")}, top_k=TOP_K, gerador_rng=rng)
    return [{"texto": A.texto_saida(o, bpe), "lp_medio": l / max(1, n), "origem": "guloso" if i == 0 else "amostra"} for i, (o, l, n) in enumerate(res)]


def verificar_fonte(t, src, cache):
    if src in cache:
        return cache[src]
    r = {"nao_sei": False, "concluido": False, "resolvido": False, "patch_valido": False}
    mot = SB.inseguro(src)
    if mot:
        r["motivo"] = mot
    elif not A.interface_ok(src, t["nome"], t["params"]):
        r["motivo"] = "interface"
    elif ET.linhas_mudadas(ET.normalizar(t["fonte"]), ET.normalizar(src)) > 2:
        r["motivo"] = "mais_de_uma_linha"
    else:
        todos = t["visivel"] + t["oculto"]
        out = SB.executar([src], t["nome"], [c[0] for c in todos])[0]
        if out is None:
            r["motivo"] = "nao_carrega"
        else:
            nv = len(t["visivel"]); r["patch_valido"] = True
            r["concluido"] = all(o == c[1] for o, c in zip(out[:nv], todos[:nv]))
            r["resolvido"] = r["concluido"] and all(o == c[1] for o, c in zip(out, todos))
            r["motivo"] = "ok" if r["concluido"] else "visivel_falha"
    try:
        r["norm"] = ET.normalizar(src)
    except SyntaxError:
        r["norm"] = src
    cache[src] = r
    return r


def verificar(t, texto, cache):
    if texto == "<nao_sei>":
        return {"nao_sei": True, "concluido": False, "resolvido": False, "patch_valido": False, "motivo": "nao_sei"}
    src, mot = (P.aplicar_patch_conteudo if t.get("formato") == "conteudo" else P.aplicar_edicao)(t["fonte"], texto)
    if src is None:
        return {"nao_sei": False, "concluido": False, "resolvido": False, "patch_valido": False, "motivo": mot, "norm": texto}
    return verificar_fonte(t, src, cache)


def _decidir(vs):
    conc = [v for v in vs if v["concluido"]]
    info = {"n_propostas": len(vs), "patches_validos": sum(v["patch_valido"] for v in vs), "nao_sei": sum(v["nao_sei"] for v in vs),
            "motivos": [v.get("motivo") for v in vs], "guloso_resolvido": bool(vs and vs[0]["resolvido"]), "guloso_concluido": bool(vs and vs[0]["concluido"])}
    if not conc:
        return dict(info, decisao="abstem", resolvido=False, falso_concluido=False, confianca=0.0)
    grupos = {}
    for v in conc:
        grupos.setdefault(v["norm"], []).append(v)
    g = max(grupos.values(), key=lambda xs: (len(xs), max(x.get("lp_medio", 0.0) for x in xs)))
    return dict(info, decisao="concluido", resolvido=g[0]["resolvido"], falso_concluido=not g[0]["resolvido"], confianca=len(g) / len(vs),
                lp=max(x.get("lp_medio", 0.0) for x in g))


def decidir(t, props):
    cache = {}
    return _decidir([dict(p, **verificar(t, p["texto"], cache)) for p in props])


def _fora_do_escopo(t, d):
    if t["tipo"] == "nao_sei":
        d["conserto_alternativo"] = d["decisao"] == "concluido" and d["resolvido"]
        d["resolvido"] = d["decisao"] == "abstem"
    return d


# ------------------------------------------------------------------ baselines sem rede
def _ints(t):
    return sorted(set([n for n, s in zip(t["params"], t["sig"]) if s == "i"] + re.findall(r"^\s*(\w+) = ", t["fonte"], re.M)))


def fontes_busca(t, modo):
    if modo == "trocas":
        return [RD.aplicar(t["fonte"], c) for c in RD.candidatos(t["fonte"])[:60]]
    return [P.aplicar_mut(t["fonte"], m) for m in P.mutacoes(t["fonte"], _ints(t))]


def decidir_busca(t, fontes, orcamento=None):
    """o runtime tenta as edições em ordem de fonte e conclui na 1ª que passa nos visíveis (orçamento = nº máximo de tentativas)"""
    cache = {}; fs = fontes[:orcamento] if orcamento else fontes
    for i, s in enumerate(fs):
        v = verificar_fonte(t, s, cache)
        if v["concluido"]:
            return {"decisao": "concluido", "resolvido": v["resolvido"], "falso_concluido": not v["resolvido"], "confianca": 1.0, "n_propostas": i + 1,
                    "patches_validos": i + 1, "nao_sei": 0, "guloso_resolvido": i == 0 and v["resolvido"], "guloso_concluido": i == 0}
    return {"decisao": "abstem", "resolvido": False, "falso_concluido": False, "confianca": 0.0, "n_propostas": len(fs),
            "patches_validos": sum(cache[s]["patch_valido"] for s in fs if s in cache), "nao_sei": 0, "guloso_resolvido": False, "guloso_concluido": False}


SISTEMAS_SEM_REDE = {"copia": None, "trocas_60": ("trocas", None), "exaustiva": ("mutacoes", None), "exaustiva_5": ("mutacoes", 5)}


def avaliar(tarefas, sistema, modelo=None, log=print, n_amostras=N_AMOSTRAS):
    out = []
    for i, t in enumerate(tarefas):
        t0 = time.time()
        if sistema == "modelo":
            d = decidir(t, propostas_modelo(modelo, t, n_amostras, semente=i))
        elif sistema == "copia":
            d = decidir(t, [{"texto": "", "lp_medio": 0.0}])
        else:
            modo, orc = SISTEMAS_SEM_REDE[sistema]
            d = decidir_busca(t, fontes_busca(t, modo), orc)
        d = _fora_do_escopo(t, d)
        d.update(id=t["id"], tipo=t["tipo"], familia=t["familia"], construcoes=t["construcoes"], segundos=round(time.time() - t0, 2))
        out.append(d)
        if (i + 1) % 100 == 0:
            log("  %d/%d" % (i + 1, len(tarefas)))
    return out


def resumo(rs):
    sol = [r for r in rs if r["tipo"] != "nao_sei"]; ns = [r for r in rs if r["tipo"] == "nao_sei"]
    k = sum(r["resolvido"] for r in sol); conc = [r for r in rs if r["decisao"] == "concluido"]
    res = {"n": len(rs), "n_solucionaveis": len(sol), "resolvidas": k, "resolvidas_pct": round(100.0 * k / max(1, len(sol)), 2),
           "intervalo_resolvidas_wilson95": A._wilson(k, len(sol)), "falsos_concluido": sum(r["falso_concluido"] for r in rs),
           "concluidas": len(conc), "precisao_concluidas": round(sum(1 for r in conc if not r["falso_concluido"]) / len(conc), 4) if conc else None,
           "abstencoes": sum(r["decisao"] == "abstem" for r in rs), "abstencao_fora_do_escopo": "%d/%d" % (sum(r["decisao"] == "abstem" for r in ns), len(ns)),
           "conserto_alternativo_fora_do_escopo": sum(r.get("conserto_alternativo", False) for r in ns),
           "guloso_resolvidas_pct": round(100.0 * sum(r["guloso_resolvido"] for r in sol) / max(1, len(sol)), 2),
           "patches_invalidos_pct": round(100.0 * (1 - sum(r["patches_validos"] for r in rs) / max(1, sum(r["n_propostas"] for r in rs))), 2),
           "tentativas_media": round(sum(r["n_propostas"] for r in rs) / max(1, len(rs)), 1),
           "segundos_por_tarefa": round(sum(r["segundos"] for r in rs) / max(1, len(rs)), 2)}
    pc = {}
    for c in P.CONSTRUCOES:
        s = [r for r in sol if c in r["construcoes"]]
        if s:
            pc[c] = {"n": len(s), "resolvidas": sum(r["resolvido"] for r in s), "falsos_concluido": sum(r["falso_concluido"] for r in s)}
    res["por_construcao"] = pc
    fams = {}
    for r in sol:
        f = fams.setdefault(r["familia"], [0, 0]); f[0] += 1; f[1] += r["resolvido"]
    res["familias"] = len(fams)
    res["familias_com_alguma_resolvida"] = sum(1 for v in fams.values() if v[1])
    return res


# ------------------------------------------------------------------ agente (runtime + workers): avaliação com o oráculo DEPOIS da decisão
def oraculo(t, src):
    todos = t["visivel"] + t["oculto"]
    out = SB.executar([src], t["nome"], [c[0] for c in todos])[0]
    return out is not None and all(o == c[1] for o, c in zip(out, todos))


def avaliar_agente(tarefas, sistema, priorizar, dir_estado=None, log=print, orcamento=None):
    from . import agente_runtime as R
    orc = R.ORCAMENTO if orcamento is None else orcamento
    out = []
    for i, t in enumerate(tarefas):
        d = R.resolver(t, sistema, priorizar, dir_estado, orcamento=orc)
        ok = oraculo(t, d["fonte"]) if d["decisao"] != "abstem" else False
        sol = t["tipo"] != "nao_sei"
        out.append({"id": t["id"], "tipo": t["tipo"], "familia": t["familia"], "construcoes": t["construcoes"], "decisao": d["decisao"],
                    "motivo": d["motivo"], "origem": d.get("origem"), "oraculo_ok": ok, "tentativas": d["tentativas"], "invalidos": d["invalidos"],
                    "resolvido": sol and d["decisao"] == "verificada" and ok,
                    "falso_concluido": d["decisao"] == "verificada" and not ok,
                    "visiveis_e_oraculo_ok": d["decisao"] != "abstem" and ok and sol,
                    "alvo_ambiguo": t.get("alvo_ambiguo", False), "segundos": d["segundos"]})
        if (i + 1) % 100 == 0:
            log("  %d/%d" % (i + 1, len(tarefas)))
    return out


def resumo_agente(rs):
    sol = [r for r in rs if r["tipo"] != "nao_sei"]; ns = [r for r in rs if r["tipo"] == "nao_sei"]
    ver = [r for r in rs if r["decisao"] == "verificada"]; vis = [r for r in rs if r["decisao"] != "abstem"]
    k = sum(r["resolvido"] for r in sol)
    tent = sum(r["tentativas"] for r in rs)
    return {"n": len(rs), "n_solucionaveis": len(sol), "resolvidas": k, "resolvidas_pct": round(100.0 * k / max(1, len(sol)), 2),
            "intervalo_resolvidas_wilson95": A._wilson(k, len(sol)),
            "verificadas": len(ver), "cobertura": round(len(ver) / max(1, len(rs)), 4), "falsos_concluido": sum(r["falso_concluido"] for r in rs),
            "precisao_verificadas": round(sum(not r["falso_concluido"] for r in ver) / len(ver), 4) if ver else None,
            "so_visiveis_passaram": len(vis), "so_visiveis_corretos": sum(r["oraculo_ok"] for r in vis),
            "se_visiveis_bastassem": {"resolvidas": sum(r["visiveis_e_oraculo_ok"] for r in sol), "falsos": sum(1 for r in vis if not r["oraculo_ok"])},
            "retidas_por_ambiguidade": sum(r["motivo"] == "ambigua" for r in rs), "retidas_por_erro_novo": sum(r["motivo"] == "erro_novo_na_fronteira" for r in rs),
            "abstencao_fora_do_escopo": "%d/%d" % (sum(r["decisao"] != "verificada" for r in ns), len(ns)),
            "patches_invalidos_pct": round(100.0 * sum(r["invalidos"] for r in rs) / max(1, tent), 2), "tentativas_media": round(tent / max(1, len(rs)), 2),
            "origem_das_verificadas": {o: sum(1 for r in ver if r["origem"] == o) for o in sorted({r["origem"] for r in ver if r["origem"]})},
            "segundos_por_tarefa": round(sum(r["segundos"] for r in rs) / max(1, len(rs)), 2)}

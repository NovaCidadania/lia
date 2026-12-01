"""E10: runtime determinístico para INTERPRETAÇÕES por cláusula (docs/avaliacao/E10.md §2 e §5).

Fluxo por tarefa (orçamento de 5 tentativas):
  contexto → sítios tipados → divisão em cláusulas →
  [propor(visão) → validar interpretação → compor (estado/ação) → plano → pré/pós-condições → visíveis + subobjetivos] × orçamento →
  verificar → decidir
  * interpretação ou plano inválido: rejeitado sem efeito, consome uma tentativa;
  * composição com ação ≠ editar (pedir esclarecimento / abster) encerra a tarefa com esse estado;
  * só o runtime declara `verificada`: passa nos visíveis, nenhum erro novo na fronteira e nenhum rival (pool do E9 ∪ vizinhos do plano)
    que passe nos visíveis discorda na fronteira. Testes ocultos nunca entram aqui.
Sistemas sem interpretação (busca, aleatório) propõem itens {"plano": ...}."""
import json, os, time

from . import e9_runtime as RT9, e9_tarefas as T9, e10_tarefas as T

VERSAO = "lia-e10-runtime/1"
VERSAO_ESTADO = "lia-e10-estado/1"
ORCAMENTO = 5


class Tabela(RT9.Tabela):
    """a tabela do E9 (pool fixo + cache) com verificação estendida aos vizinhos do plano escolhido"""
    def vizinhos(self, plano):
        eds = plano["edicoes"]
        out = []
        if len(eds) >= 2:
            for i in range(len(eds)):
                out.append({"decisao": "editar", "edicoes": eds[:i] + eds[i + 1:]})
        for i, e in enumerate(eds):
            s = self.sts[e["sitio"]]
            for v in T.VALORES:
                if T.CLASSE_VALOR[v] == s["classe"] and v not in (s["atual"], e["valor"]):
                    out.append({"decisao": "editar", "edicoes": eds[:i] + [{"sitio": e["sitio"], "valor": v}] + eds[i + 1:]})
        return out

    def verificar(self, plano):
        e = self.de(plano)
        o_esc, o_orig, nv = e["saidas"], self.d["original"], self.nv
        erros = [i for i in range(nv, len(self.casos)) if o_esc[i].startswith("erro") and o_orig is not None and not o_orig[i].startswith("erro")]
        if erros:
            return False, {"motivo": "erro_novo_na_fronteira", "erros_novos": len(erros)}
        viz = self.vizinhos(plano)
        self.executar(viz)
        k = T9.chave_plano(plano)
        chaves = set(self.d["pool"]) | {T9.chave_plano(p) for p in viz}
        rivais = sum(1 for kk in chaves if kk != k and self.passa_visiveis(self.d["planos"][kk]) and self.d["planos"][kk]["saidas"][nv:] != o_esc[nv:])
        ev = {"pool": len(self.d["pool"]), "vizinhos": len(viz), "rivais_que_discordam": rivais, "entradas_fronteira": len(self.casos) - nv}
        return (False, dict(ev, motivo="ambigua")) if rivais else (True, dict(ev, motivo="ok"))


def _h(x):
    return RT9._h(x)


def validar_estado(e):
    chaves = {"versao", "tarefa", "hash_tarefa", "hash_sitios", "clausulas", "rel_original", "tentativas", "decisao", "estado", "motivo", "hash"}
    if not isinstance(e, dict) or set(e) != chaves or e["versao"] != VERSAO_ESTADO:
        return False
    campos = {"tipo", "interpretacao", "composicao", "plano", "valido", "motivo", "rel", "passa", "subobjetivos"}
    if not isinstance(e["tentativas"], list) or any(set(x) != campos for x in e["tentativas"]):
        return False
    return e["hash"] == _h({k: v for k, v in e.items() if k != "hash"})


def visao(ctx, sts, cls, cons, est):
    """o que o sistema recebe: instrução, cláusulas e conectores (divisão do runtime), código, sítios, relações dos visíveis e tentativas"""
    return {"instrucao": ctx["instrucao"], "clausulas": cls, "conectores": cons, "nome": ctx["nome"], "params": ctx["params"], "fonte": ctx["fonte"],
            "sitios": sts, "rel_original": est["rel_original"],
            "tentativas": [{"plano": x["plano"] or {}, "valido": x["valido"], "rel": x["rel"]} for x in est["tentativas"]]}


def visao_inicial(t, dir_cache=None):
    ctx = RT9.contexto(t); sts = T9.sitios(ctx["fonte"]); tab = Tabela(ctx, sts, dir_cache)
    cls, cons = T.dividir(ctx["instrucao"])
    return visao(ctx, sts, cls, cons, {"rel_original": RT9._rel_original(tab, ctx), "tentativas": []})


def _avaliar_item(item, n_cls, sts):
    """-> (chave, interpretação|None, composição|None, plano|None, motivo_invalido|None)"""
    if not isinstance(item, dict):
        return "malformado:" + repr(item)[:200], None, None, None, "esquema"
    if "plano" in item:
        p = item["plano"]
        try:
            return "plano:" + T9.chave_plano(p), None, None, p, None
        except (KeyError, TypeError, AttributeError):
            return "malformado:" + repr(p)[:200], None, None, None, "esquema"
    it = item.get("interpretacao")
    ok, mot = T.validar_interpretacao(it, n_cls, sts)
    if not ok:
        return "invalida:" + json.dumps(it, sort_keys=True, default=str)[:2000], it, None, None, mot
    comp = T.compor(it, sts)
    if comp["acao"] != "editar":
        return "decisao:" + comp["estado"], it, comp, None, None
    return "plano:" + T9.chave_plano(comp["plano"]), it, comp, comp["plano"], None


def resolver(t, sistema, propor, dir_estado=None, dir_cache=None, orcamento=ORCAMENTO):
    t0 = time.time()
    ctx = RT9.contexto(t)
    sts = T9.sitios(ctx["fonte"])
    tab = Tabela(ctx, sts, dir_cache)
    cls, cons = T.dividir(ctx["instrucao"])
    est = {"versao": VERSAO_ESTADO, "tarefa": t["id"], "hash_tarefa": RT9.hash_tarefa(t), "hash_sitios": _h(sts), "clausulas": cls,
           "rel_original": RT9._rel_original(tab, ctx), "tentativas": [], "decisao": None, "estado": None, "motivo": None}
    tentados, escolhido, decisiva, primeira, propostas = set(), None, None, None, 0
    n_int_inv = n_pl_inv = 0
    tentou_editar = False
    while len(est["tentativas"]) < orcamento:
        lista = propor(visao(ctx, sts, cls, cons, est)) or []
        esc = None
        for item in lista:
            av = _avaliar_item(item, len(cls), sts)
            if av[0] not in tentados:
                esc = (item, av); break
        if esc is None:
            est["decisao"], est["estado"], est["motivo"] = "abstem", "sem_decisao", "sem_proposta"
            break
        item, (chave, it, comp, plano, mot) = esc
        tentados.add(chave); propostas += 1
        if primeira is None:
            primeira = it
        reg = {"tipo": "plano" if "plano" in item else "interpretacao", "interpretacao": it, "composicao": {k: comp[k] for k in ("estado", "acao")} if comp else None,
               "plano": plano, "valido": True, "motivo": None, "rel": [], "passa": False, "subobjetivos": []}
        if mot is not None:
            n_int_inv += 1
            est["tentativas"].append(dict(reg, valido=False, motivo="interpretacao:" + mot)); continue
        if comp is not None and comp["acao"] != "editar":
            est["tentativas"].append(reg)
            est["decisao"], est["estado"], est["motivo"] = comp["acao"], comp["estado"], "composicao"
            decisiva = it
            break
        tentou_editar = True
        ok, mp = T.validar_plano(plano, sts)
        if not ok:
            n_pl_inv += 1
            est["tentativas"].append(dict(reg, valido=False, motivo="plano:" + mp)); continue
        e = tab.de(plano)
        if e["motivo"] is not None:
            n_pl_inv += 1
            est["tentativas"].append(dict(reg, valido=False, motivo="pos:" + e["motivo"])); continue
        rel = [T9.relacao(o, c[1]) for o, c in zip(e["saidas"][:tab.nv], ctx["visivel"])]
        subs = []
        for ed in plano["edicoes"]:
            p1 = {"decisao": "editar", "edicoes": [ed]}
            e1 = tab.de(p1)
            subs.append({"edicao": ed, "motivo": e1["motivo"],
                         "rel": [T9.relacao(o, c[1]) for o, c in zip(e1["saidas"][:tab.nv], ctx["visivel"])] if e1["saidas"] else []})
        passa = all(x == "ok" for x in rel)
        est["tentativas"].append(dict(reg, rel=rel, passa=passa, subobjetivos=subs))
        if passa:
            escolhido, decisiva = plano, it
            break
    ev = {}
    if escolhido is not None:
        ok, ev = tab.verificar(escolhido)
        est["decisao"], est["estado"], est["motivo"] = ("verificada", "consistente", ev["motivo"]) if ok else ("so_visiveis", "nao_verificada", ev["motivo"])
    elif est["decisao"] is None:
        est["decisao"], est["estado"], est["motivo"] = "abstem", "sem_decisao", "orcamento_esgotado"
    est["hash"] = _h({k: v for k, v in est.items() if k != "hash"})
    assert validar_estado(est)
    if dir_estado:
        os.makedirs(dir_estado, exist_ok=True)
        cam = os.path.join(dir_estado, "%s__%s.json" % (sistema, t["id"]))
        tmp = cam + ".tmp"; json.dump(est, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, cam)
    tab.salvar()
    fonte = T9.aplicar_plano(ctx["fonte"], sts, escolhido) if escolhido else None
    return {"decisao": est["decisao"], "estado": est["estado"], "motivo": est["motivo"], "plano": escolhido, "fonte": fonte,
            "interp_primeira": primeira, "interp_decisiva": decisiva, "tentativas": len(est["tentativas"]), "interp_invalidas": n_int_inv,
            "planos_invalidos": n_pl_inv, "propostas": propostas, "tentou_editar": tentou_editar, "evidencia": ev, "hash_estado": est["hash"],
            "segundos": round(time.time() - t0, 3)}


# ------------------------------------------------------------------ medida (oráculo só DEPOIS da decisão)
def componentes(it, ouro):
    """acertos por componente da 1ª interpretação contra o ouro (por cláusula)"""
    n = len(ouro["clausulas"])
    out = {"papel": 0, "relacao": 0, "sitios": 0, "valor": 0, "n": n}
    if not isinstance(it, dict) or not isinstance(it.get("clausulas"), list) or len(it["clausulas"]) != n:
        return out
    for c, g in zip(it["clausulas"], ouro["clausulas"]):
        if not isinstance(c, dict):
            continue
        for k in ("papel", "relacao", "valor"):
            out[k] += c.get(k) == g[k]
        out["sitios"] += sorted(c.get("sitios") or []) == g["sitios"] if isinstance(c.get("sitios"), list) else 0
    return out


def _normal(it):
    if not isinstance(it, dict) or not isinstance(it.get("clausulas"), list):
        return it
    return {"versao": it.get("versao"), "clausulas": [dict(c, sitios=sorted(c["sitios"])) if isinstance(c, dict) and isinstance(c.get("sitios"), list) else c
                                                     for c in it["clausulas"]]}


def medir(t, d, interpreta):
    acao = t["acao_ouro"]
    ok = RT9.oraculo(t, d["fonte"]) if d["decisao"] == "verificada" else False
    suc = (d["decisao"] == "verificada" and ok) if acao == "editar" else (d["decisao"] == acao and d["estado"] == t["estado_ouro"])
    exata_dec = _normal(d["interp_decisiva"]) == t["interp_ouro"]
    return {"id": t["id"], "tipo": t["tipo"], "estrutura": t["estrutura"], "familia": t["familia"], "composicao": t.get("composicao"),
            "combo_reservado": t["combo_reservado"], "par": t.get("par"), "estado_ouro": t["estado_ouro"], "acao_ouro": acao,
            "decisao": d["decisao"], "estado": d["estado"], "motivo": d["motivo"], "sucesso": bool(suc),
            "sucesso_estrito": bool(suc and (exata_dec if interpreta else True)), "oraculo_ok": ok,
            "falso_concluido": d["decisao"] == "verificada" and (acao != "editar" or not ok),
            "interp_exata": _normal(d["interp_primeira"]) == t["interp_ouro"], "interp_decisiva_exata": exata_dec,
            "componentes": componentes(d["interp_primeira"], t["interp_ouro"]), "tentou_editar": d["tentou_editar"],
            "tentativas": d["tentativas"], "interp_invalidas": d["interp_invalidas"], "planos_invalidos": d["planos_invalidos"],
            "propostas": d["propostas"], "plano": d["plano"], "segundos": d["segundos"]}


def avaliar(ts, sistema, propor, interpreta, dir_estado=None, dir_cache=None, orcamento=ORCAMENTO, log=lambda *_: None):
    out = []
    for i, t in enumerate(ts):
        d = resolver(t, sistema, propor, dir_estado, dir_cache, orcamento)
        out.append(medir(t, d, interpreta))
        if (i + 1) % 100 == 0:
            log("  %d/%d" % (i + 1, len(ts)))
    return out

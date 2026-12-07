"""E15 §4: geração de tarefas de reparo (repositórios reais e funções isoladas) com tabela de candidatos e determinação.

Visão do RUNTIME (CAMPOS_RUNTIME): pedido, contrato visível, D, trecho, candidatos e a tabela VISÍVEL (compila / testes visíveis /
mensagens). Campos do AVALIADOR (nunca entram em treino de validação/dev/teste, recompensa ou seleção): correção, resultado oculto."""
import ast, hashlib, json, os, random

from . import e15_funcoes as FN, e15_lexer as X

VERSAO = "lia-e15-tarefas/1"
JANELA = 30
MIN_CANDIDATOS = 4
CAMPOS_RUNTIME = ("id", "fonte", "particao", "cluster", "linguagem", "caminho", "pedido", "contrato", "d", "janela", "candidatos", "tabela", "d_res")
LIA_TREINO = ["sessiond/arvore.c", "projeto/processo.c", "projeto/praticas.c", "projeto/arquivos.c", "sessiond/agente.c", "sessiond/coding.c",
              "sessiond/intencao_arquivos.c", "sessiond/roteador.c"]
LIA_VALIDACAO = ["sessiond/apresentacao.c", "sessiond/sintese_web.c", "web/pesquisa.c"]


def visao_runtime(t):
    return {k: t[k] for k in CAMPOS_RUNTIME}


def hash_lista(ts):
    h = hashlib.sha256()
    for t in ts:
        h.update(json.dumps(t, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()


def _cand_publico(e):
    return {"chave": X.chave(e), "pos": e["pos"], "fim": e["fim"], "original": e["original"], "novo": e["novo"], "classe": e["classe"],
            "linha": e["linha"]}


def janela_para(r, linha, n_linhas):
    ini = linha - r.randint(0, JANELA - 1)
    ini = max(1, min(ini, max(1, n_linhas - JANELA + 1)))
    return [ini, min(n_linhas, ini + JANELA - 1)]


# ------------------------------------------------------------------ funções isoladas (MBPP / HumanEval)
def _args_asserts(test_list, entry):
    out = []
    for t in test_list:
        try:
            m = ast.parse(t)
        except SyntaxError:
            continue
        for n in ast.walk(m):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == entry:
                try:
                    out.append(tuple(ast.literal_eval(a) for a in n.args))
                except Exception:  # noqa: BLE001
                    pass
                break
    return out


def _entry_mbpp(m):
    for t in m["test_list"]:
        try:
            for n in ast.walk(ast.parse(t)):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                    return n.func.id
        except SyntaxError:
            pass
    return None


def preparar_problema(p, kind, r):
    """código canônico, entry, setup, testes visíveis, testes ocultos, região editável; None se inviável"""
    if kind == "mbpp":
        entry = _entry_mbpp(p)
        if not entry:
            return None, "sem_entry"
        codigo = p["code"].replace("\r\n", "\n")
        setup = p.get("test_setup_code") or ""
        vis = list(p["test_list"])
        args = _args_asserts(vis, entry)
        pedido = p["text"]
        regiao = [1, len(codigo.splitlines())]
        extras = list(p.get("challenge_test_list") or [])
    else:
        entry = p["entry_point"]
        codigo = p["prompt"] + p["canonical_solution"]
        setup = ""
        ouro = FN.contrato_ouro_he(p)
        if not ouro:
            return None, "sem_exemplos_no_docstring"
        args = [ast.literal_eval(a) for a, _ in ouro]
        vis = [FN.teste_igual(entry, ast.literal_eval(a), o) for a, o in ouro]
        pedido = FN.docstring_he(p)
        regiao = [len(p["prompt"].splitlines()) + 1, len(codigo.splitlines())]
        extras = [p["test"] + "\ncheck(%s)" % entry]
    sc = FN.saidas_canonicas(codigo, entry, FN.variantes(args, r), setup) if args else {}
    dif = [FN.teste_igual(entry, ast.literal_eval(a), o) for a, o in list(sc.items())[:40]]
    if kind == "mbpp" and len(dif) < 5:
        return None, "oculto_fraco"
    ocu = extras + dif
    ok = FN.executar([codigo], vis + ocu, setup)[0]
    if not all(o for o, _ in ok):
        return None, "canonica_falha"
    return {"entry": entry, "codigo": codigo, "setup": setup, "vis": vis, "ocu": ocu, "pedido": pedido, "regiao": regiao}, None


def gerar_funcao(p, kind, part, r, n_max=2):
    pid = str(p["task_id"])
    prep, mot = preparar_problema(p, kind, r)
    if not prep:
        return [], [mot]
    codigo = prep["codigo"]
    sitios = X.edicoes(codigo, "py", prep["regiao"])
    r.shuffle(sitios)
    tarefas, motivos, usados = [], [], set()
    for e in sitios:
        if len(tarefas) >= n_max:
            break
        if e["pos"] in usados:
            continue
        d = X.aplicar(codigo, e)
        cands = X.edicoes(d, "py", prep["regiao"])
        inv = X.chave(X.inversa(d, e))
        if not any(X.chave(c) == inv for c in cands):
            motivos.append("inversa_fora"); continue
        if len(cands) < MIN_CANDIDATOS:
            motivos.append("trivial"); continue
        progs = [d] + [X.aplicar(d, c) for c in cands]
        res = FN.executar(progs, prep["vis"] + prep["ocu"], prep["setup"])
        nv = len(prep["vis"])
        d_vis = res[0][:nv]
        if all(o for o, _ in d_vis):
            motivos.append("d_passa_visiveis"); continue
        tab, oculto = {}, {}
        for c, rr in zip(cands, res[1:]):
            k = X.chave(c)
            vis = rr[:nv]
            comp = not (vis and vis[0][1].startswith("compilacao"))
            tab[k] = {"compila": comp, "vis": [o for o, _ in vis], "msgs": [m for _, m in vis]}
            oculto[k] = all(o for o, _ in rr[nv:]) if all(o for o, _ in vis) else None
        if any(oculto[k] is False for k in oculto):
            motivos.append("subdeterminada"); continue
        if not (all(tab[inv]["vis"]) and oculto[inv]):
            motivos.append("correcao_falha"); continue
        usados.add(e["pos"])
        tid = "%s|%s|%d" % (kind, pid, e["pos"])
        tarefas.append({
            "id": tid, "fonte": kind, "particao": part, "cluster": "%s|%s" % (kind, pid), "linguagem": "py", "caminho": "%s_%s.py" % (kind, pid.replace("/", "_")),
            "pedido": prep["pedido"], "contrato": {"testes": prep["vis"]}, "d": d, "janela": prep["regiao"],
            "candidatos": [_cand_publico(c) for c in cands], "tabela": tab,
            "d_res": {"compila": True, "vis": [o for o, _ in d_vis], "msgs": [m for _, m in d_vis]},
            # avaliador
            "correcao": inv, "oculto": oculto, "original": codigo, "mutacao": _cand_publico(e), "entry": prep["entry"],
            "n_ocultos": len(prep["ocu"]), "segundos_execucao": None})
    return tarefas, motivos


# ------------------------------------------------------------------ repositórios
def _visiveis(repo, base_ok, unidades):
    from . import e15_repos as R
    if repo == "lia":
        return sorted(t for t in base_ok if t.split("::")[0] in unidades)
    if repo == "mk":
        return sorted(t for t in base_ok if ".".join(t.split("(")[0].split(".")[:-1]) in unidades)
    return sorted(t for t in base_ok if t.split("::")[0] in unidades)


def gerar_repo(repo, part, rel, r, n, base_ok, com_tabela=True):
    """uma tentativa: mutação sorteada em `rel`; devolve (tarefa|None, motivo)"""
    from . import e15_repos as R
    d0 = R.worktree(repo, n)
    L = R.REPOS[repo]["lang"]
    orig = open(os.path.join(d0, rel), encoding="utf8").read()
    eds = X.edicoes(orig, L)
    if not eds:
        return None, "sem_sitios"
    e = r.choice(eds)
    d = X.aplicar(orig, e)
    suites = R.suites_de(repo, rel)
    res_d = R.executar(repo, n, rel, d, suites)
    if not res_d["compila"]:
        return None, "d_nao_compila"
    escopo = [t for t in base_ok if (repo != "lia" or t.split("::")[0] in suites)]
    falham = [t for t in escopo if not res_d["testes"].get(t, False)]
    if not falham:
        return None, "mutante_vivo"
    unidades = R.arquivos_teste_de(repo, falham)
    V = _visiveis(repo, base_ok, unidades)
    n_lin = len(d.splitlines())
    jan = janela_para(r, e["linha"], n_lin)
    cands = X.edicoes(d, L, jan)
    inv = X.chave(X.inversa(d, e))
    if not any(X.chave(c) == inv for c in cands):
        return None, "inversa_fora"
    if len(cands) < MIN_CANDIDATOS:
        return None, "trivial"
    nomes = [t.split("::", 1)[-1] for t in falham[:2]]
    msgs = [res_d["msgs"].get(t, "") for t in falham[:2]]
    pedido = "\n".join("O teste «%s» falha: %s" % (a, m) if m and m != a else "O teste «%s» falha." % a for a, m in zip(nomes, msgs))
    pedido += "\nArquivo pertinente: %s" % rel
    t = {"id": "%s|%s|%d|%s" % (repo, rel, e["pos"], e["novo"]), "fonte": repo, "particao": part, "cluster": "%s|%s" % (repo, rel), "linguagem": L,
         "caminho": rel, "pedido": pedido, "contrato": {"testes": V, "unidades": unidades}, "d": d, "janela": jan,
         "candidatos": [_cand_publico(c) for c in cands], "tabela": None,
         "d_res": {"compila": True, "vis": [res_d["testes"].get(x, False) for x in V], "msgs": [res_d["msgs"].get(x, "") for x in V]},
         "correcao": inv, "oculto": None, "original_sha": R.h(orig), "mutacao": _cand_publico(e), "segundos_execucao": [res_d["segundos"]]}
    if not com_tabela:
        return t, None
    return completar_tabela(repo, t, n, base_ok)


def completar_tabela(repo, t, n, base_ok):
    """executa cada candidato no conjunto visível; quem passa em todos os visíveis roda a suíte completa (oculto)"""
    from . import e15_repos as R
    rel, d, V, un = t["caminho"], t["d"], t["contrato"]["testes"], t["contrato"]["unidades"]
    suites_vis = un if repo == "lia" else ["*"]
    arqs_vis = un if repo in ("le", "sweduc") else None
    tab, oculto, segs = {}, {}, list(t["segundos_execucao"] or [])
    for c in t["candidatos"]:
        novo = X.aplicar(d, c)
        res = R.filtrar_visiveis(repo, R.executar(repo, n, rel, novo, suites_vis, arqs_vis), un)
        segs.append(res["segundos"])
        vis = [bool(res["testes"].get(x, False)) and res["compila"] for x in V]
        tab[c["chave"]] = {"compila": res["compila"], "vis": vis,
                           "msgs": [("" if v else (res["msgs"].get(x) or res.get("erro") or "")) for x, v in zip(V, vis)]}
        if all(vis):
            full = R.executar(repo, n, rel, novo, R.suites_de(repo, rel))
            segs.append(full["segundos"])
            escopo = [x for x in base_ok if (repo != "lia" or x.split("::")[0] in R.suites_de(repo, rel))]
            oculto[c["chave"]] = full["compila"] and all(full["testes"].get(x, False) for x in escopo)
        else:
            oculto[c["chave"]] = None
    t["tabela"], t["oculto"], t["segundos_execucao"] = tab, oculto, segs
    if any(v is False for v in oculto.values()):
        return None, "subdeterminada"
    if not (all(tab[t["correcao"]]["vis"]) and oculto[t["correcao"]]):
        return None, "correcao_falha"
    return t, None

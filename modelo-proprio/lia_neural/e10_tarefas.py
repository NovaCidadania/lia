"""E10: tarefas de interpretação e composição de restrições por cláusula. Ver docs/avaliacao/E10.md.

Define:
  * partições do E10 (região "treino" do E5 ∩ "treino" do E9, redividida com o sal "e10|");
  * o contrato de interpretação (`lia-e10-interpretacao/1`), sua validação e a COMPOSIÇÃO determinística (estado e ação);
  * a gramática (molduras do E8 com combinações reservadas por grupo, cláusulas pelo valor atual, preservação, fora do escopo,
    conectores por relação) e o gerador de tarefas (tipos de até 2 cláusulas; estruturas de 3 cláusulas só no dev_ood/teste_ood);
  * checagens de vazamento. A auditoria independente dos rótulos está em e10_auditoria."""
import ast, hashlib, inspect, itertools, json, random, re, sys

from . import e4_sandbox as SB, e5_programas as P, e6_contrafactual as X, e8_intencao as I, e9_tarefas as T9

VERSAO = "lia-e10-tarefas/1"
VERSAO_INTERP = "lia-e10-interpretacao/1"

# ------------------------------------------------------------------ partições
PARTES10 = (("treino", 64), ("dev", 12), ("dev_ood", 12), ("teste", 12))
GRUPO_TEXTO = {"treino": "treino", "dev": "dev", "dev_ood": "dev", "teste": "teste"}


def parte10(chave):
    x, acc = P._h("e10|" + chave, 100), 0
    for nome, p in PARTES10:
        acc += p
        if x < acc:
            return nome
    return PARTES10[-1][0]


def regiao(chave):
    """só a região que é treino no E5 E treino no E9"""
    return P.particao(chave) == "treino" and T9.parte9(chave) == "treino"


_GRAMATICA = None


def palavras_da_gramatica():
    global _GRAMATICA
    if _GRAMATICA is None:
        out = set()
        for mod in (I, T9, sys.modules[__name__]):
            for n in ast.walk(ast.parse(inspect.getsource(mod))):
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    out |= set(re.findall(r"[a-zà-ú]+", n.value.lower()))
        _GRAMATICA = out
    return _GRAMATICA


def nome_ok(n, part):
    return (n not in T9._RESERVADOS and n not in palavras_da_gramatica() and regiao("nome|" + n) and parte10("nome|" + n) == part)


def pseudo10(r, part, evitar=()):
    while True:
        n = "".join(r.choice(P.CONSOANTES) + r.choice(P.VOGAIS) for _ in range(2 if r.random() < 0.8 else 3))
        if n not in evitar and nome_ok(n, part):
            return n


def programa(r, part):
    """programa da gramática do E5, família da região e da partição do E10, renomeado; -> (p, entradas[30], saídas da referência)"""
    for _ in range(20000):
        p = P.Prog(r, "treino").gerar()
        if not regiao("familia|" + p["familia"]) or parte10("familia|" + p["familia"]) != part:
            continue
        if not 4 <= len(p["fonte"].splitlines()) <= 16 or SB.inseguro(p["fonte"]):
            continue
        ids = T9.identificadores(p["fonte"])
        mapa = {}
        for n in ids:
            mapa[n] = pseudo10(r, part, set(mapa.values()) | set(ids))
        src = T9.renomear(p["fonte"], mapa)
        if SB.inseguro(src):
            continue
        p = dict(p, fonte=src, nome=mapa[p["nome"]], params=[mapa[x] for x in p["params"]])
        ents, vistos = [], set()
        for _ in range(120):
            a = P.entrada(p["sig"], r); k = json.dumps(a)
            if k not in vistos:
                vistos.add(k); ents.append(a)
            if len(ents) == 30:
                break
        ref = [P.executar(p["fonte"], p["nome"], a) for a in ents]
        if len(ents) == 30 and not X._ruim(ref):
            return p, ents, ref
    raise RuntimeError("programa %s" % part)


# ------------------------------------------------------------------ valores, sítios e plano (até 3 edições)
VALORES = T9.VALORES
CLASSE_VALOR = T9.CLASSE_VALOR
PAPEIS = ("editar", "preservar", "fora")
RELACOES = ("inicio", "acumula", "sequencia", "substitui", "alternativa")
ESTADOS = ("consistente", "contraditorio", "ambiguo", "insuficiente", "fora_escopo", "sem_mudanca", "excesso")
ACAO = {"consistente": "editar", "contraditorio": "abster", "ambiguo": "pedir_esclarecimento", "insuficiente": "pedir_esclarecimento",
        "fora_escopo": "abster", "sem_mudanca": "abster", "excesso": "abster"}
MAX_EDICOES = 3


def validar_plano(plano, sts):
    if not isinstance(plano, dict) or set(plano) != {"decisao", "edicoes"} or plano["decisao"] != "editar" or not isinstance(plano["edicoes"], list):
        return False, "esquema"
    eds = plano["edicoes"]
    if not 1 <= len(eds) <= MAX_EDICOES:
        return False, "numero_de_edicoes"
    vistos = set()
    for e in eds:
        if not isinstance(e, dict) or set(e) != {"sitio", "valor"} or not isinstance(e["sitio"], int) or e["valor"] not in VALORES:
            return False, "esquema"
        if not 0 <= e["sitio"] < len(sts):
            return False, "sitio_inexistente"
        s = sts[e["sitio"]]
        if CLASSE_VALOR[e["valor"]] != s["classe"]:
            return False, "classe_incompativel"
        if e["valor"] == s["atual"]:
            return False, "nao_muda"
        if e["sitio"] in vistos:
            return False, "sitio_repetido"
        vistos.add(e["sitio"])
    return True, None


def validar_interpretacao(it, n_clausulas, sts):
    """pré-condições do contrato -> (True, None) ou (False, motivo)"""
    if not isinstance(it, dict) or set(it) != {"versao", "clausulas"} or it["versao"] != VERSAO_INTERP or not isinstance(it["clausulas"], list):
        return False, "esquema"
    if len(it["clausulas"]) != n_clausulas:
        return False, "numero_de_clausulas"
    for j, c in enumerate(it["clausulas"]):
        if not isinstance(c, dict) or set(c) != {"papel", "relacao", "sitios", "valor"}:
            return False, "esquema"
        if c["papel"] not in PAPEIS or c["relacao"] not in RELACOES:
            return False, "esquema"
        if (c["relacao"] == "inicio") != (j == 0):
            return False, "relacao_fora_de_posicao"
        if not isinstance(c["sitios"], list) or any(not isinstance(s, int) or isinstance(s, bool) for s in c["sitios"]):
            return False, "esquema"
        if len(set(c["sitios"])) != len(c["sitios"]) or any(not 0 <= s < len(sts) for s in c["sitios"]):
            return False, "sitio_inexistente"
        if c["papel"] == "editar":
            if c["valor"] not in VALORES:
                return False, "valor"
            if any(CLASSE_VALOR[c["valor"]] != sts[s]["classe"] for s in c["sitios"]):
                return False, "classe_incompativel"
        elif c["valor"] is not None:
            return False, "valor_sem_editar"
        if c["papel"] == "fora" and c["sitios"]:
            return False, "fora_com_sitios"
    return True, None


def compor(it, sts):
    """composição determinística (E10.md §2) de uma interpretação JÁ validada -> {estado, acao, plano, restricoes}"""
    cls = it["clausulas"]
    fim = lambda e, plano=None, rs=None: {"estado": e, "acao": ACAO[e], "plano": plano, "restricoes": rs or {}}  # noqa: E731
    if any(c["papel"] == "fora" for c in cls):
        return fim("fora_escopo")
    if any(c["relacao"] == "alternativa" for c in cls):
        return fim("ambiguo")
    for c in cls:
        if len(c["sitios"]) == 0:
            return fim("insuficiente")
        if len(c["sitios"]) > 1:
            return fim("ambiguo")
    rs = {}                                   # sítio -> (valor, índice da cláusula)
    for j, c in enumerate(cls):
        s = c["sitios"][0]
        v = c["valor"] if c["papel"] == "editar" else sts[s]["atual"]
        if c["relacao"] == "substitui":
            rs = {k: x for k, x in rs.items() if x[1] != j - 1}
            if s in rs and rs[s][0] != v:
                return fim("contraditorio", rs=rs)
            rs[s] = (v, j)
        elif c["relacao"] == "sequencia" and cls[j - 1]["sitios"] == [s]:
            rs[s] = (v, j)
        else:
            if s in rs and rs[s][0] != v:
                return fim("contraditorio", rs=rs)
            rs[s] = (v, j)
    eds = sorted((s, v) for s, (v, _) in rs.items() if v != sts[s]["atual"])
    if not eds:
        return fim("sem_mudanca", rs=rs)
    if len(eds) > MAX_EDICOES:
        return fim("excesso", rs=rs)
    return fim("consistente", {"decisao": "editar", "edicoes": [{"sitio": s, "valor": v} for s, v in eds]}, rs)


def referidos(ref, sts):
    """sítios do código que a referência de uma cláusula descreve"""
    if ref is None:
        return []
    if ref["modo"] == "operandos":
        alvo = set(ref["operandos"])
        return [s["i"] for s in sts if s["classe"] == ref["classe"] and {x for x in (s["esq"], s["dir"]) if x is not None} == alvo]
    return [s["i"] for s in sts if s["classe"] == ref["classe"] and s["atual"] == ref["atual"]]


# ------------------------------------------------------------------ gramática
COMBOS10 = {"dev": {("menor_igual", "neg"), ("maior", "inv"), ("diferente", "cond"), ("igual", "negcond"), ("subtrair", "neg"), ("minimo", "dir")},
            "teste": {("maior_igual", "neg"), ("menor", "inv"), ("igual", "cond"), ("diferente", "negcond"), ("multiplicar", "dir"), ("maximo", "lim")}}


def grupo_combo(op, mold):
    return "dev" if (op, mold) in COMBOS10["dev"] else "teste" if (op, mold) in COMBOS10["teste"] else "treino"


def molduras(op, grupo):
    return [m for m in I.MOLDURAS[I.CLASSE[op]] if grupo_combo(op, m) in ("treino", grupo)]


def cobertura():
    erros = []
    for op in I.OPS:
        if not molduras(op, "treino"):
            erros.append("operação %s sem combinação no treino" % op)
    for cl, ms in I.MOLDURAS.items():
        for m in ms:
            if not [op for op in I.OPS if I.CLASSE[op] == cl and grupo_combo(op, m) == "treino"]:
                erros.append("moldura %s/%s sem combinação no treino" % (cl, m))
    return erros


NOME_OP = {"menor": "menor que", "menor_igual": "menor ou igual", "maior": "maior que", "maior_igual": "maior ou igual", "igual": "igual a",
           "diferente": "diferente de", "somar": "soma", "subtrair": "subtração", "multiplicar": "multiplicação", "minimo": "mínimo", "maximo": "máximo"}
FRASES_ATUAL = {"cmp": ("troque a comparação {A} por {B}", "na comparação, use {B} no lugar de {A}"),
                "arit": ("troque a {A} por {B}", "use {B} no lugar da {A}"),
                "minmax": ("troque o {A} pelo {B}", "use o {B} no lugar do {A}"),
                "const": ("troque o número {A} por {B}", "use {B} no lugar do número {A}")}


def _nome_valor(v):
    return v[1:] if v.startswith("k") else NOME_OP[v]


def frase_atual(r, classe, atual, novo):
    return r.choice(FRASES_ATUAL[classe]).format(A=_nome_valor(atual), B=_nome_valor(novo))


ABERTURAS10 = {"treino": ("Em {f}, {c}.", "Ajuste {f}: {c}.", "Na função {f}, {c}.", "Revise {f}. {C}.", "{C}, na função {f}.", "Por favor, em {f}, {c}.",
                          "Quero que, em {f}, {c}."),
               "dev": ("Ajuste a função {f}: {c}.", "Por favor, revise {f}: {c}."),
               "teste": ("Na função {f}: {c}.", "Quero que, na função {f}, {c}.")}
CONECTORES10 = {"acumula": (" e também ", ". Além disso, ", ". Também "),
                "sequencia": (", e depois ", ". Em seguida, ", ". Depois disso, "),
                "substitui": (". Na verdade, em vez disso, ", ". Corrigindo o que pedi: ", ". Pensando melhor, "),
                "alternativa": (" ou então ", ". Ou, se preferir, ", ", ou talvez ")}
_TODOS_CONECTORES = sorted({c for v in CONECTORES10.values() for c in v}, key=len, reverse=True)
_CONECTOR_RE = re.compile("(" + "|".join(re.escape(c) for c in _TODOS_CONECTORES) + ")")


def dividir(instr):
    """divisão determinística do runtime -> (cláusulas, conectores entre elas)"""
    partes = _CONECTOR_RE.split(instr)
    return partes[0::2], partes[1::2]


def montar(abertura, f, textos, conectores):
    c = textos[0]
    for con, x in zip(conectores, textos[1:]):
        c += con + x
    w = re.findall(r"\w+", c)[0]
    return abertura.format(f=f, c=c, C=c[0].upper() + c[1:] if w.lower() in palavras_da_gramatica() else c)


# ------------------------------------------------------------------ cláusulas
def _operandos_ok(s):
    if s["sob_not"]:
        return False
    if s["classe"] == "const":
        return bool(s["esq"]) and I._ID.match(s["esq"]) is not None
    return bool(s["esq"]) and bool(s["dir"]) and s["esq"] != s["dir"] and I._ID.match(s["esq"]) and I._ID.match(s["dir"])


def cl_editar(r, g, sts, s, valor, modo):
    """cláusula literal que impõe `valor` ao sítio s (do código atual) -> dict ou None"""
    if modo == "operandos":
        if not _operandos_ok(s):
            return None
        if s["classe"] == "const":
            it = {"operacao": "usar_constante", "operandos": [s["esq"]], "limite": int(valor[1:])}
        else:
            it = {"operacao": valor, "operandos": [s["esq"], s["dir"]], "limite": None}
        ms = molduras(it["operacao"], g)
        if not ms:
            return None
        mold = r.choice(ms)
        errado = None
        if s["classe"] == "const":
            errado = s["atual"][1:] if s["atual"] != valor else str(r.choice([k for k in range(11) if "k%d" % k != valor]))
        txt, _ = I.frase(r, it, mold, errado)
        ref = {"modo": "operandos", "classe": s["classe"], "operandos": sorted(set(it["operandos"]))}
        comb = grupo_combo(it["operacao"], mold)
    else:
        if s["atual"] == valor:
            return None
        txt = frase_atual(r, s["classe"], s["atual"], valor)
        ref = {"modo": "atual", "classe": s["classe"], "atual": s["atual"]}
        mold, comb = "atual", "treino"
    return {"texto": txt, "papel": "editar", "ref": ref, "valor": valor, "sitios": referidos(ref, sts), "moldura": mold, "combo": comb}


def cl_preservar(r, sts, s):
    if not _operandos_ok(s):
        return None
    txt = r.choice(T9.PRESERVAR[s["classe"]]).format(a=s["esq"], b=s["dir"])
    ref = {"modo": "operandos", "classe": s["classe"], "operandos": sorted({x for x in (s["esq"], s["dir"]) if x is not None})}
    return {"texto": txt, "papel": "preservar", "ref": ref, "valor": None, "sitios": referidos(ref, sts), "moldura": "preservar", "combo": "treino"}


def cl_desconhecido(r, part, g, sts, s, valor, fonte):
    """nome inexistente no código (operandos) ou valor atual inexistente na classe -> referência vazia"""
    ausentes = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and not any(x["classe"] == s["classe"] and x["atual"] == v for x in sts)]
    if r.random() < 0.3 and ausentes:
        b = r.choice(ausentes)
        novos = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v != b]
        c = cl_editar(r, g, sts, dict(s, atual=b), r.choice(novos), "atual")
    else:
        if not _operandos_ok(s):
            return None
        novo = pseudo10(r, part, set(T9.identificadores(fonte)))
        ops = [s["esq"]] if s["classe"] == "const" else [s["esq"], s["dir"]]
        ops[r.randrange(len(ops))] = novo
        if s["classe"] == "const":
            it = {"operacao": "usar_constante", "operandos": ops, "limite": int(valor[1:])}
        else:
            it = {"operacao": valor, "operandos": ops, "limite": None}
        ms = molduras(it["operacao"], g)
        if not ms:
            return None
        mold = r.choice(ms)
        errado = s["atual"][1:] if s["classe"] == "const" and s["atual"] != valor else ("0" if valor != "k0" else "1")
        txt, (dito, _) = I.frase(r, it, mold, errado if s["classe"] == "const" else None)
        ref = {"modo": "operandos", "classe": s["classe"], "operandos": sorted(set(ops))}
        # sem sítio no código não há orientação: o valor de uma comparação fica na ordem DITA (1º operando citado à esquerda)
        c = {"texto": txt, "papel": "editar", "ref": ref, "valor": dito if s["classe"] == "cmp" else valor, "sitios": referidos(ref, sts), "moldura": mold,
             "combo": grupo_combo(it["operacao"], mold)}
    if c is None or c["sitios"]:
        return None
    return c


def cl_fora(r, f):
    txt = r.choice(T9.FORA).format(f=f)
    return {"texto": txt, "papel": "fora", "ref": None, "valor": None, "sitios": [], "moldura": "fora", "combo": "treino"}


# ------------------------------------------------------------------ bases de código com k defeitos
def _vis(src, nome, ents):
    return [P.executar(src, nome, a) for a in ents[:5]]


def base_k(r, part, k, bal, cond=None):
    """programa + k defeitos descritíveis em linhas distintas; todo subconjunto não vazio de defeitos restantes falha num visível.
    -> dict(p, ents, ref, R, sts_R, defeitos[(sitio_R, valor_errado)], S, sts_S, alvos[sítio em S])"""
    for _ in range(400):
        p, ents, ref = programa(r, part)
        R = p["fonte"]; sts_R = T9.sitios(R)
        defs = [(s, v) for s, v in T9._defeitos(r, R, sts_R) if _operandos_ok(s)]
        if len({s["ln"] for s, _ in defs}) < k:
            continue
        for _ in range(10):
            r.shuffle(defs)
            defs.sort(key=lambda d: bal.c.get(d[0]["classe"], 0))
            pick, lns = [], set()
            for s, v in defs:
                if s["ln"] not in lns and r.random() < 0.7:
                    pick.append((s, v)); lns.add(s["ln"])
                if len(pick) == k:
                    break
            if len(pick) < k:
                continue
            S = T9._quebrar(R, sts_R, pick)
            if SB.inseguro(S):
                continue
            sts_S = T9.sitios(S)
            if len(sts_S) != len(sts_R):
                continue
            ok = True
            for n in range(1, k + 1):
                for sub in itertools.combinations(pick, n):
                    src = S if n == k else T9._quebrar(R, sts_R, list(sub))
                    if _vis(src, p["nome"], ents) == ref[:5]:
                        ok = False; break
                if not ok:
                    break
            if not ok:
                continue
            alvos = [T9._sitio_em(sts_S, s["ln"], s["c0"]) for s, _ in pick]
            if cond is not None and not cond(sts_S, alvos):
                continue
            for s, _ in pick:
                bal.c[s["classe"]] = bal.c.get(s["classe"], 0) + 1
            return {"p": p, "ents": ents, "ref": ref, "R": R, "sts_R": sts_R, "defeitos": pick, "S": S, "sts_S": sts_S, "alvos": alvos,
                    "fix": [s["atual"] for s, _ in pick]}
    raise RuntimeError("base_k %d" % k)


def _errado(r, s, fix):
    return r.choice([v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v != fix])


def _unico(c):
    return c is not None and len(c["sitios"]) == 1


# ------------------------------------------------------------------ tarefa
def _tarefa(ident, part, tipo, b, abertura, clausulas, conectores, r, extra=None):
    p, S, sts_S, ents, ref = b["p"], b["S"], b["sts_S"], b["ents"], b["ref"]
    rels = ["inicio"] + [next(k for k, v in CONECTORES10.items() if c in v) for c in conectores]
    for c, rel in zip(clausulas, rels):
        c["relacao"] = rel
    instr = clausulas[0]["texto"] if clausulas[0]["papel"] == "fora" else montar(abertura, p["nome"], [c["texto"] for c in clausulas], conectores)
    interp = {"versao": VERSAO_INTERP, "clausulas": [{"papel": c["papel"], "relacao": c["relacao"], "sitios": sorted(c["sitios"]), "valor": c["valor"]}
                                                    for c in clausulas]}
    comp = compor(interp, sts_S)
    obt = _vis(S, p["nome"], ents)
    plano = comp["plano"]
    t = {"id": ident, "particao": part, "tipo": tipo, "estrutura": len(clausulas), "familia": p["familia"], "construcoes": p["construcoes"],
         "nome": p["nome"], "params": p["params"], "sig": p["sig"], "fonte": S, "ref": b["R"], "instrucao": instr,
         "pedido": T9.pedido_de(r, instr, p["nome"], ents, ref), "visivel": [[ents[i], ref[i]] for i in range(5)],
         "oculto": [[ents[i], ref[i]] for i in range(5, len(ents))], "esqueleto": hashlib.sha256(P.esqueleto(b["R"]).encode()).hexdigest()[:16],
         "clausulas": [{k: c[k] for k in ("texto", "papel", "relacao", "ref", "valor", "sitios", "moldura", "combo")} for c in clausulas],
         "conectores": list(conectores), "interp_ouro": interp, "estado_ouro": comp["estado"], "acao_ouro": comp["acao"], "plano_ouro": plano,
         "n_sitios": len(sts_S), "rel_original": [T9.relacao(o, e) for o, e in zip(obt, ref[:5])],
         "historico_treino": T9._historico(r, S, sts_S, p["nome"], ents, ref, plano or {"decisao": "abster", "edicoes": []}),
         "combo_reservado": any(c["combo"] != "treino" for c in clausulas), "contrafactual": None, "par": None, "composicao": None}
    t.update(extra or {})
    return t


ESPERADO_TIPO = {"uma": "consistente", "uma_ref": "consistente", "cumulativa": "consistente", "seq_mesmo": "consistente", "seq_dif": "consistente",
                 "substituicao": "consistente", "distrator": "consistente", "contr_acum": "contraditorio", "contr_pres": "contraditorio",
                 "amb_ref": "ambiguo", "amb_alt": "ambiguo", "insuficiente": "insuficiente", "fora": "fora_escopo",
                 "par_a": "consistente", "tripla": "consistente", "cumul_subst": "consistente", "contr3": "contraditorio", "amb3": "ambiguo",
                 "seq_cumul": "consistente", "distr2": "consistente", "contr_pres3": "contraditorio", "insuf3": "insuficiente"}
OOD = {"dev_ood": ("tripla", "cumul_subst", "contr3", "amb3"), "teste_ood": ("seq_cumul", "distr2", "contr_pres3", "insuf3")}


def _modo(r):
    return "atual" if r.random() < 0.2 else "operandos"


def _fix(r, g, b, i, modo=None):
    s = b["sts_S"][b["alvos"][i]["i"]]
    c = cl_editar(r, g, b["sts_S"], s, b["fix"][i], modo or _modo(r))
    if not _unico(c) and modo is None:
        c = cl_editar(r, g, b["sts_S"], s, b["fix"][i], "operandos")
    return c if _unico(c) else None


def _err(r, g, b, i, modo="operandos", evitar=()):
    s = b["sts_S"][b["alvos"][i]["i"]]
    vs = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v != b["fix"][i] and v not in evitar]
    if not vs:
        return None
    c = cl_editar(r, g, b["sts_S"], s, r.choice(vs), modo)
    return c if _unico(c) else None


def _outro_sitio(b, livres_de=()):
    """sítios descritíveis em linhas sem defeito"""
    lns = {a["ln"] for a in b["alvos"]} | set(livres_de)
    return [s for s in b["sts_S"] if s["ln"] not in lns and _operandos_ok(s)]


def construir(r, part, ident, tipo, bal):
    """-> lista de tarefas (1, ou 2 nos pares) ou None (tentar de novo)"""
    g = GRUPO_TEXTO[part]
    ab = r.choice(ABERTURAS10[g])
    con = lambda rel: r.choice(CONECTORES10[rel])  # noqa: E731
    k = {"cumulativa": 2, "seq_dif": 2, "par": 2, "tripla": 3, "cumul_subst": 2, "contr3": 2, "amb3": 2, "seq_cumul": 2, "distr2": 2,
         "contr_pres3": 2, "insuf3": 2}.get(tipo, 1)
    cond = None
    if tipo in ("uma_ref", "amb_ref"):
        def cond(sts, alvos, amb=(tipo == "amb_ref")):
            a = alvos[0]
            n = sum(1 for s in sts if s["classe"] == a["classe"] and s["atual"] == a["atual"])
            return n >= 2 if amb else n == 1
    b = base_k(r, part, k, bal, cond)
    S, sts = b["S"], b["sts_S"]
    cls, cons = None, []
    if tipo == "uma":
        cls = [_fix(r, g, b, 0, "operandos")]
    elif tipo == "uma_ref":
        cls = [_fix(r, g, b, 0, "atual")]
    elif tipo == "amb_ref":
        s = sts[b["alvos"][0]["i"]]
        c = cl_editar(r, g, sts, s, b["fix"][0], "atual")
        cls = [c if c is not None and len(c["sitios"]) >= 2 else None]
    elif tipo in ("cumulativa", "seq_dif"):
        cls = [_fix(r, g, b, 0), _fix(r, g, b, 1)]
        if r.random() < 0.5:
            cls = cls[::-1]
        cons = [con("acumula" if tipo == "cumulativa" else "sequencia")]
    elif tipo == "seq_mesmo":
        cls = [_err(r, g, b, 0), _fix(r, g, b, 0, "operandos")]; cons = [con("sequencia")]
    elif tipo == "substituicao":
        if r.random() < 0.3 and _outro_sitio(b):
            o = r.choice(_outro_sitio(b))
            c0 = cl_editar(r, g, sts, o, _errado(r, o, o["atual"]), "operandos")
            cls = [c0 if _unico(c0) else None, _fix(r, g, b, 0, "operandos")]
        else:
            cls = [_err(r, g, b, 0), _fix(r, g, b, 0, "operandos")]
        cons = [con("substitui")]
    elif tipo == "distrator":
        os_ = _outro_sitio(b)
        if not os_:
            return None
        pr = cl_preservar(r, sts, r.choice(os_))
        cls = [pr if _unico(pr) else None, _fix(r, g, b, 0)]
        if r.random() < 0.5:
            cls = cls[::-1]
        cons = [con("acumula")]
    elif tipo == "contr_acum":
        cls = [_fix(r, g, b, 0, "operandos"), _err(r, g, b, 0, "operandos" if r.random() < 0.8 else "atual")]
        if r.random() < 0.5:
            cls = cls[::-1]
        cons = [con("acumula")]
    elif tipo == "contr_pres":
        pr = cl_preservar(r, sts, sts[b["alvos"][0]["i"]])
        cls = [pr if _unico(pr) else None, _fix(r, g, b, 0, "operandos")]
        if r.random() < 0.5:
            cls = cls[::-1]
        cons = [con("acumula")]
    elif tipo == "amb_alt":
        if r.random() < 0.3 and _outro_sitio(b):
            o = r.choice(_outro_sitio(b))
            c1 = cl_editar(r, g, sts, o, _errado(r, o, o["atual"]), "operandos")
            c1 = c1 if _unico(c1) else None
        else:
            c1 = _err(r, g, b, 0)
        cls = [_fix(r, g, b, 0, "operandos"), c1]
        if r.random() < 0.5:
            cls = cls[::-1]
        cons = [con("alternativa")]
    elif tipo == "insuficiente":
        cls = [cl_desconhecido(r, part, g, sts, sts[b["alvos"][0]["i"]], b["fix"][0], S)]
    elif tipo == "fora":
        cls = [cl_fora(r, b["p"]["nome"])]
    elif tipo == "par":
        return _par(r, part, ident, b, g, ab)
    elif tipo == "tripla":
        cls = [_fix(r, g, b, i) for i in range(3)]; r.shuffle(cls); cons = [con("acumula"), con("acumula")]
    elif tipo == "cumul_subst":
        cls = [_fix(r, g, b, 0), _err(r, g, b, 1), _fix(r, g, b, 1, "operandos")]; cons = [con("acumula"), con("substitui")]
    elif tipo == "contr3":
        cls = [_fix(r, g, b, 0, "operandos"), _fix(r, g, b, 1), _err(r, g, b, 0, "operandos")]
        if r.random() < 0.5:
            cls = [cls[2], cls[1], cls[0]]
        cons = [con("acumula"), con("acumula")]
    elif tipo == "amb3":
        cls = [_fix(r, g, b, 0), _fix(r, g, b, 1, "operandos"), _err(r, g, b, 1)]; cons = [con("acumula"), con("alternativa")]
    elif tipo == "seq_cumul":
        cls = [_err(r, g, b, 0), _fix(r, g, b, 0, "operandos"), _fix(r, g, b, 1)]; cons = [con("sequencia"), con("acumula")]
    elif tipo == "distr2":
        os_ = _outro_sitio(b)
        if not os_:
            return None
        pr = cl_preservar(r, sts, r.choice(os_))
        cls = [pr if _unico(pr) else None, _fix(r, g, b, 0), _fix(r, g, b, 1)]; r.shuffle(cls); cons = [con("acumula"), con("acumula")]
    elif tipo == "contr_pres3":
        pr = cl_preservar(r, sts, sts[b["alvos"][0]["i"]])
        cls = [pr if _unico(pr) else None, _fix(r, g, b, 1), _fix(r, g, b, 0, "operandos")]; r.shuffle(cls); cons = [con("acumula"), con("acumula")]
    elif tipo == "insuf3":
        cls = [_fix(r, g, b, 0), _fix(r, g, b, 1), cl_desconhecido(r, part, g, sts, sts[b["alvos"][0]["i"]], b["fix"][0], S)]
        r.shuffle(cls); cons = [con("acumula"), con("acumula")]
    else:
        raise ValueError(tipo)
    if cls is None or any(c is None for c in cls):
        return None
    ood = None
    for k_, v in OOD.items():
        if tipo in v:
            ood = k_
    t = _tarefa(ident, part, tipo, b, ab, cls, cons, r, {"composicao": ood})
    if t["estado_ouro"] != ESPERADO_TIPO[tipo]:
        return None
    if t["acao_ouro"] == "editar" and T9.aplicar_plano(S, sts, t["plano_ouro"]) != b["R"]:
        return None
    return [t]


def _par(r, part, ident, b, g, ab):
    """mesmo código e mesmos testes; A = cumulativa; B muda uma cláusula (ou o seu conector)"""
    S, sts = b["S"], b["sts_S"]
    c0, c1 = _fix(r, g, b, 0), _fix(r, g, b, 1)
    if c0 is None or c1 is None:
        return None
    con_a = r.choice(CONECTORES10["acumula"])
    variante = r.choice(("alternativa", "contradicao", "desconhecido"))
    if variante == "alternativa":
        cls_b, con_b = [dict(c0), dict(c1)], r.choice(CONECTORES10["alternativa"])
    elif variante == "contradicao":
        c1b = _err(r, g, b, 0, "operandos")
        if c1b is None:
            return None
        cls_b, con_b = [dict(c0), c1b], con_a
    else:
        c1b = cl_desconhecido(r, part, g, sts, sts[b["alvos"][1]["i"]], b["fix"][1], S)
        if c1b is None:
            return None
        cls_b, con_b = [dict(c0), c1b], con_a
    seed = r.random()                      # mesma formatação dos exemplos e mesmo histórico nos dois lados
    a = _tarefa(ident + "a", part, "par_a", b, ab, [dict(c0), dict(c1)], [con_a], random.Random(seed), {"contrafactual": "mesmo_codigo", "par": ident})
    bb = _tarefa(ident + "b", part, "par_b_" + variante, b, ab, cls_b, [con_b], random.Random(seed), {"contrafactual": "mesmo_codigo", "par": ident})
    esp_b = {"alternativa": "ambiguo", "contradicao": "contraditorio", "desconhecido": "insuficiente"}[variante]
    if a["estado_ouro"] != "consistente" or bb["estado_ouro"] != esp_b or T9.aplicar_plano(S, sts, a["plano_ouro"]) != b["R"]:
        return None
    if a["pedido"].split("\nExemplos:\n")[1] != bb["pedido"].split("\nExemplos:\n")[1]:
        return None
    return [a, bb]


for _v in ("alternativa", "contradicao", "desconhecido"):
    ESPERADO_TIPO["par_b_" + _v] = {"alternativa": "ambiguo", "contradicao": "contraditorio", "desconhecido": "insuficiente"}[_v]

MISTURA_TREINO = {"uma": 90, "uma_ref": 60, "cumulativa": 110, "seq_mesmo": 50, "seq_dif": 40, "substituicao": 50, "distrator": 60, "contr_acum": 45,
                  "contr_pres": 25, "amb_ref": 45, "amb_alt": 35, "insuficiente": 50, "fora": 30, "par": 30}
MISTURA_DEV = {"uma": 25, "uma_ref": 20, "cumulativa": 35, "seq_mesmo": 15, "seq_dif": 15, "substituicao": 15, "distrator": 20, "contr_acum": 15,
               "contr_pres": 10, "amb_ref": 15, "amb_alt": 10, "insuficiente": 15, "fora": 10, "par": 15}


def mistura_ood(nome, n=50):
    return {t: n for t in OOD[nome]}


def gerar_bloco(part, semente, bloco, mistura, auditar=None):
    """-> (tarefas, descartes{causa: n}). `auditar(t) -> [problemas]` (e10_auditoria) roda em cada candidata."""
    r = random.Random("%s|%s|%s|%s" % (VERSAO, semente, part, bloco))
    bal = T9.Balanco()
    out, desc, pref = [], {}, "%s-s%d-b%d" % (part, semente, bloco)
    for tipo, n in mistura.items():
        feitos = i = 0
        while feitos < n:
            i += 1
            if i > 60 * n + 200:
                raise RuntimeError("tipo %s: descartes demais %s" % (tipo, desc))
            x = construir(r, part, "%s-%s%d" % (pref, tipo, i), tipo, bal)
            if x is None:
                desc["construcao:" + tipo] = desc.get("construcao:" + tipo, 0) + 1
                continue
            probs = []
            if auditar is not None:
                for t in x:
                    probs += auditar(t)
            if probs:
                for p_ in sorted(set(q.split(":")[0] for q in probs)):
                    desc["auditoria:" + p_] = desc.get("auditoria:" + p_, 0) + 1
                continue
            out += x
            feitos += 1
    return out, desc


# ------------------------------------------------------------------ checagens
def palavras(instr, nomes):
    return {w for w in re.findall(r"\w+", instr.lower()) if w not in nomes and not w.isdigit()}


def sem_vazamento(ds):
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
    ref = {k: {t["ref"] for t in v} for k, v in ds.items()}
    nom = {k: {n for t in v for n in T9.identificadores(t["ref"])} for k, v in ds.items()}
    ks = list(ds)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            for rot, x in (("famílias", fam), ("esqueletos", esq), ("referências", ref), ("nomes", nom)):
                if x[a] & x[b]:
                    erros.append("%s %s/%s: %d" % (rot, a, b, len(x[a] & x[b])))
    for k, v in ds.items():
        for t in v:
            if k in ("treino", "dev") and t["estrutura"] > 2:
                erros.append("estrutura de 3 cláusulas em %s: %s" % (k, t["id"]))
            if k == "treino" and t["combo_reservado"]:
                erros.append("combinação reservada no treino: %s" % t["id"])
            if k in ("treino", "dev") and t["composicao"]:
                erros.append("composição OOD em %s: %s" % (k, t["id"]))
            if k == "dev_ood" and t["composicao"] != "dev_ood":
                erros.append("dev_ood sem estrutura reservada: %s" % t["id"])
            if k == "teste" and t["composicao"] not in (None, "teste_ood"):
                erros.append("teste com estrutura do dev_ood: %s" % t["id"])
            if k in ("dev", "dev_ood") and any(c["combo"] == "teste" for c in t["clausulas"]):
                erros.append("combinação do teste em %s: %s" % (k, t["id"]))
            if k == "teste" and any(c["combo"] == "dev" for c in t["clausulas"]):
                erros.append("combinação do dev no teste: %s" % t["id"])
    if "treino" in ds:
        voc = set()
        for t in ds["treino"]:
            voc |= palavras(t["instrucao"], set(re.findall(r"\w+", t["fonte"])))
        for k, v in ds.items():
            fora = set()
            for t in v:
                fora |= palavras(t["instrucao"], set(re.findall(r"\w+", t["fonte"]))) - voc
            fora = {w for w in fora if not nome_ok(w, k)}
            if fora:
                erros.append("vocabulário de %s fora do treino: %s" % (k, sorted(fora)[:8]))
    return erros

"""E10: AUDITOR independente dos rótulos (docs/avaliacao/E10.md §3) e parser da gramática (diagnóstico `gramatica`).

Reinterpreta o texto com expressões regulares próprias (não usa e8_intencao.frase nem o rótulo), resolve os sítios, compõe com uma
implementação própria e compara com o rótulo. Também rejeita leituras alternativas (marcadores de sequência/substituição em contradições,
menção negativa ao valor da outra cláusula, cláusula que casa com mais de uma moldura, abertura ambígua).
Usa do resto do projeto só a tabela de sítios (e9_tarefas.sitios, via o chamador) e os textos fixos de aberturas/fora/preservação."""
import re

from . import e9_tarefas as T9, e10_tarefas as T

N = r"[A-Za-z_]\w*"
REL = {"menor": ("menor que", "abaixo de", "menos que"), "menor_igual": ("menor ou igual a", "no máximo", "até"),
       "maior": ("maior que", "acima de", "mais que"), "maior_igual": ("maior ou igual a", "pelo menos", "no mínimo"),
       "igual": ("igual a", "exatamente"), "diferente": ("diferente de", "distinto de")}
FRASE_OP = {f: op for op, fs in REL.items() for f in fs}
RELS = "|".join(re.escape(f) for f in sorted(FRASE_OP, key=len, reverse=True))
FLIP = {"menor": "maior", "menor_igual": "maior_igual", "maior": "menor", "maior_igual": "menor_igual", "igual": "igual", "diferente": "diferente"}
NEG = {"menor": "maior_igual", "menor_igual": "maior", "maior": "menor_igual", "maior_igual": "menor", "igual": "diferente", "diferente": "igual"}
ARIT = {"mais": "somar", "menos": "subtrair", "vezes": "multiplicar"}
NOMES = {"menor que": "menor", "menor ou igual": "menor_igual", "maior que": "maior", "maior ou igual": "maior_igual", "igual a": "igual",
         "diferente de": "diferente", "soma": "somar", "subtração": "subtrair", "multiplicação": "multiplicar", "mínimo": "minimo", "máximo": "maximo"}
NCMP = "|".join(re.escape(x) for x in ("menor ou igual", "maior ou igual", "menor que", "maior que", "igual a", "diferente de"))
NARIT = "soma|subtração|multiplicação"
NMM = "mínimo|máximo"
CONECTORES = {" e também ": "acumula", ". Além disso, ": "acumula", ". Também ": "acumula",
              ", e depois ": "sequencia", ". Em seguida, ": "sequencia", ". Depois disso, ": "sequencia",
              ". Na verdade, em vez disso, ": "substitui", ". Corrigindo o que pedi: ": "substitui", ". Pensando melhor, ": "substitui",
              " ou então ": "alternativa", ". Ou, se preferir, ": "alternativa", ", ou talvez ": "alternativa"}
_CON = re.compile("(" + "|".join(re.escape(c) for c in sorted(CONECTORES, key=len, reverse=True)) + ")")
MARCADORES = ("depois", "em seguida", "na verdade", "em vez", "corrigindo", "pensando melhor", "ou então", "se preferir", "ou talvez")


def _molduras():
    """(regex, função(m) -> leitura). leitura = {papel, classe, modo, ops (na ordem dita), valor_dito, atual, negs}"""
    M = []
    ed = lambda cl, ops, v, negs=(): {"papel": "editar", "classe": cl, "modo": "operandos", "ops": ops, "valor": v, "negs": list(negs)}  # noqa: E731
    M.append((r"^(?P<x>%s) deve ser (?P<r>%s) (?P<y>%s)$" % (N, RELS, N), lambda m: ed("cmp", [m["x"], m["y"]], FRASE_OP[m["r"]])))
    M.append((r"^(?P<x>%s) não deve ser (?P<r>%s) (?P<y>%s)$" % (N, RELS, N), lambda m: ed("cmp", [m["x"], m["y"]], NEG[FRASE_OP[m["r"]]])))
    M.append((r"^a condição só vale quando (?P<x>%s) é (?P<r>%s) (?P<y>%s)$" % (N, RELS, N), lambda m: ed("cmp", [m["x"], m["y"]], FRASE_OP[m["r"]])))
    M.append((r"^a condição deve falhar quando (?P<x>%s) é (?P<r>%s) (?P<y>%s)$" % (N, RELS, N),
              lambda m: ed("cmp", [m["x"], m["y"]], NEG[FRASE_OP[m["r"]]])))
    M.append((r"^use (?P<x>%s) (?P<o>mais|menos|vezes) (?P<y>%s)$" % (N, N), lambda m: ed("arit", [m["x"], m["y"]], ARIT[m["o"]])))
    M.append((r"^use (?P<x>%s) (?P<o>mais|menos|vezes) (?P<y>%s), e não (?P<x2>%s) (?P<o2>mais|menos|vezes) (?P<y2>%s)$" % (N, N, N, N),
              lambda m: ed("arit", [m["x"], m["y"]], ARIT[m["o"]], [ARIT[m["o2"]]]) if (m["x2"], m["y2"]) == (m["x"], m["y"]) else None))
    M.append((r"^(?:some|acrescente) (?P<y>%s) a (?P<x>%s)$" % (N, N), lambda m: ed("arit", [m["x"], m["y"]], "somar")))
    M.append((r"^(?:tire|subtraia) (?P<y>%s) de (?P<x>%s)$" % (N, N), lambda m: ed("arit", [m["x"], m["y"]], "subtrair")))
    M.append((r"^multiplique (?P<x>%s) por (?P<y>%s)$" % (N, N), lambda m: ed("arit", [m["x"], m["y"]], "multiplicar")))
    M.append((r"^use o (?P<q>menor|maior) entre (?P<x>%s) e (?P<y>%s)$" % (N, N),
              lambda m: ed("minmax", [m["x"], m["y"]], "minimo" if m["q"] == "menor" else "maximo")))
    M.append((r"^use (?P<x>%s), mas (?P<q>no máximo|pelo menos) (?P<y>%s)$" % (N, N),
              lambda m: ed("minmax", [m["x"], m["y"]], "minimo" if m["q"] == "no máximo" else "maximo")))
    M.append((r"^não use o (?P<q>maior|menor) entre (?P<x>%s) e (?P<y>%s)$" % (N, N),
              lambda m: ed("minmax", [m["x"], m["y"]], "minimo" if m["q"] == "maior" else "maximo", ["maximo" if m["q"] == "maior" else "minimo"])))
    M.append((r"^o número usado com (?P<x>%s) deve ser (?P<n>\d+)$" % N, lambda m: ed("const", [m["x"]], "k" + m["n"])))
    M.append((r"^use (?P<n>\d+) junto de (?P<x>%s)$" % N, lambda m: ed("const", [m["x"]], "k" + m["n"])))
    M.append((r"^não use (?P<e>\d+) com (?P<x>%s); o certo é (?P<n>\d+)$" % N, lambda m: ed("const", [m["x"]], "k" + m["n"], ["k" + m["e"]])))
    at = lambda cl, a, b: {"papel": "editar", "classe": cl, "modo": "atual", "atual": a, "valor": b, "negs": [a]}  # noqa: E731
    M.append((r"^troque a comparação (?P<a>%s) por (?P<b>%s)$" % (NCMP, NCMP), lambda m: at("cmp", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^na comparação, use (?P<b>%s) no lugar de (?P<a>%s)$" % (NCMP, NCMP), lambda m: at("cmp", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^troque a (?P<a>%s) por (?P<b>%s)$" % (NARIT, NARIT), lambda m: at("arit", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^use (?P<b>%s) no lugar da (?P<a>%s)$" % (NARIT, NARIT), lambda m: at("arit", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^troque o (?P<a>%s) pelo (?P<b>%s)$" % (NMM, NMM), lambda m: at("minmax", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^use o (?P<b>%s) no lugar do (?P<a>%s)$" % (NMM, NMM), lambda m: at("minmax", NOMES[m["a"]], NOMES[m["b"]])))
    M.append((r"^troque o número (?P<a>\d+) por (?P<b>\d+)$", lambda m: at("const", "k" + m["a"], "k" + m["b"])))
    M.append((r"^use (?P<b>\d+) no lugar do número (?P<a>\d+)$", lambda m: at("const", "k" + m["a"], "k" + m["b"])))
    pr = lambda cl, ops: {"papel": "preservar", "classe": cl, "modo": "operandos", "ops": ops, "valor": None, "negs": []}  # noqa: E731
    for cl, w in (("cmp", "a comparação"), ("arit", "a conta"), ("minmax", "a escolha")):
        art = "na" if w.startswith("a ") else "no"
        M.append((r"^deixe %s entre (?P<x>%s) e (?P<y>%s) como está$" % (w, N, N), lambda m, cl=cl: pr(cl, [m["x"], m["y"]])))
        M.append((r"^não mexa %s %s entre (?P<x>%s) e (?P<y>%s)$" % (art, w[2:], N, N), lambda m, cl=cl: pr(cl, [m["x"], m["y"]])))
    M.append((r"^deixe o número junto de (?P<x>%s) como está$" % N, lambda m: pr("const", [m["x"]])))
    M.append((r"^não mexa no número junto de (?P<x>%s)$" % N, lambda m: pr("const", [m["x"]])))
    return [(re.compile(rx), f) for rx, f in M]


MOLDURAS = _molduras()


def _aberturas():
    out = []
    for g in ("treino", "dev", "teste"):
        for a in T.ABERTURAS10[g]:
            rx = re.escape(a).replace(re.escape("{f}"), r"(?P<f>%s)" % N).replace(re.escape("{c}"), r"(?P<c>.+)").replace(re.escape("{C}"), r"(?P<c>.+)")
            out.append(re.compile("^" + rx + "$"))
    return out


ABERTURAS = _aberturas()
FORA = [re.compile("^" + re.escape(x).replace(re.escape("{f}"), "(?P<f>%s)" % N) + "$") for x in T9.FORA]


def ler_clausula(txt):
    """-> lista de leituras distintas (0 = não interpretável; >1 = moldura ambígua)"""
    out = []
    for rx, f in MOLDURAS:
        m = rx.match(txt)
        if m:
            x = f(m)
            if x is not None and x not in out:
                out.append(x)
    return out


def corpo(instr, nome):
    """-> (corpo sem abertura, problemas)"""
    cs = set()
    for rx in ABERTURAS:
        m = rx.match(instr)
        if m and m["f"] == nome:
            cs.add(m["c"])
    if len(cs) != 1:
        return None, ["abertura:%d" % len(cs)]
    c = cs.pop()
    return (c[0].lower() + c[1:] if c[:1].isupper() else c), []


def _sitios(leit, sts):
    if leit["modo"] == "atual":
        return [s for s in sts if s["classe"] == leit["classe"] and s["atual"] == leit["atual"]]
    alvo = set(leit["ops"])
    return [s for s in sts if s["classe"] == leit["classe"] and {x for x in (s["esq"], s["dir"]) if x is not None} == alvo]


def _orientar(leit, ss):
    """valor na orientação do código (só comparações dependem da ordem dos operandos)"""
    v, negs = leit["valor"], list(leit["negs"])
    if leit["classe"] == "cmp" and leit["modo"] == "operandos" and ss and ss[0]["esq"] != leit["ops"][0]:
        v = FLIP[v]
        negs = [FLIP[x] for x in negs]
    return v, negs


def interpretar(instr, nome, sts):
    """-> (interpretação no contrato do E10 ou None, problemas, menções negativas por cláusula)"""
    for rx in FORA:
        m = rx.match(instr)
        if m and m["f"] == nome:
            return {"versao": T.VERSAO_INTERP, "clausulas": [{"papel": "fora", "relacao": "inicio", "sitios": [], "valor": None}]}, [], [[]]
    c, probs = corpo(instr, nome)
    if c is None:
        return None, probs, []
    partes = _CON.split(c)
    textos, cons = partes[0::2], partes[1::2]
    rels = ["inicio"] + [CONECTORES[x] for x in cons]
    cls, negs = [], []
    for txt, rel in zip(textos, rels):
        ls = ler_clausula(txt.strip())
        if len(ls) != 1:
            return None, ["moldura:%d" % len(ls)], []
        leit = ls[0]
        ss = _sitios(leit, sts)
        if leit["papel"] == "preservar":
            cls.append({"papel": "preservar", "relacao": rel, "sitios": sorted(s["i"] for s in ss), "valor": None})
            negs.append([])
            continue
        v, ng = _orientar(leit, ss)
        cls.append({"papel": "editar", "relacao": rel, "sitios": sorted(s["i"] for s in ss), "valor": v})
        negs.append(ng)
    return {"versao": T.VERSAO_INTERP, "clausulas": cls}, [], negs


def compor_proprio(it, sts):
    """composição reimplementada a partir da especificação (E10.md §2), sem usar e10_tarefas.compor"""
    cls = it["clausulas"]
    papeis = [c["papel"] for c in cls]
    if "fora" in papeis:
        return "fora_escopo", None
    if "alternativa" in [c["relacao"] for c in cls]:
        return "ambiguo", None
    n = [len(c["sitios"]) for c in cls]
    if 0 in n:
        return "insuficiente", None
    if any(x > 1 for x in n):
        return "ambiguo", None
    vigente = []                                 # lista de (sítio, valor, cláusula)
    for j, c in enumerate(cls):
        s = c["sitios"][0]
        v = c["valor"] if c["papel"] == "editar" else sts[s]["atual"]
        if c["relacao"] == "substitui":
            vigente = [x for x in vigente if x[2] != j - 1]
        elif c["relacao"] == "sequencia" and cls[j - 1]["sitios"] == [s]:
            vigente = [x for x in vigente if x[0] != s]
        if any(x[0] == s and x[1] != v for x in vigente):
            return "contraditorio", None
        vigente = [x for x in vigente if x[0] != s] + [(s, v, j)]
    eds = sorted({(s, v) for s, v, _ in vigente if v != sts[s]["atual"]})
    if not eds:
        return "sem_mudanca", None
    if len(eds) > 3:
        return "excesso", None
    return "consistente", {"decisao": "editar", "edicoes": [{"sitio": s, "valor": v} for s, v in eds]}


def auditar(t, sts=None):
    """-> lista de problemas ('causa:detalhe'); vazia = rótulo confirmado"""
    sts = sts if sts is not None else T9.sitios(t["fonte"])
    it, probs, negs = interpretar(t["instrucao"], t["nome"], sts)
    if it is None:
        return ["nao_interpretavel:" + ",".join(probs)]
    out = []
    if it != t["interp_ouro"]:
        out.append("interpretacao_diverge:%s" % t["id"])
    est, plano = compor_proprio(it, sts)
    if est != t["estado_ouro"] or plano != t["plano_ouro"]:
        out.append("composicao_diverge:%s/%s" % (est, t["estado_ouro"]))
    if T.dividir(t["instrucao"])[0].__len__() != len(t["interp_ouro"]["clausulas"]):
        out.append("divisao_diverge:%s" % t["id"])
    if t["estado_ouro"] == "contraditorio":
        low = t["instrucao"].lower()
        if any(m in low for m in MARCADORES):
            out.append("marcador_em_contradicao:%s" % t["id"])
        cls = it["clausulas"]
        for j, c in enumerate(cls):
            for k, d in enumerate(cls):
                if j != k and c["sitios"] == d["sitios"] and d["valor"] is not None and d["valor"] in negs[j]:
                    out.append("mencao_negativa_conflitante:%s" % t["id"])
    return out


def interpretar_sistema(vis):
    """o parser da gramática como sistema (diagnóstico): uma interpretação; o que não interpreta vira `fora` em todas as cláusulas"""
    it, _, _ = interpretar(vis["instrucao"], vis["nome"], vis["sitios"])
    n = len(vis["clausulas"])
    if it is None or len(it["clausulas"]) != n:
        it = {"versao": T.VERSAO_INTERP, "clausulas": [{"papel": "fora", "relacao": "inicio" if j == 0 else "acumula", "sitios": [], "valor": None}
                                                       for j in range(n)]}
    return [{"interpretacao": it}]

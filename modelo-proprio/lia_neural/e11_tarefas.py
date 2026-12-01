"""E11: tarefas de reparo com CRITÉRIOS EXECUTÁVEIS independentes dos testes ocultos (docs/avaliacao/E11.md §3).

Diferente do E5–E10 (programas aleatórios sem semântica), aqui cada programa implementa uma OPERAÇÃO com significado
(contar, somar, maior, menor, primeiro índice, filtrar, todos, algum, mapear; e, reservadas para OOD, último índice, soma até o limite,
subidas, limitar), escrita de forma imperativa em várias ESTRUTURAS (laço por elemento, por índice, while). A especificação é gerada
a partir da semântica da família — nunca dos testes ocultos — como uma lista de critérios executáveis `criterio(f, a, r)`:
  * nível `determinante`: inclui a fórmula declarativa (compreensões/embutidos, nunca o laço da referência) + propriedades parciais;
  * nível `parcial`: só limites, invariâncias (metamórficas) e casos de borda — não determinam a saída;
  * nível `nenhuma`: sem critérios (só os exemplos visíveis).
Validação adversarial (antes de aceitar a tarefa): a referência satisfaz todos os critérios em 400 entradas de validação (semente própria);
tarefas reprovadas são descartadas e a causa é registrada.

Defeitos = 1 ou 2 edições tipadas (comparação, aritmética, min/max, constante ±1/±2) na referência; o plano-ouro desfaz os defeitos
e está sempre no espaço de candidatos C do runtime. Os ocultos são saídas da referência em entradas de um fluxo aleatório próprio."""
import hashlib, itertools, json, random

from . import e4_sandbox as SB, e5_programas as P, e9_tarefas as T9, e11_sandbox as S11

VERSAO = "lia-e11-tarefas/1"

# ------------------------------------------------------------------ partições
PARTES11 = (("treino", 60), ("dev", 20), ("teste", 20))
TIPOS_OOD = {"dev_ood": ("ultimo", "soma_ate"), "teste_ood": ("subidas", "limitar")}
TIPOS_ID = ("contar", "somar", "maior", "menor", "primeiro", "filtrar", "todos", "algum", "mapear")
TIPOS = TIPOS_ID + TIPOS_OOD["dev_ood"] + TIPOS_OOD["teste_ood"]


def _hn(s, mod):
    return int(hashlib.sha256(s.encode()).hexdigest(), 16) % mod


def parte11(chave):
    x, acc = _hn("e11|" + chave, 100), 0
    for nome, p in PARTES11:
        acc += p
        if x < acc:
            return nome
    return PARTES11[-1][0]


def particao_familia(fam):
    tipo = fam.split("|")[0]
    for part, ts in TIPOS_OOD.items():
        if tipo in ts:
            return part
    return parte11("familia|" + fam)


GRUPO_NOMES = {"treino": "treino", "dev": "dev", "dev_ood": "dev", "teste": "teste", "teste_ood": "teste"}


def nome_ok(n, part):
    """nomes da região 'treino' do E5 (nunca do dev_novo/cal/teste do E5) com partição própria do E11"""
    return (n not in T9._RESERVADOS and len(n) >= 3 and P.particao("nome|" + n) == "treino" and parte11("nome|" + n) == GRUPO_NOMES[part])


def pseudo11(r, part, evitar=()):
    while True:
        n = "".join(r.choice(P.CONSOANTES) + r.choice(P.VOGAIS) for _ in range(2 if r.random() < 0.8 else 3))
        if n not in evitar and nome_ok(n, part):
            return n


# ------------------------------------------------------------------ semântica das famílias
PREDS = ("gt", "ge", "lt", "le", "eq", "ne", "par", "impar", "mult", "gtc", "ltc", "faixa")
TRANSF = ("id", "mul", "add", "subk")
COM_TRANSF = {"somar", "maior", "menor", "filtrar", "mapear", "soma_ate", "limitar"}
SEM_PRED = {"subidas", "limitar", "soma_ate"}
ESTRUTURAS = {"contar": ("elem", "indice", "while"), "somar": ("elem", "indice", "while"), "maior": ("elem", "indice"), "menor": ("elem", "indice"),
              "primeiro": ("indice", "while"), "ultimo": ("indice", "while"), "filtrar": ("elem", "indice"), "todos": ("elem", "indice"),
              "algum": ("elem", "while"), "mapear": ("elem", "indice"), "soma_ate": ("elem", "while"), "subidas": ("indice", "while"),
              "limitar": ("elem", "indice")}
OPS_SUBIDA = ("gt", "ge", "lt", "le")
SIMB = {"gt": ">", "ge": ">=", "lt": "<", "le": "<=", "eq": "==", "ne": "!="}
TXT_CMP = {"gt": "maiores que", "ge": "maiores ou iguais a", "lt": "menores que", "le": "menores ou iguais a", "eq": "iguais a", "ne": "diferentes de"}


def familias():
    """todas as famílias semânticas: 'tipo|pred|transf' (pred/transf '-' quando não se aplicam)"""
    out = []
    for t in TIPOS:
        preds = (OPS_SUBIDA if t == "subidas" else ("-",) if t == "limitar" else ("gt", "ge") if t == "soma_ate"
                 else tuple(p for p in PREDS if not (t in ("maior", "menor") and p == "faixa")))
        trs = TRANSF if t in COM_TRANSF else ("c0", "c1", "c2", "c3") if t == "subidas" else ("-",)
        out += ["%s|%s|%s" % (t, p, x) for p in preds for x in trs]
    return out


def _consts(r, fam):
    t, p, x = fam.split("|")
    return {"cp": r.randint(3, 5) if p == "mult" else r.randint(0, 6), "ct": r.randint(2, 4) if x == "mul" else r.randint(1, 5),
            "cs": int(x[1:]) if x.startswith("c") else 0}


def _pred(p, e, n, c):
    """predicado sobre a expressão `e`; n = nomes dos parâmetros"""
    if p in SIMB:
        return "%s %s %s" % (e, SIMB[p], n["k"])
    return {"par": "%s %% 2 == 0" % e, "impar": "%s %% 2 == 1" % e, "mult": "%s %% %d == 0" % (e, c["cp"]), "gtc": "%s > %d" % (e, c["cp"]),
            "ltc": "%s < %d" % (e, c["cp"]), "faixa": "%s < %s and %s < %s" % (n["k"], e, e, n["m"])}[p]


def _pred_txt(p, n, c):
    if p in SIMB:
        return "%s %s" % (TXT_CMP[p], n["k"])
    return {"par": "pares", "impar": "ímpares", "mult": "múltiplos de %d" % c["cp"], "gtc": "maiores que %d" % c["cp"], "ltc": "menores que %d" % c["cp"],
            "faixa": "estritamente entre %s e %s" % (n["k"], n["m"])}[p]


def _tr(x, e, n, c):
    if x.startswith("c"):
        return e
    return {"id": e, "-": e, "mul": "%s * %d" % (e, c["ct"]), "add": "%s + %d" % (e, c["ct"]), "subk": "%s - %s" % (e, n["k"])}[x]


def _tr_txt(x, n, c):
    if x.startswith("c"):
        return ""
    return {"id": "", "-": "", "mul": " multiplicados por %d" % c["ct"], "add": " somados a %d" % c["ct"], "subk": " menos %s" % n["k"]}[x]


def parametros(fam):
    t, p, x = fam.split("|")
    ps = ["xs"]
    if t == "subidas":
        return ps
    if t == "limitar":
        return ps + ["k", "m"]
    if p in SIMB or p == "faixa" or x == "subk" or t == "soma_ate":
        ps.append("k")
    if p == "faixa":
        ps.append("m")
    if t in ("maior", "menor"):
        ps.append("d")
    return ps


def referencia(fam, est, n, c):
    """código imperativo da referência (nomes em `n`: f, xs, k, m, d, x, i, a (acumulador), s (soma))"""
    t, p, x = fam.split("|")
    I = "    "
    hd = "def %s(%s):" % (n["f"], ", ".join(n[q] for q in parametros(fam)))
    xs, el, ix = n["xs"], n["x"], n["i"]
    if est == "elem":
        laco, e, fim = ["for %s in %s:" % (el, xs)], el, []
    elif est == "indice":
        laco, e, fim = ["for %s in range(len(%s)):" % (ix, xs)], "%s[%s]" % (xs, ix), []
    else:
        laco, e, fim = ["%s = 0" % ix, "while %s < len(%s):" % (ix, xs)], "%s[%s]" % (xs, ix), [I + "%s += 1" % ix]
    pe = _pred(p, e, n, c) if p not in ("-",) and t != "subidas" else None
    te = _tr(x, e, n, c)
    a = n["a"]
    corpo_ini, dentro, depois = [], [], []
    if t == "contar":
        corpo_ini, dentro, depois = ["%s = 0" % a], ["if %s:" % pe, I + "%s += 1" % a], ["return %s" % a]
    elif t == "somar":
        corpo_ini, dentro, depois = ["%s = 0" % a], ["if %s:" % pe, I + "%s += %s" % (a, te)], ["return %s" % a]
    elif t in ("maior", "menor"):
        mm = "max" if t == "maior" else "min"
        corpo_ini, dentro, depois = ["%s = %s" % (a, n["d"])], ["if %s:" % pe, I + "%s = %s(%s, %s)" % (a, mm, a, te)], ["return %s" % a]
    elif t == "primeiro":
        dentro, depois = ["if %s:" % pe, I + "return %s" % ix], ["return -1"]
    elif t == "ultimo":
        corpo_ini, dentro, depois = ["%s = -1" % a], ["if %s:" % pe, I + "%s = %s" % (a, ix)], ["return %s" % a]
    elif t == "filtrar":
        corpo_ini, dentro, depois = ["%s = []" % a], ["if %s:" % pe, I + "%s.append(%s)" % (a, te)], ["return %s" % a]
    elif t == "mapear":
        corpo_ini, dentro, depois = ["%s = []" % a], ["if %s:" % pe, I + "%s.append(%s)" % (a, te), "else:", I + "%s.append(%s)" % (a, e)], ["return %s" % a]
    elif t == "todos":
        dentro, depois = ["if not (%s):" % pe, I + "return False"], ["return True"]
    elif t == "algum":
        dentro, depois = ["if %s:" % pe, I + "return True"], ["return False"]
    elif t == "soma_ate":
        s = n["s"]
        corpo_ini = ["%s = 0" % s, "%s = 0" % a]
        dentro = ["if %s + %s %s %s:" % (s, te, SIMB[p], n["k"]), I + "break", "%s += %s" % (s, te), "%s += 1" % a]
        depois = ["return %s" % a]
    elif t == "subidas":
        corpo_ini = ["%s = 0" % a]
        if est == "indice":
            laco = ["for %s in range(1, len(%s)):" % (ix, xs)]
        else:
            laco = ["%s = 1" % ix, "while %s < len(%s):" % (ix, xs)]
        dentro = ["if %s[%s] %s %s[%s - 1] + %d:" % (xs, ix, SIMB[p], xs, ix, c["cs"]), I + "%s += 1" % a]
        depois = ["return %s" % a]
    elif t == "limitar":
        corpo_ini = ["%s = []" % a]
        dentro = ["%s.append(min(max(%s, %s), %s))" % (a, te, n["k"], n["m"])]
        depois = ["return %s" % a]
    linhas = [hd] + [I + l for l in corpo_ini] + [I + l for l in laco[:-1]] + [I + laco[-1]] + [I + I + l for l in dentro] + [I + l for l in fim]
    linhas += [I + l for l in depois]
    return "\n".join(linhas) + "\n"


def _crit(n, fam, expr):
    ps = parametros(fam)
    alvo = ", ".join(n[q] for q in ps) + ("," if len(ps) == 1 else "")
    return "def criterio(f, a, r):\n    %s = a\n    return %s\n" % (alvo, expr)


def criterios(fam, n, c):
    """-> (det: {texto, codigo}, parciais: [{texto, codigo}])"""
    t, p, x = fam.split("|")
    xs, k, m = n["xs"], n.get("k"), n.get("m")
    y, j = "y", "j"
    outros = [n[q] for q in parametros(fam)[1:]]
    chamar = lambda lst: "f(%s)" % ", ".join([lst] + outros)  # noqa: E731
    pe = (lambda e: _pred(p, e, n, c)) if t not in SEM_PRED else None
    te = lambda e: _tr(x, e, n, c)  # noqa: E731
    desc_p = _pred_txt(p, n, c) if pe else ""
    desc_t = _tr_txt(x, n, c)
    rev = "%s[::-1]" % xs
    inv_rev = {"texto": "inverter a ordem de %s não muda o resultado" % xs, "codigo": "%s == r" % chamar(rev)}
    if t == "contar":
        det = ("retorna quantos elementos de %s são %s" % (xs, desc_p), "r == len([%s for %s in %s if %s])" % (y, y, xs, pe(y)))
        parc = [("o resultado fica entre 0 e len(%s)" % xs, "0 <= r and r <= len(%s)" % xs), (inv_rev["texto"], inv_rev["codigo"])]
    elif t == "somar":
        det = ("retorna a soma dos elementos de %s que são %s%s" % (xs, desc_p, desc_t), "r == sum([%s for %s in %s if %s])" % (te(y), y, xs, pe(y)))
        parc = [(inv_rev["texto"], inv_rev["codigo"]), ("com a lista vazia o resultado é 0", "%s == 0" % chamar("[]"))]
    elif t in ("maior", "menor"):
        mm, cmp_, pal = ("max", ">=", "maior") if t == "maior" else ("min", "<=", "menor")
        det = ("retorna o %s valor entre %s e os elementos de %s que são %s%s" % (pal, n["d"], xs, desc_p, desc_t),
               "r == %s([%s] + [%s for %s in %s if %s])" % (mm, n["d"], te(y), y, xs, pe(y)))
        parc = [("o resultado é %s ou igual a %s" % ("pelo menos" if t == "maior" else "no máximo", n["d"]), "r %s %s" % (cmp_, n["d"])),
                ("o resultado é %s ou um dos elementos%s" % (n["d"], desc_t), "r == %s or r in [%s for %s in %s]" % (n["d"], te(y), y, xs))]
    elif t in ("primeiro", "ultimo"):
        lst = "[%s for %s in range(len(%s)) if %s]" % (j, j, xs, pe("%s[%s]" % (xs, j)))
        det = ("retorna o %s índice de %s cujo elemento é %s, ou -1 se não houver" % ("primeiro" if t == "primeiro" else "último", xs, desc_p),
               "r == (%s + [-1])[0]" % lst if t == "primeiro" else "r == ([-1] + %s)[-1]" % lst)
        parc = [("o resultado é -1 ou um índice válido de %s" % xs, "r == -1 or (0 <= r and r < len(%s))" % xs),
                ("com a lista vazia o resultado é -1", "%s == -1" % chamar("[]"))]
    elif t == "filtrar":
        det = ("retorna, na ordem, os elementos de %s que são %s%s" % (xs, desc_p, desc_t), "r == [%s for %s in %s if %s]" % (te(y), y, xs, pe(y)))
        parc = [("o resultado não é maior que %s" % xs, "len(r) <= len(%s)" % xs), ("com a lista vazia o resultado é []", "%s == []" % chamar("[]"))]
    elif t == "mapear":
        det = ("retorna %s com cada elemento %s trocado por ele%s" % (xs, desc_p, desc_t or " mesmo"),
               "r == [%s if %s else %s for %s in %s]" % (te(y), pe(y), y, y, xs))
        parc = [("o resultado tem o mesmo tamanho de %s" % xs, "len(r) == len(%s)" % xs), ("com a lista vazia o resultado é []", "%s == []" % chamar("[]"))]
    elif t in ("todos", "algum"):
        det = ("diz se %s os elementos de %s são %s" % ("todos" if t == "todos" else "algum dos", xs, desc_p),
               "r == %s([%s for %s in %s])" % ("all" if t == "todos" else "any", pe(y), y, xs))
        parc = [("o resultado é True ou False", "r == True or r == False"),
                ("com a lista vazia o resultado é %s" % (t == "todos"), "%s == %s" % (chamar("[]"), t == "todos"))]
    elif t == "soma_ate":
        det = ("retorna quantos elementos do início de %s%s cabem somados %s %s" % (xs, desc_t, "sem passar de" if p == "gt" else "ficando abaixo de", k),
               "r == ([%s for %s in range(len(%s)) if sum([%s for %s in %s[:%s + 1]]) %s %s] + [len(%s)])[0]" % (j, j, xs, te(y), y, xs, j, SIMB[p], k, xs))
        parc = [("o resultado fica entre 0 e len(%s)" % xs, "0 <= r and r <= len(%s)" % xs), ("com a lista vazia o resultado é 0", "%s == 0" % chamar("[]"))]
    elif t == "subidas":
        det = ("retorna quantas posições i ≥ 1 de %s têm %s[i] %s %s[i - 1] + %d" % (xs, xs, SIMB[p], xs, c["cs"]),
               "r == len([%s for %s in range(1, len(%s)) if %s[%s] %s %s[%s - 1] + %d])" % (j, j, xs, xs, j, SIMB[p], xs, j, c["cs"]))
        parc = [("o resultado fica entre 0 e len(%s) - 1" % xs, "0 <= r and r <= max(0, len(%s) - 1)" % xs),
                ("com a lista vazia o resultado é 0", "%s == 0" % chamar("[]"))]
    elif t == "limitar":
        det = ("retorna cada elemento de %s%s limitado ao intervalo [%s, %s]" % (xs, desc_t, k, m),
               "r == [min(max(%s, %s), %s) for %s in %s]" % (te(y), k, m, y, xs))
        parc = [("o resultado tem o mesmo tamanho de %s" % xs, "len(r) == len(%s)" % xs),
                ("se %s <= %s, todo valor do resultado está em [%s, %s]" % (k, m, k, m), "%s > %s or all([%s <= v and v <= %s for v in r])" % (k, m, k, m))]
    mk = lambda tx, ex: {"texto": tx, "codigo": _crit(n, fam, ex)}  # noqa: E731
    return mk(*det), [mk(*q) for q in parc]


# ------------------------------------------------------------------ entradas
def entrada(fam, r):
    a = []
    for q in parametros(fam):
        if q == "xs":
            a.append([r.randint(-6, 14) for _ in range(r.randint(0, 7))])
        else:
            a.append(r.choice((r.randint(-3, 12), r.randint(0, 6), 0, 1)))
    return a


def tipos(fam):
    return ["l" if q == "xs" else "i" for q in parametros(fam)]


# ------------------------------------------------------------------ espaço de candidatos C (o mesmo para todos os verificadores e sistemas)
def edicoes_unicas(sts):
    out = []
    for s in sts:
        for v in T9.VALORES:
            if T9.CLASSE_VALOR[v] != s["classe"] or v == s["atual"]:
                continue
            if s["classe"] == "const" and abs(int(v[1:]) - int(s["atual"][1:])) > 2:
                continue
            out.append({"sitio": s["i"], "valor": v})
    return out


def candidatos(sts):
    """C: todas as edições únicas tipadas (constantes ±2) e todos os pares delas em sítios distintos"""
    um = edicoes_unicas(sts)
    out = [{"decisao": "editar", "edicoes": [e]} for e in um]
    for a, b in itertools.combinations(um, 2):
        if a["sitio"] != b["sitio"]:
            out.append({"decisao": "editar", "edicoes": [a, b]})
    return out


# ------------------------------------------------------------------ gerador
NIVEIS = (("determinante", 45), ("parcial", 35), ("nenhuma", 20))
N_VIS, N_OCULTO, N_VALID = 4, 25, 400


def _nivel(r):
    x, acc = r.randrange(100), 0
    for nome, p in NIVEIS:
        acc += p
        if x < acc:
            return nome
    return NIVEIS[-1][0]


def _nomes(r, part, fam):
    n, usados = {}, set()
    for q in ("f", "xs", "k", "m", "d", "x", "i", "a", "s"):
        n[q] = pseudo11(r, part, usados); usados.add(n[q])
    return n


def _defeito(r, sts):
    """um sítio e um valor novo (constante ±1/±2) -> edição"""
    s = r.choice(sts)
    if s["classe"] == "const":
        v0 = int(s["atual"][1:])
        vs = [v for v in range(max(0, v0 - 2), min(10, v0 + 2) + 1) if v != v0]
        return {"sitio": s["i"], "valor": "k%d" % r.choice(vs)}
    return {"sitio": s["i"], "valor": r.choice([v for v in T9.VALORES if T9.CLASSE_VALOR[v] == s["classe"] and v != s["atual"]])}


def _plano_ouro(ref, sts_ref, dfeito, defeitos):
    """edições no código DEFEITUOSO que devolvem os tokens da referência (mesma linha, mesma ordem do sítio na linha)"""
    sts = T9.sitios(dfeito)
    eds = []
    for d in defeitos:
        s0 = sts_ref[d["sitio"]]
        ordem = [s for s in sts_ref if s["ln"] == s0["ln"]].index(s0)
        cand = [s for s in sts if s["ln"] == s0["ln"]]
        if len(cand) != len([s for s in sts_ref if s["ln"] == s0["ln"]]):
            return None, sts
        s1 = cand[ordem]
        if s1["classe"] != s0["classe"]:
            return None, sts
        eds.append({"sitio": s1["i"], "valor": s0["atual"]})
    p = {"decisao": "editar", "edicoes": sorted(eds, key=lambda e: e["sitio"])}
    return p, sts


def _sig(saidas):
    return json.dumps(saidas)


def tarefa(r, part, ident, fam, est):
    """-> (tarefa | None, motivo_de_descarte | None)"""
    c = _consts(r, fam)
    n = _nomes(r, part, fam)
    ref = referencia(fam, est, n, c)
    if SB.inseguro(ref):
        return None, "referencia_insegura"
    sts_ref = T9.sitios(ref)
    if len(sts_ref) < 2:
        return None, "poucos_sitios"
    nd = 1 if r.random() < 0.5 else 2
    defeitos = []
    for _ in range(40):
        d = _defeito(r, sts_ref)
        if all(d["sitio"] != x["sitio"] for x in defeitos):
            defeitos.append(d)
        if len(defeitos) == nd:
            break
    if len(defeitos) != nd:
        return None, "defeitos"
    dfeito = T9.aplicar_plano(ref, sts_ref, {"decisao": "editar", "edicoes": defeitos})
    ouro, sts = _plano_ouro(ref, sts_ref, dfeito, defeitos)
    if ouro is None or T9.aplicar_plano(dfeito, sts, ouro) != ref:
        return None, "plano_ouro"
    nome = n["f"]
    # entradas: candidatas a visíveis (fluxo da tarefa), ocultas (fluxo próprio), validação (fluxo próprio)
    rv = random.Random("%s|vis" % ident); ro = random.Random("%s|oculto" % ident); rx = random.Random("%s|valid" % ident)
    cand_vis = [entrada(fam, rv) for _ in range(40)]
    oc = []
    while len(oc) < N_OCULTO:
        a = entrada(fam, ro)
        if a not in oc:
            oc.append(a)
    val = [entrada(fam, rx) for _ in range(N_VALID)]
    parcial = [T9.aplicar_plano(ref, sts_ref, {"decisao": "editar", "edicoes": [d]}) for d in defeitos] if nd == 2 else []
    det, parc = criterios(fam, n, c)
    todos_c = [det["codigo"]] + [q["codigo"] for q in parc]
    exs = S11.executar([ref, dfeito] + parcial, nome, cand_vis + oc + val, todos_c)
    if any(e is None for e in exs):
        return None, "nao_executa"
    e_ref, e_def = exs[0], exs[1]
    nv = len(cand_vis)
    # validação adversarial dos critérios: a referência satisfaz todos em todas as entradas
    for b, q in enumerate([det] + parc):
        if any(v >> b & 1 for v in e_ref["violacoes"]):
            return None, "criterio_violado_pela_referencia:%d" % b
    if any(o.startswith("erro") for o in e_ref["saidas"]):
        return None, "referencia_com_erro"
    oc_ref = e_ref["saidas"][nv:nv + N_OCULTO]
    if len(set(oc_ref)) < 3 and not fam.startswith(("todos", "algum")):
        return None, "ocultos_degenerados"
    if e_def["saidas"][nv:nv + N_OCULTO] == oc_ref:
        return None, "defeito_invisivel_nos_ocultos"
    # visíveis: cada defeito precisa aparecer (o defeituoso e cada correção parcial falham em algum visível)
    livres = [i for i in range(nv) if cand_vis[i] not in oc]
    falhas = [[i for i in livres if e["saidas"][i] != e_ref["saidas"][i]] for e in [e_def] + list(exs[2:])]
    if any(not f for f in falhas):
        return None, "defeito_invisivel"
    vis = []
    for f in falhas:
        if not set(f) & set(vis):
            vis.append(r.choice(f))
    resto = [i for i in livres if i not in vis and cand_vis[i] not in [cand_vis[j] for j in vis]]
    r.shuffle(resto)
    vis += resto[:N_VIS - len(vis)]
    if len(vis) < N_VIS:
        return None, "visiveis"
    r.shuffle(vis)
    visivel = [[cand_vis[i], e_ref["saidas"][i]] for i in vis]
    nivel = _nivel(r)
    crits = [] if nivel == "nenhuma" else ([det] if nivel == "determinante" else []) + parc
    ids = []
    for q in crits:
        ids.append(("det" if q is det else "parc%d" % parc.index(q)))
    crits = [{"id": i, "texto": q["texto"], "codigo": q["codigo"]} for i, q in zip(ids, crits)]
    pedido = "A função %s deveria: %s. Ela falha em pelo menos um dos exemplos." % (nome, det["texto"])
    tipo = fam.split("|")[0]
    return {"versao": VERSAO, "id": ident, "particao": part, "familia": fam, "tipo": tipo, "estrutura": est, "ood": part.endswith("_ood"),
            "nome": nome, "params": [n[q] for q in parametros(fam)], "tipos": tipos(fam), "fonte": dfeito, "pedido": pedido,
            "criterios": crits, "nivel": nivel, "visivel": visivel,
            # ---- só o avaliador (o runtime nunca lê estes campos)
            "oculto": [[a, o] for a, o in zip(oc, oc_ref)], "referencia": ref, "plano_ouro": ouro, "n_defeitos": nd,
            "defeitos": [{"classe": sts_ref[d["sitio"]]["classe"], "de": sts_ref[d["sitio"]]["atual"], "para": d["valor"]} for d in defeitos],
            "criterio_det": {"texto": det["texto"], "codigo": det["codigo"]},
            "esqueleto": P.esqueleto(ref)}, None


CAMPOS_RUNTIME = ("id", "nome", "params", "tipos", "fonte", "pedido", "criterios", "visivel")


def visao_runtime(t):
    """o que o runtime e os sistemas podem ver"""
    return {k: t[k] for k in CAMPOS_RUNTIME}


def gerar_particao(part, n, semente, log=lambda *_: None):
    """-> (tarefas, descartes{motivo: n})"""
    fams = sorted(f for f in familias() if particao_familia(f) == part)
    if not fams:
        raise ValueError("sem famílias para %s" % part)
    r = random.Random("e11|%s|%d" % (part, semente))
    r.shuffle(fams)
    out, desc, i = [], {}, 0
    while len(out) < n:
        fam = fams[i % len(fams)]
        est = r.choice(ESTRUTURAS[fam.split("|")[0]])
        ident = "e11-%s-%d-%05d" % (part, semente, i)
        i += 1
        t, mot = tarefa(random.Random(ident), part, ident, fam, est)
        if t is None:
            desc[mot] = desc.get(mot, 0) + 1
            continue
        out.append(t)
        if len(out) % 100 == 0:
            log("  %s %d/%d" % (part, len(out), n))
    return out, desc


def hash_part(ts):
    return hashlib.sha256("\n".join(json.dumps(t, sort_keys=True, ensure_ascii=False) for t in ts).encode()).hexdigest()


def sem_vazamento(ds):
    """famílias, nomes e esqueletos disjuntos entre partições de avaliação e treino; ids únicos"""
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    ks = sorted(ds)
    for a, b in itertools.combinations(ks, 2):
        if fam[a] & fam[b]:
            erros.append("familias %s/%s: %d" % (a, b, len(fam[a] & fam[b])))
    nomes = {k: {x for t in v for x in [t["nome"]] + t["params"]} for k, v in ds.items()}
    for a, b in itertools.combinations(ks, 2):
        if GRUPO_NOMES[a] != GRUPO_NOMES[b] and nomes[a] & nomes[b]:
            erros.append("nomes %s/%s: %d" % (a, b, len(nomes[a] & nomes[b])))
    if "treino" in ds:
        esq = {t["esqueleto"] for k in ks if k != "treino" for t in ds[k]}
        x = sum(t["esqueleto"] in esq for t in ds["treino"])
        if x:
            erros.append("esqueletos treino/aval: %d" % x)
    ids = [t["id"] for v in ds.values() for t in v]
    if len(ids) != len(set(ids)):
        erros.append("ids repetidos")
    return erros

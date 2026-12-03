"""E12: gerador NOVO de tarefas de reparo cujo pedido descreve comportamento por propriedades observáveis e exemplos, sem nomear
operação, operador ou constante (docs/avaliacao/E12.md §2).

Programa: f(xs, k) com acumulador e laço for (sempre termina); família = agg|cond|post; sítios tipados (cmp, arit, minmax, resto, const).
Classes: determinada (exemplos+propriedades determinam dentro de C(D)), ambígua (rival R1 ∈ C(D) concorda com R0 no pedido; algum teste
de aceitação separa → dois mundos contrafactuais), insuficiente (nenhum teste separa → pedir contexto).
Os rótulos do avaliador (ocultos, validação, verdade, plano) ficam fora da visão do runtime (CAMPOS_RUNTIME)."""
import hashlib, json, random

VERSAO = "lia-e12-tarefas/1"
CMPS = (">", ">=", "<", "<=", "==", "!=")
ARITS = ("+", "-")
MINMAX = ("max", "min")
RESTOS = (0, 1)
CLASSES_SITIO = ("cmp", "arit", "minmax", "resto", "const")
PAPEIS = ("init", "cond", "upd", "post")
N_EX_CAND, N_G, N_OCULTOS, N_VAL, N_TESTES, MAX_EX = 40, 160, 25, 400, 6, 4
MIX = (("determinada", 0.30), ("ambigua", 0.50), ("insuficiente", 0.20))


def _rr(a, b):
    return lambda r: r.randint(a, b)


def _k(v):
    return lambda r: v


# (modelo com {} na ordem dos sítios, [(classe, papel, gerador do valor da referência, domínio de const)])
AGG_INIT = {"soma": ("{}", [("const", "init", _k(0), (-3, 5))]), "conta": ("{}", [("const", "init", _k(0), (-3, 5))]),
            "quadrados": ("{}", [("const", "init", _k(0), (-3, 5))]), "distancia": ("{}", [("const", "init", _k(0), (-3, 5))]),
            "maior": ("k", []), "menor": ("k", [])}
AGG_UPD = {"soma": ("acc {} x", [("arit", "upd", _k("+"), None)]),
           "conta": ("acc {} {}", [("arit", "upd", _k("+"), None), ("const", "upd", lambda r: r.choice((1, 1, 2)), (0, 4))]),
           "maior": ("{}(acc, x)", [("minmax", "upd", _k("max"), None)]),
           "menor": ("{}(acc, x)", [("minmax", "upd", _k("min"), None)]),
           "quadrados": ("acc {} x * x", [("arit", "upd", _k("+"), None)]),
           "distancia": ("acc {} abs(x {} k)", [("arit", "upd", _k("+"), None), ("arit", "upd", _k("-"), None)])}
COND = {"acima": ("x {} k", [("cmp", "cond", _k(">"), None)]),
        "abaixo": ("x {} k", [("cmp", "cond", _k("<"), None)]),
        "perto": ("k - {} {} x {} k + {}", [("const", "cond", _rr(1, 3), (0, 5)), ("cmp", "cond", _k("<="), None),
                                             ("cmp", "cond", _k("<="), None), ("const", "cond", _rr(1, 3), (0, 5))]),
        "par": ("x % 2 == {}", [("resto", "cond", _k(0), None)]),
        "impar": ("x % 2 == {}", [("resto", "cond", _k(1), None)]),
        "par_acima": ("x % 2 == {} and x {} k", [("resto", "cond", _k(0), None), ("cmp", "cond", _k(">"), None)]),
        "todos": ("True", [])}
POST = {"id": ("acc", []),
        "desloc": ("acc {} {}", [("arit", "post", _k("+"), None), ("const", "post", _rr(1, 5), (-3, 9))]),
        "limita": ("{}(acc, {})", [("minmax", "post", _k("min"), None), ("const", "post", _rr(3, 15), (0, 20))]),
        "escala": ("{} * acc", [("const", "post", lambda r: r.choice((2, 3)), (0, 5))])}

AGGS_CONHECIDOS = ("soma", "conta", "maior", "quadrados")
AGG_NOVO = {"dev": "menor", "teste": "distancia"}
PARES_RESERVADOS = {"dev": {("perto", "limita"), ("par_acima", "desloc"), ("impar", "escala")},
                    "teste": {("perto", "escala"), ("par_acima", "limita"), ("abaixo", "desloc")}}
PARTICOES = ("treino", "validacao", "dev_conhecidas", "dev_novas", "dev_composicoes", "teste_conhecidas", "teste_novas", "teste_composicoes")
AVALIACAO = tuple(p for p in PARTICOES if p.startswith(("dev_", "teste_")))

PROPS = {"nunca_negativo": "O resultado nunca é negativo.",
         "acrescentar_nao_diminui": "Acrescentar um número à lista nunca diminui o resultado.",
         "acrescentar_nao_aumenta": "Acrescentar um número à lista nunca aumenta o resultado.",
         "k_nao_diminui": "Aumentar k em uma unidade nunca diminui o resultado.",
         "k_nao_aumenta": "Aumentar k em uma unidade nunca aumenta o resultado.",
         "sempre_par": "O resultado é sempre par.",
         "ate_tamanho": "O resultado nunca passa do tamanho da lista.",
         "aditiva": "O resultado da concatenação de duas listas é a soma dos resultados de cada lista menos o resultado da lista vazia."}
PROP_IDS = tuple(PROPS)

CAMPOS_RUNTIME = ("id", "grupo", "mundo", "particao", "familia", "sitios", "valores_d", "permitidos", "fonte_d", "pedido", "testes",
                  "esperados_testes", "semente_g")


# ------------------------------------------------------------------ famílias e partições
def familias():
    return ["%s|%s|%s" % (a, c, p) for a in AGG_UPD for c in COND for p in POST]


def particao_familias(part):
    res = PARES_RESERVADOS["dev"] | PARES_RESERVADOS["teste"]
    out = []
    for fam in familias():
        a, c, p = fam.split("|")
        if part in ("treino", "validacao", "dev_conhecidas", "teste_conhecidas"):
            ok = a in AGGS_CONHECIDOS and (c, p) not in res
        elif part == "dev_novas":
            ok = a == AGG_NOVO["dev"] and (c, p) not in PARES_RESERVADOS["teste"]
        elif part == "teste_novas":
            ok = a == AGG_NOVO["teste"] and (c, p) not in PARES_RESERVADOS["dev"]
        elif part == "dev_composicoes":
            ok = a in AGGS_CONHECIDOS and (c, p) in PARES_RESERVADOS["dev"]
        elif part == "teste_composicoes":
            ok = a in AGGS_CONHECIDOS and (c, p) in PARES_RESERVADOS["teste"]
        else:
            raise ValueError(part)
        if ok:
            out.append(fam)
    return out


# ------------------------------------------------------------------ programas
def esqueleto(fam):
    a, c, p = fam.split("|")
    it, isi = AGG_INIT[a]
    ut, usi = AGG_UPD[a]
    ct, csi = COND[c]
    pt, psi = POST[p]
    modelo = "\n".join(["def f(xs, k):", "    acc = " + it, "    for x in xs:", "        if " + ct + ":", "            acc = " + ut,
                        "    return " + pt])
    return modelo, isi + csi + usi + psi


def sitios_publicos(fam):
    return [{"i": i, "classe": s[0], "papel": s[1]} for i, s in enumerate(esqueleto(fam)[1])]


def render(fam, vals):
    return esqueleto(fam)[0].format(*vals)


def tokens_codigo(fam, vals):
    """tokens do código com o índice do token de cada sítio (para o ponteiro da rede)"""
    modelo = esqueleto(fam)[0]
    toks, pos = [], []
    partes = modelo.split("{}")
    for j, parte in enumerate(partes):
        toks += _tok(parte)
        if j < len(partes) - 1:
            pos.append(len(toks))
            toks.append(str(vals[j]))
    return toks, pos


def _tok(s):
    import re
    return re.findall(r"\n|[A-Za-z_]\w*|-?\d+|==|!=|<=|>=|[^\s]", s.replace("    ", " <ind> "))


def permitidos(classe, v, dominio):
    if classe == "cmp":
        return list(CMPS)
    if classe == "arit":
        return list(ARITS)
    if classe == "minmax":
        return list(MINMAX)
    if classe == "resto":
        return list(RESTOS)
    lo, hi = dominio
    return [v + d for d in (-2, -1, 0, 1, 2) if lo <= v + d <= hi]


def membros(vals_d, perms):
    """C(D) ∪ {D}: D, todas as edições únicas e todos os pares de edições em sítios distintos (tuplas de valores)"""
    base = tuple(vals_d)
    uni = [(i, v) for i in range(len(base)) for v in perms[i] if v != base[i]]
    out = [base]
    for i, v in uni:
        m = list(base); m[i] = v; out.append(tuple(m))
    for a in range(len(uni)):
        for b in range(a + 1, len(uni)):
            if uni[a][0] != uni[b][0]:
                m = list(base); m[uni[a][0]] = uni[a][1]; m[uni[b][0]] = uni[b][1]; out.append(tuple(m))
    return out


_COMP = {}


def compilar(src):
    fn = _COMP.get(src)
    if fn is None:
        ns = {}
        exec(compile(src, "<e12>", "exec"), {"__builtins__": {"max": max, "min": min, "abs": abs}}, ns)
        fn = ns["f"]
        if len(_COMP) > 200000:
            _COMP.clear()
        _COMP[src] = fn
    return fn


def rodar(fn, xs, k):
    try:
        v = fn(list(xs), k)
    except Exception:
        return "erro"
    return v if type(v) is int else "erro"


# ------------------------------------------------------------------ entradas
def entrada(r):
    k = r.randint(-1, 6)
    n = r.choice((0, 1, 2, 3, 3, 4, 4, 5, 5, 6, 7))
    return (tuple(k + r.randint(-2, 2) if r.random() < 0.5 else r.randint(-4, 10) for _ in range(n)), k)


def entradas(semente, n):
    r = random.Random(semente)
    return [entrada(r) for _ in range(n)]


def casos_prop(semente, n=40):
    r = random.Random(semente + "|casos")
    base = [entrada(r) for _ in range(n)]
    return [(xs, k, r.randint(k - 3, k + 3), base[(i + 7) % n][0]) for i, (xs, k) in enumerate(base)]


def checar_prop(p, fn, casos):
    for xs, k, y, ys in casos:
        a = rodar(fn, xs, k)
        if a == "erro":
            return False
        if p == "nunca_negativo":
            ok = a >= 0
        elif p in ("acrescentar_nao_diminui", "acrescentar_nao_aumenta"):
            b = rodar(fn, xs + (y,), k)
            ok = b != "erro" and (b >= a if p == "acrescentar_nao_diminui" else b <= a)
        elif p in ("k_nao_diminui", "k_nao_aumenta"):
            b = rodar(fn, xs, k + 1)
            ok = b != "erro" and (b >= a if p == "k_nao_diminui" else b <= a)
        elif p == "sempre_par":
            ok = a % 2 == 0
        elif p == "ate_tamanho":
            ok = a <= len(xs)
        elif p == "aditiva":
            b, c, e = rodar(fn, ys, k), rodar(fn, xs + ys, k), rodar(fn, (), k)
            ok = "erro" not in (b, c, e) and c == a + b - e
        else:
            raise ValueError(p)
        if not ok:
            return False
    return True


def texto_pedido(props, exemplos):
    linhas = ["Comportamento esperado de f(xs, k):"] + ["- " + PROPS[p] for p in props] + ["Exemplos:"]
    linhas += ["- f(%s, %d) == %s" % (list(xs), k, y) for xs, k, y in exemplos]
    return "\n".join(linhas)


# ------------------------------------------------------------------ tabela de comportamento (usada pelo gerador e pelo runtime)
class Tabela:
    """saídas de todos os membros de C(D) em X (lista de entradas) e classe de comportamento de cada membro"""

    def __init__(self, fam, vals_d, perms, X):
        self.fam, self.X = fam, X
        self.mems = membros(vals_d, perms)
        self.idx = {m: i for i, m in enumerate(self.mems)}
        self.out = []
        for m in self.mems:
            fn = compilar(render(fam, m))
            self.out.append(tuple(rodar(fn, xs, k) for xs, k in X))
        cl = {}
        self.cls = [cl.setdefault(o, len(cl)) for o in self.out]


def _sem(*p):
    return "|".join(str(x) for x in p)


def _escolhe_classe(r):
    x, acc = r.random(), 0.0
    for c, p in MIX:
        acc += p
        if x < acc:
            return c
    return MIX[-1][0]


def gerar_grupo(r, part, fam, gid):
    """um grupo = 1 mundo (determinada) ou 2 mundos com o mesmo código/pedido/testes (ambígua, insuficiente). Retorna (mundos, motivo)."""
    modelo, sts = esqueleto(fam)
    if len(sts) < 2:
        return None, "poucos_sitios"
    r0 = tuple(g(r) for _, _, g, _ in sts)
    nd = r.choice((1, 2))
    sit = r.sample(range(len(sts)), nd)
    d = list(r0)
    for i in sit:
        d[i] = r.choice([v for v in permitidos(sts[i][0], r0[i], sts[i][3]) if v != r0[i]])
    d = tuple(d)
    perms = [permitidos(sts[i][0], d[i], sts[i][3]) for i in range(len(sts))]
    Xc = entradas(_sem("e12", "ex", gid), N_EX_CAND)
    sg = _sem("e12", "G", gid)
    G = entradas(sg, N_G)
    tab = Tabela(fam, d, perms, Xc + G)
    if r0 not in tab.idx:
        return None, "referencia_fora_de_C"
    i0, iD = tab.idx[r0], tab.idx[d]
    if tab.cls[i0] == tab.cls[iD]:
        return None, "defeito_invisivel"
    nx = len(Xc)
    o0, oD = tab.out[i0], tab.out[iD]
    classe = _escolhe_classe(r)
    casos = casos_prop(sg)
    casos_v = casos_prop(_sem("e12", "Gv", gid), 120)
    i1 = None
    if classe != "determinada":
        cand = [i for i in range(len(tab.mems)) if tab.cls[i] not in (tab.cls[i0], tab.cls[iD])
                and any(tab.out[i][x] == o0[x] != oD[x] for x in range(nx))]
        if classe == "ambigua":
            cand = [i for i in cand if any(tab.out[i][x] != o0[x] for x in range(nx))]
        else:
            cand = [i for i in cand if sum(tab.out[i][x] == o0[x] for x in range(nx)) >= MAX_EX + N_TESTES]
        if not cand:
            return None, "sem_rival_" + classe
        i1 = r.choice(cand)
    verdades = [i0] if i1 is None else [i0, i1]
    fns = [compilar(render(fam, tab.mems[i])) for i in verdades]
    valem = [p for p in PROP_IDS if all(checar_prop(p, fn, casos) and checar_prop(p, fn, casos_v) for fn in fns)]
    props = sorted(r.sample(valem, min(len(valem), r.choice((0, 1, 1, 2, 2)))))
    pok = [all(checar_prop(p, compilar(render(fam, m)), casos) for p in props) for m in tab.mems]
    if not all(pok[i] for i in verdades):
        return None, "propriedade_inconsistente"
    alvo_cls = {tab.cls[i] for i in verdades}
    concordam = [x for x in range(nx) if all(tab.out[i][x] == o0[x] for i in verdades)]
    falha_d = [x for x in concordam if oD[x] != o0[x]]
    if not falha_d:
        return None, "d_passa_no_pedido"
    ex = [r.choice(falha_d)]

    def viva(exs, tst=(), esp=None):
        return [i for i in range(len(tab.mems)) if pok[i] and all(tab.out[i][x] == o0[x] for x in exs)
                and all(tab.out[i][x] == esp[x] for x in tst)]

    while len(ex) < MAX_EX:
        V = viva(ex)
        rivais = {tab.cls[i] for i in V} - alvo_cls
        if not rivais:
            break
        sc = []
        for x in concordam:
            if x in ex:
                continue
            mortos = len({tab.cls[i] for i in V if tab.out[i][x] != o0[x]} & rivais)
            sc.append((mortos, r.random(), x))
        sc.sort(reverse=True)
        if not sc or sc[0][0] == 0:
            break
        ex.append(sc[0][2])
    if len(ex) < 2:
        resto = [x for x in concordam if x not in ex]
        if not resto:
            return None, "poucos_exemplos"
        ex.append(r.choice(resto))
    V = viva(ex)
    if classe == "determinada" and {tab.cls[i] for i in V} != alvo_cls:
        return None, "nao_determinada"
    livres = [x for x in range(nx) if x not in ex]
    if classe == "insuficiente":
        livres = [x for x in livres if tab.out[i1][x] == o0[x]]
    tst = []
    if classe == "ambigua":
        sep = [x for x in livres if tab.out[i1][x] != o0[x]]
        if not sep:
            return None, "sem_teste_separador"
        tst.append(r.choice(sep))
    for _ in range(N_TESTES):
        if len(tst) >= N_TESTES or classe == "determinada":
            break
        # testes que matam rivais restantes nos dois mundos
        restos = set()
        for v in verdades:
            ov = tab.out[v]
            Vw = [i for i in V if all(tab.out[i][x] == ov[x] for x in tst)]
            restos |= {tab.cls[i] for i in Vw} - alvo_cls
        if not restos:
            break
        sc = sorted(((len({tab.cls[i] for i in V if tab.cls[i] in restos and tab.out[i][x] != o0[x]}), r.random(), x)
                     for x in livres if x not in tst), reverse=True)
        if not sc or sc[0][0] == 0:
            break
        tst.append(sc[0][2])
    resto = [x for x in livres if x not in tst]
    if len(resto) < N_TESTES - len(tst):
        return None, "poucas_entradas_livres"
    tst += r.sample(resto, N_TESTES - len(tst))
    r.shuffle(tst)
    # cada mundo precisa ficar determinado (ou, na insuficiente, indeterminado) ao revelar TODOS os testes
    for v in verdades:
        ov = tab.out[v]
        Vf = [i for i in V if all(tab.out[i][x] == ov[x] for x in tst)]
        cf = {tab.cls[i] for i in Vf}
        if classe == "insuficiente" and len(cf) < 2:
            return None, "insuficiente_resolvida"
        if classe != "insuficiente" and len(cf) != 1:
            return None, "nao_resolvivel"
    exemplos = [(list(Xc[x][0]), Xc[x][1], o0[x]) for x in ex]
    ocultos_x = entradas(_sem("e12", "oculto", gid), N_OCULTOS)
    val_x = entradas(_sem("e12", "val", gid), N_VAL)
    mundos = []
    for w, v in enumerate(verdades):
        vt = tab.mems[v]
        fn = compilar(render(fam, vt))
        mundos.append({
            "id": "%s-m%d" % (gid, w), "grupo": gid, "mundo": w, "particao": part, "familia": fam, "classe": classe, "n_defeitos": nd,
            "sitios": sitios_publicos(fam), "valores_d": list(d), "permitidos": perms, "fonte_d": render(fam, d),
            "pedido": {"propriedades": props, "exemplos": exemplos, "texto": texto_pedido(props, exemplos)},
            "testes": [(list(Xc[x][0]), Xc[x][1]) for x in tst], "esperados_testes": [tab.out[v][x] for x in tst], "semente_g": sg,
            "verdade": list(vt), "fonte_verdade": render(fam, vt), "plano_ouro": {str(i): vt[i] for i in range(len(d)) if vt[i] != d[i]},
            "ocultos": [(list(xs), k, rodar(fn, xs, k)) for xs, k in ocultos_x],
            "validacao": [(list(xs), k, rodar(fn, xs, k)) for xs, k in val_x],
            "referencia_fonte": render(fam, r0)})
    return mundos, None


def visao_runtime(t):
    return {k: t[k] for k in CAMPOS_RUNTIME}


def hash_lista(ts):
    h = hashlib.sha256()
    for t in ts:
        h.update(json.dumps(t, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()

"""E13: gerador NOVO de tarefas de reparo em Python e JavaScript (docs/avaliacao/E13.md §2).

- Famílias semânticas agg|cond|post; forma variada (nomes, laço for-each ou por índice); JavaScript executado de verdade pelo node.
- Pedido por propriedades observáveis + exemplos; testes de aceitação que reprovam D e passam na verdade do mundo.
- Pares simétricos: R1 é uma variante NATURAL de R0 (um sítio, valor que o gerador da família também produziria); ordem dos mundos sorteada.
- Rótulos do avaliador (ocultos, validação, verdade, plano) ficam fora de CAMPOS_RUNTIME."""
import hashlib, json, os, random, re, subprocess, tempfile

from . import e12_tarefas as T12

VERSAO = "lia-e13-tarefas/1"
CMPS, ARITS, MINMAX, RESTOS = T12.CMPS, T12.ARITS, T12.MINMAX, T12.RESTOS
CLASSES_SITIO, PAPEIS = T12.CLASSES_SITIO, ("init", "cond", "upd", "post", "padrao")
LINGUAGENS = ("py", "js")
N_EX_CAND, N_G, N_OCULTOS, N_VAL, N_TESTES, MAX_EX = 40, 160, 25, 400, 6, 4
N_CASOS = 40
MIX = (("determinada", 0.30), ("ambigua", 0.50), ("insuficiente", 0.20))
NOMES = {"f": ("f", "calc", "proc", "avaliar", "h"), "xs": ("xs", "items", "vals", "arr", "nums"), "k": ("k", "t", "lim", "ref", "alvo"),
         "acc": ("acc", "r", "res", "out", "tmp"), "x": ("x", "v", "e", "it"), "i": ("i", "j", "idx")}
PROPS, PROP_IDS = T12.PROPS, T12.PROP_IDS

AGGS = ("soma", "conta", "maior", "menor", "quadrados", "distancia", "primeiro")
CONDS = ("acima", "abaixo", "perto", "par", "impar", "par_acima", "todos")
POSTS = ("id", "desloc", "limita", "escala")
AGGS_CONHECIDOS = ("soma", "conta", "maior", "quadrados", "primeiro")
AGG_NOVO = {"dev": "menor", "teste": "distancia"}
PARES_RESERVADOS = {"dev": {("perto", "limita"), ("par_acima", "desloc"), ("impar", "escala")},
                    "teste": {("perto", "escala"), ("par_acima", "limita"), ("abaixo", "desloc")}}
PARTICOES = ("treino", "validacao", "dev_ind", "dev_ood", "teste_ind", "teste_ood")
AVALIACAO = ("dev_ind", "dev_ood", "teste_ind", "teste_ood")
CAMPOS_RUNTIME = ("id", "grupo", "mundo", "particao", "familia", "linguagem", "sitios", "valores_d", "permitidos", "fonte_d", "nomes", "estilo",
                  "pedido", "testes", "esperados_testes", "semente_g")


# ------------------------------------------------------------------ famílias e partições
def familias():
    return ["%s|%s|%s" % (a, c, p) for a in AGGS for c in CONDS for p in POSTS if a != "primeiro" or p == "id"]


def _val(fam):
    return int(hashlib.sha256(("e13|val|" + fam).encode()).hexdigest(), 16) % 100 < 15


def particao_familias(part):
    res = PARES_RESERVADOS["dev"] | PARES_RESERVADOS["teste"]
    out = []
    for fam in familias():
        a, c, p = fam.split("|")
        conhecida = a in AGGS_CONHECIDOS and (c, p) not in res
        if part in ("treino", "dev_ind", "teste_ind"):
            ok = conhecida and not _val(fam)
        elif part == "validacao":
            ok = conhecida and _val(fam)
        elif part == "dev_ood":
            ok = (a == AGG_NOVO["dev"] and (c, p) not in PARES_RESERVADOS["teste"]) or (a in AGGS_CONHECIDOS and (c, p) in PARES_RESERVADOS["dev"])
        elif part == "teste_ood":
            ok = (a == AGG_NOVO["teste"] and (c, p) not in PARES_RESERVADOS["dev"]) or (a in AGGS_CONHECIDOS and (c, p) in PARES_RESERVADOS["teste"])
        else:
            raise ValueError(part)
        if ok:
            out.append(fam)
    return out


# ------------------------------------------------------------------ programas
def _rr(a, b):
    return (lambda r: r.randint(a, b)), list(range(a, b + 1))


def _k(v, nat=None):
    return (lambda r: v), (nat or [v])


def componentes(fam, lang, n):
    """(texto com § por sítio, [(classe, papel, gerador, naturais, domínio)]) de cada parte"""
    a, c, p = fam.split("|")
    X, K, A = n["x"], n["k"], n["acc"]
    js = lang == "js"
    E = " && " if js else " and "
    EQ = "===" if js else "=="
    ABS = "Math.abs" if js else "abs"
    cmpg = lambda v, nat: ("cmp",) + _k(v, nat) + (None,)  # noqa: E731
    cond = {"acima": ("%s § %s" % (X, K), [("cmp", "cond") + cmpg(">", [">", ">="])[1:]]),
            "abaixo": ("%s § %s" % (X, K), [("cmp", "cond") + cmpg("<", ["<", "<="])[1:]]),
            "perto": ("%s - § § %s%s%s § %s + §" % (K, X, E, X, K), [("const", "cond") + _rr(1, 3) + ((0, 5),), ("cmp", "cond") + _k("<=", ["<", "<="]) + (None,),
                                                                    ("cmp", "cond") + _k("<=", ["<", "<="]) + (None,), ("const", "cond") + _rr(1, 3) + ((0, 5),)]),
            "par": ("%s %% 2 %s §" % (X, EQ), [("resto", "cond") + _k(0) + (None,)]),
            "impar": ("%s %% 2 %s §" % (X, EQ), [("resto", "cond") + _k(1) + (None,)]),
            "par_acima": ("%s %% 2 %s §%s%s § %s" % (X, EQ, E, X, K), [("resto", "cond") + _k(0) + (None,), ("cmp", "cond") + _k(">", [">", ">="]) + (None,)]),
            "todos": ("true" if js else "True", [])}[c]
    zero = [("const", "init") + _k(0, [0]) + ((-3, 5),)]
    init = {"soma": ("%s = §" % A, zero), "conta": ("%s = §" % A, zero), "quadrados": ("%s = §" % A, zero), "distancia": ("%s = §" % A, zero),
            "maior": ("%s = %s" % (A, K), []), "menor": ("%s = %s" % (A, K), []), "primeiro": (None, [])}[a]
    mm = lambda v: ("minmax", "upd") + _k(v) + (None,)  # noqa: E731
    upd = {"soma": ("%s = %s § %s" % (A, A, X), [("arit", "upd") + _k("+") + (None,)]),
           "conta": ("%s = %s § §" % (A, A), [("arit", "upd") + _k("+") + (None,), ("const", "upd", lambda r: r.choice((1, 1, 2)), [1, 2], (0, 4))]),
           "maior": ("%s = §(%s, %s)" % (A, A, X), [mm("max")]), "menor": ("%s = §(%s, %s)" % (A, A, X), [mm("min")]),
           "quadrados": ("%s = %s § %s * %s" % (A, A, X, X), [("arit", "upd") + _k("+") + (None,)]),
           "distancia": ("%s = %s § %s(%s § %s)" % (A, A, ABS, X, K), [("arit", "upd") + _k("+") + (None,), ("arit", "upd") + _k("-") + (None,)]),
           "primeiro": ("return %s" % X, [])}[a]
    if a == "primeiro":
        post = ("§", [("const", "padrao") + _rr(-1, 0) + ((-3, 5),)])
    else:
        post = {"id": (A, []), "desloc": ("%s § §" % A, [("arit", "post") + _k("+") + (None,), ("const", "post") + _rr(1, 5) + ((-3, 9),)]),
                "limita": ("§(%s, §)" % A, [("minmax", "post") + _k("min") + (None,), ("const", "post") + _rr(3, 15) + ((0, 20),)]),
                "escala": ("§ * %s" % A, [("const", "post", lambda r: r.choice((2, 3)), [2, 3], (0, 5))])}[p]
    return init, cond, upd, post


def esqueleto(fam, lang, n, estilo):
    init, cond, upd, post = componentes(fam, lang, n)
    F, XS, K, X, I = n["f"], n["xs"], n["k"], n["x"], n["i"]
    if lang == "py":
        L = ["def %s(%s, %s):" % (F, XS, K)]
        if init[0]:
            L.append("    " + init[0])
        if estilo == "indice":
            L += ["    for %s in range(len(%s)):" % (I, XS), "        %s = %s[%s]" % (X, XS, I)]
        else:
            L.append("    for %s in %s:" % (X, XS))
        L += ["        if %s:" % cond[0], "            " + upd[0], "    return " + post[0]]
    else:
        L = ["function %s(%s, %s) {" % (F, XS, K)]
        if init[0]:
            L.append("  let " + init[0] + ";")
        if estilo == "indice":
            L += ["  for (let %s = 0; %s < %s.length; %s++) {" % (I, I, XS, I), "    const %s = %s[%s];" % (X, XS, I)]
        else:
            L.append("  for (const %s of %s) {" % (X, XS))
        L += ["    if (%s) {" % cond[0], "      " + upd[0] + ";", "    }", "  }", "  return " + post[0] + ";", "}"]
    sts = init[1] + cond[1] + upd[1] + post[1]
    return "\n".join(L), [{"classe": s[0], "papel": s[1], "gerador": s[2], "naturais": s[3], "dominio": s[4]} for s in sts]


def _valor_txt(classe, v, lang):
    if lang == "js" and classe == "cmp":
        return {"==": "===", "!=": "!=="}.get(v, v)
    if lang == "js" and classe == "minmax":
        return "Math." + v
    return str(v)


def render(t_esq, sts, vals, lang):
    partes = t_esq.split("§")
    out = partes[0]
    for j, v in enumerate(vals):
        out += _valor_txt(sts[j]["classe"], v, lang) + partes[j + 1]
    return out


def _tok(s):
    return re.findall(r"\n|[A-Za-z_]\w*(?:\.\w+)?|-?\d+|===|!==|==|!=|<=|>=|&&|\+\+|[^\s]", s.replace("    ", " <ind> ").replace("  ", " <ind2> "))


def tokens_codigo(t_esq, sts, vals, lang, nomes):
    """tokens do código (nomes anonimizados por papel) com o índice do token de cada sítio"""
    mapa = {nomes["f"]: "<f>", nomes["xs"]: "<xs>", nomes["k"]: "<k>", nomes["acc"]: "<acc>", nomes["x"]: "<x>", nomes["i"]: "<i>"}
    partes = t_esq.split("§")
    toks, pos = [], []
    for j, parte in enumerate(partes):
        toks += [mapa.get(w, w) for w in _tok(parte)]
        if j < len(partes) - 1:
            pos.append(len(toks))
            toks.append(_valor_txt(sts[j]["classe"], vals[j], lang))
    return toks, pos


def permitidos(s, v):
    return T12.permitidos(s["classe"], v, s["dominio"])


membros = T12.membros


# ------------------------------------------------------------------ execução
_COMP = {}


def _py_fn(src, nome):
    fn = _COMP.get(src)
    if fn is None:
        ns = {}
        exec(compile(src, "<e13>", "exec"), {"__builtins__": {"max": max, "min": min, "abs": abs, "range": range, "len": len}}, ns)
        fn = ns[nome]
        if len(_COMP) > 200000:
            _COMP.clear()
        _COMP[src] = fn
    return fn


_JS_HARNESS = """const FS = [%s];
const X = %s;
const out = FS.map(f => X.map(a => { try { const v = f(a[0].slice(), a[1]); return Number.isInteger(v) ? (v === 0 ? 0 : v) : "erro"; } catch (e) { return "erro"; } }));
process.stdout.write(JSON.stringify(out));
"""


def executar(fontes, nome, lang, X):
    """saídas de cada fonte em cada entrada (xs, k); 'erro' para exceção ou não inteiro"""
    if lang == "py":
        res = []
        for src in fontes:
            fn = _py_fn(src, nome)
            linha = []
            for xs, k in X:
                try:
                    v = fn(list(xs), k)
                    linha.append(v if type(v) is int else "erro")
                except Exception:
                    linha.append("erro")
            res.append(linha)
        return res
    fs = ",\n".join("(function(){ %s\nreturn %s; })()" % (s, nome) for s in fontes)
    prog = _JS_HARNESS % (fs, json.dumps([[list(xs), k] for xs, k in X]))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(prog)
        cam = f.name
    try:
        p = subprocess.run(["node", cam], capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            raise RuntimeError("node falhou: " + p.stderr[:500])
        return json.loads(p.stdout)
    finally:
        os.unlink(cam)


# ------------------------------------------------------------------ entradas e propriedades
entrada, entradas = T12.entrada, T12.entradas


def casos_prop(semente, n=N_CASOS):
    return T12.casos_prop(semente, n)


def entradas_prop(casos):
    out = []
    for xs, k, y, ys in casos:
        out += [(xs, k), (xs + (y,), k), (xs, k + 1), (ys, k), (xs + ys, k), ((), k)]
    return out


def props_de_saidas(saidas, casos):
    """dict prop -> bool a partir das saídas nas entradas_prop (6 por caso, na ordem)"""
    res = {}
    for p in PROP_IDS:
        ok = True
        for i, (xs, k, y, ys) in enumerate(casos):
            a, b_y, b_k, b_ys, c, e = saidas[6 * i: 6 * i + 6]
            if a == "erro":
                ok = False
            elif p == "nunca_negativo":
                ok = a >= 0
            elif p == "acrescentar_nao_diminui":
                ok = b_y != "erro" and b_y >= a
            elif p == "acrescentar_nao_aumenta":
                ok = b_y != "erro" and b_y <= a
            elif p == "k_nao_diminui":
                ok = b_k != "erro" and b_k >= a
            elif p == "k_nao_aumenta":
                ok = b_k != "erro" and b_k <= a
            elif p == "sempre_par":
                ok = a % 2 == 0
            elif p == "ate_tamanho":
                ok = a <= len(xs)
            elif p == "aditiva":
                ok = "erro" not in (b_ys, c, e) and c == a + b_ys - e
            if not ok:
                break
        res[p] = ok
    return res


texto_pedido = T12.texto_pedido


# ------------------------------------------------------------------ tabela de comportamento
class Tabela:
    """saídas de todos os membros de C(D) em X = exemplos/candidatos + G + entradas de propriedade; classes e propriedades por membro"""

    def __init__(self, t_esq, sts, lang, nome, vals_d, perms, Xc, G, casos):
        self.mems = membros(vals_d, perms)
        self.idx = {m: i for i, m in enumerate(self.mems)}
        self.nx, self.ng = len(Xc), len(G)
        Xp = entradas_prop(casos)
        X = list(Xc) + list(G) + Xp
        fontes = [render(t_esq, sts, m, lang) for m in self.mems]
        outs = executar(fontes, nome, lang, X)
        nb = self.nx + self.ng
        self.out = [tuple(o[:nb]) for o in outs]
        self.props = [props_de_saidas(o[nb:], casos) for o in outs]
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
    lang = r.choice(LINGUAGENS)
    estilo = r.choice(("foreach", "indice"))
    nomes = {k: r.choice(v) for k, v in NOMES.items()}
    t_esq, sts = esqueleto(fam, lang, nomes, estilo)
    if len(sts) < 2:
        return None, "poucos_sitios"
    r0 = tuple(s["gerador"](r) for s in sts)
    nd = r.choice((1, 2))
    d = list(r0)
    for i in r.sample(range(len(sts)), nd):
        d[i] = r.choice([v for v in permitidos(sts[i], r0[i]) if v != r0[i]])
    d = tuple(d)
    perms = [permitidos(sts[i], d[i]) for i in range(len(sts))]
    Xc = entradas(_sem("e13", "ex", gid), N_EX_CAND)
    sg = _sem("e13", "G", gid)
    G = entradas(sg, N_G)
    casos = casos_prop(sg)
    tab = Tabela(t_esq, sts, lang, nomes["f"], d, perms, Xc, G, casos)
    if r0 not in tab.idx:
        return None, "referencia_fora_de_C"
    i0, iD = tab.idx[r0], tab.idx[d]
    if tab.cls[i0] == tab.cls[iD]:
        return None, "defeito_invisivel"
    nx = len(Xc)
    o0, oD = tab.out[i0], tab.out[iD]
    classe = _escolhe_classe(r)
    i1 = None
    if classe != "determinada":
        # R1: variante natural de R0 (um sítio, valor natural da família), dentro de C(D)
        nat = []
        for s in range(len(sts)):
            for v in sts[s]["naturais"]:
                if v != r0[s]:
                    m = list(r0); m[s] = v; m = tuple(m)
                    if m in tab.idx and tab.cls[tab.idx[m]] not in (tab.cls[i0], tab.cls[iD]):
                        nat.append(tab.idx[m])
        cand = [i for i in nat if any(tab.out[i][x] == o0[x] != oD[x] for x in range(nx))]
        if classe == "ambigua":
            cand = [i for i in cand if any(tab.out[i][x] != o0[x] and oD[x] not in (o0[x], tab.out[i][x]) for x in range(nx))]
        else:
            cand = [i for i in cand if sum(tab.out[i][x] == o0[x] != oD[x] for x in range(nx)) >= MAX_EX + N_TESTES]
        if not cand:
            return None, "sem_rival_natural_" + classe
        i1 = r.choice(cand)
    verdades = [i0] if i1 is None else [i0, i1]
    # propriedades: valem para todas as verdades nos casos do runtime e em 120 casos de validação adversarial
    casos_v = casos_prop(_sem("e13", "Gv", gid), 120)
    pv = executar([render(t_esq, sts, tab.mems[i], lang) for i in verdades], nomes["f"], lang, entradas_prop(casos_v))
    valem = [p for p in PROP_IDS if all(tab.props[i][p] for i in verdades) and all(props_de_saidas(o, casos_v)[p] for o in pv)]
    props = sorted(r.sample(valem, min(len(valem), r.choice((0, 1, 1, 2, 2)))))
    pok = [all(tab.props[i][p] for p in props) for i in range(len(tab.mems))]
    alvo_cls = {tab.cls[i] for i in verdades}
    concordam = [x for x in range(nx) if all(tab.out[i][x] == o0[x] for i in verdades)]
    falha_d = [x for x in concordam if oD[x] != o0[x]]
    if not falha_d:
        return None, "d_passa_no_pedido"
    ex = [r.choice(falha_d)]

    def viva(exs):
        return [i for i in range(len(tab.mems)) if pok[i] and all(tab.out[i][x] == o0[x] for x in exs)]

    while len(ex) < MAX_EX:
        V = viva(ex)
        rivais = {tab.cls[i] for i in V} - alvo_cls
        if not rivais:
            break
        sc = sorted(((len({tab.cls[i] for i in V if tab.out[i][x] != o0[x]} & rivais), r.random(), x) for x in concordam if x not in ex), reverse=True)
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
    # testes: cada um reprova D e passa na verdade de cada mundo
    livres = [x for x in range(nx) if x not in ex and all(tab.out[v][x] != oD[x] for v in verdades)]
    if classe == "insuficiente":
        livres = [x for x in livres if tab.out[i1][x] == o0[x]]
    tst = []
    if classe == "ambigua":
        sep = [x for x in livres if tab.out[i1][x] != o0[x]]
        if not sep:
            return None, "sem_teste_separador"
        tst.append(r.choice(sep))
    while len(tst) < N_TESTES and classe != "determinada":
        restos = set()
        for v in verdades:
            Vw = [i for i in V if all(tab.out[i][x] == tab.out[v][x] for x in tst)]
            restos |= {tab.cls[i] for i in Vw} - alvo_cls
        if not restos:
            break
        sc = sorted(((len({tab.cls[i] for i in V if tab.cls[i] in restos and tab.out[i][x] != o0[x]}), r.random(), x) for x in livres if x not in tst),
                    reverse=True)
        if not sc or sc[0][0] == 0:
            break
        tst.append(sc[0][2])
    resto = [x for x in livres if x not in tst]
    if len(resto) < N_TESTES - len(tst):
        return None, "poucas_entradas_que_reprovam_d"
    tst += r.sample(resto, N_TESTES - len(tst))
    r.shuffle(tst)
    for v in verdades:
        Vf = [i for i in V if all(tab.out[i][x] == tab.out[v][x] for x in tst)]
        cf = {tab.cls[i] for i in Vf}
        if classe == "insuficiente" and len(cf) < 2:
            return None, "insuficiente_resolvida"
        if classe != "insuficiente" and len(cf) != 1:
            return None, "nao_resolvivel"
    exemplos = [(list(Xc[x][0]), Xc[x][1], o0[x]) for x in ex]
    ocultos_x = entradas(_sem("e13", "oculto", gid), N_OCULTOS)
    val_x = entradas(_sem("e13", "val", gid), N_VAL)
    ordem = list(range(len(verdades)))
    r.shuffle(ordem)
    fontes_v = [render(t_esq, sts, tab.mems[v], lang) for v in verdades]
    sai = executar(fontes_v, nomes["f"], lang, ocultos_x + val_x)
    sts_pub = [{"i": i, "classe": s["classe"], "papel": s["papel"]} for i, s in enumerate(sts)]
    mundos = []
    for w, vi in enumerate(ordem):
        v = verdades[vi]
        vt = tab.mems[v]
        so = sai[vi]
        mundos.append({
            "id": "%s-m%d" % (gid, w), "grupo": gid, "mundo": w, "particao": part, "familia": fam, "linguagem": lang, "estilo": estilo, "nomes": nomes,
            "classe": classe, "n_defeitos": nd, "verdade_e_referencia": vi == 0,
            "sitios": sts_pub, "valores_d": list(d), "permitidos": perms, "fonte_d": render(t_esq, sts, d, lang),
            "pedido": {"propriedades": props, "exemplos": exemplos, "texto": texto_pedido(props, exemplos)},
            "testes": [(list(Xc[x][0]), Xc[x][1]) for x in tst], "esperados_testes": [tab.out[v][x] for x in tst], "semente_g": sg,
            "verdade": list(vt), "fonte_verdade": fontes_v[vi], "plano_ouro": {str(i): vt[i] for i in range(len(d)) if vt[i] != d[i]},
            "ocultos": [(list(xs), k, y) for (xs, k), y in zip(ocultos_x, so[:N_OCULTOS])],
            "validacao": [(list(xs), k, y) for (xs, k), y in zip(val_x, so[N_OCULTOS:])],
            "referencia_fonte": render(t_esq, sts, r0, lang)})
    return mundos, None


def esqueleto_tarefa(t):
    """reconstrói o esqueleto a partir da visão de runtime (família, linguagem, nomes, estilo)"""
    return esqueleto(t["familia"], t["linguagem"], t["nomes"], t["estilo"])


def visao_runtime(t):
    return {k: t[k] for k in CAMPOS_RUNTIME}


def hash_lista(ts):
    h = hashlib.sha256()
    for t in ts:
        h.update(json.dumps(t, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()

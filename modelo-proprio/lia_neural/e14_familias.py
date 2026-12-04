"""E14: 22 estruturas de programa com variantes (docs/avaliacao/E14.md §3). Cada estrutura devolve (função IR, assinatura, rótulo da
variante). A reserva por partição é por ESTRUTURA inteira; a unidade estatística é a subfamília estrutura|variante."""
import random

V = lambda n: ["var", n]  # noqa: E731
I = lambda v: ["int", v]  # noqa: E731
B = lambda op, a, b: ["bin", op, a, b]  # noqa: E731
C = lambda op, a, b: ["cmp", op, a, b]  # noqa: E731
LEN = lambda x: ["call", "len", [x]]  # noqa: E731
IX = lambda a, i: ["idx", a, i]  # noqa: E731
SET = lambda n, e: ["set", n, e]  # noqa: E731
IF = lambda c, a, b=None: ["if", c, a, b or []]  # noqa: E731
RET = lambda e: ["ret", e]  # noqa: E731

LISTAS = ("xs", "items", "vals", "arr", "nums", "dados")
LISTAS2 = ("ys", "outros", "bs", "segunda")
KS = ("k", "t", "lim", "alvo", "ref")
ACC = ("acc", "total", "r", "res", "s", "soma")
CNT = ("c", "cnt", "conta", "n_ok")
IDX = ("i", "j", "p", "pos")
OUT = ("out", "saida", "lst", "acum")
FNS = ("f", "calc", "proc", "avaliar", "resolver", "computa")


def _nomes(r, *pools):
    usados, out = set(), []
    for p in pools:
        c = [x for x in p if x not in usados]
        n = r.choice(c)
        usados.add(n); out.append(n)
    return out


def _cond(r, x, k):
    """condição sobre x (e k) com rótulo"""
    v = r.choice(("acima", "abaixo", "par", "impar", "diferente", "perto"))
    c = {"acima": C(">", x, V(k)), "abaixo": C("<", x, V(k)), "par": C("==", B("%", x, I(2)), I(0)), "impar": C("==", B("%", x, I(2)), I(1)),
         "diferente": C("!=", x, V(k)), "perto": C("<=", ["call", "abs", [B("-", x, V(k))]], I(r.choice((1, 2))))}[v]
    return c, v


def _fn(r, params, corpo):
    return {"nome": r.choice(FNS), "params": params, "corpo": corpo}


# ------------------------------------------------------------------ treino
def soma_filtrada(r):
    xs, k, a, x = _nomes(r, LISTAS, KS, ACC, ("x", "v", "e", "it"))
    cond, cv = _cond(r, V(x), k)
    tv = r.choice(("x", "quadrado", "um"))
    termo = {"x": V(x), "quadrado": B("*", V(x), V(x)), "um": I(1)}[tv]
    pv = r.choice(("id", "desloc", "limita"))
    ret = {"id": V(a), "desloc": B("+", V(a), I(r.randint(1, 4))), "limita": ["call", "min", [V(a), I(r.randint(8, 20))]]}[pv]
    corpo = [SET(a, I(0)), ["for", x, V(xs), [IF(cond, [SET(a, B("+", V(a), termo))])]], RET(ret)]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s-%s-%s" % (cv, tv, pv)


def conta_while(r):
    xs, k, c, i = _nomes(r, LISTAS, KS, CNT, IDX)
    cond, cv = _cond(r, IX(V(xs), V(i)), k)
    passo = r.choice((1, 1, 2))
    corpo = [SET(c, I(0)), SET(i, I(0)), ["while", C("<", V(i), LEN(V(xs))), [IF(cond, [SET(c, B("+", V(c), I(1)))]), SET(i, B("+", V(i), I(passo)))]],
             RET(V(c))]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s-p%d" % (cv, passo)


def maximo_indice(r):
    xs, m, i = _nomes(r, LISTAS, ("m", "best", "maior", "top"), IDX)
    op = r.choice((">", "<"))
    z = r.choice((0, -1))
    corpo = [IF(C("==", LEN(V(xs)), I(0)), [RET(I(z))]), SET(m, IX(V(xs), I(0))),
             ["range", i, I(1), LEN(V(xs)), [IF(C(op, IX(V(xs), V(i)), V(m)), [SET(m, IX(V(xs), V(i)))])]], RET(V(m))]
    return _fn(r, [[xs, "lista"]], corpo), "%s-z%d" % ("max" if op == ">" else "min", z)


def primeiro_indice(r):
    xs, k, i = _nomes(r, LISTAS, KS, IDX)
    cond, cv = _cond(r, IX(V(xs), V(i)), k)
    nf = r.choice((-1, 0))
    corpo = [["range", i, I(0), LEN(V(xs)), [IF(cond, [RET(V(i))])]], RET(I(nf))]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s-nf%d" % (cv, nf)


def todos_satisfazem(r):
    xs, k, x = _nomes(r, LISTAS, KS, ("x", "v", "e", "it"))
    cond, cv = _cond(r, V(x), k)
    if r.random() < 0.5:
        corpo = [["for", x, V(xs), [IF(["not", cond], [RET(["bool", False])])]], RET(["bool", True])]
        v = "todos"
    else:
        corpo = [["for", x, V(xs), [IF(cond, [RET(["bool", True])])]], RET(["bool", False])]
        v = "algum"
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s-%s" % (v, cv)


def pares_soma(r):
    xs, k, c, i, j = _nomes(r, LISTAS, KS, CNT, ("i", "a"), ("j", "b"))
    op = r.choice(("==", "<", ">"))
    comb = r.choice(("+", "-"))
    corpo = [SET(c, I(0)), ["range", i, I(0), LEN(V(xs)), [["range", j, B("+", V(i), I(1)), LEN(V(xs)),
                                                             [IF(C(op, B(comb, IX(V(xs), V(i)), IX(V(xs), V(j))), V(k)), [SET(c, B("+", V(c), I(1)))])]]]],
             RET(V(c))]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s%s" % (comb, op)


def filtra_transforma(r):
    xs, k, o, x = _nomes(r, LISTAS, KS, OUT, ("x", "v", "e", "it"))
    cond, cv = _cond(r, V(x), k)
    tv = r.choice(("dobro", "soma_k", "menos_k", "quadrado"))
    termo = {"dobro": B("*", V(x), I(2)), "soma_k": B("+", V(x), V(k)), "menos_k": B("-", V(x), V(k)), "quadrado": B("*", V(x), V(x))}[tv]
    corpo = [SET(o, ["lista"]), ["for", x, V(xs), [IF(cond, [["push", o, termo]])]], RET(V(o))]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "%s-%s" % (cv, tv)


def janela_max(r):
    xs, k, b, s, i, j = _nomes(r, LISTAS, ("k", "w", "tam"), ("best", "m", "maior"), ACC, ("i", "ini"), ("j", "q"))
    z = r.choice((0, -100))
    corpo = [SET(b, I(z)), SET(s, I(0)),
             ["range", i, I(0), B("+", B("-", LEN(V(xs)), V(k)), I(1)),
              [SET(s, I(0)), ["range", j, V(i), B("+", V(i), V(k)), [SET(s, B("+", V(s), IX(V(xs), V(j))))]], IF(C(">", V(s), V(b)), [SET(b, V(s))])]],
             RET(V(b))]
    return _fn(r, [[xs, "lista"], [k, "int"]], corpo), "z%d" % z


def maior_sequencia(r):
    xs, b, c, i = _nomes(r, LISTAS, ("best", "maior", "m"), ("cur", "atual", "run"), IDX)
    op = r.choice(("==", ">"))
    corpo = [IF(C("==", LEN(V(xs)), I(0)), [RET(I(0))]), SET(b, I(1)), SET(c, I(1)),
             ["range", i, I(1), LEN(V(xs)), [IF(C(op, IX(V(xs), V(i)), IX(V(xs), B("-", V(i), I(1)))), [SET(c, B("+", V(c), I(1)))], [SET(c, I(1))]),
                                              SET(b, ["call", "max", [V(b), V(c)]])]], RET(V(b))]
    return _fn(r, [[xs, "lista"]], corpo), "igual" if op == "==" else "cresce"


def produto_ate_zero(r):
    xs, p, x = _nomes(r, LISTAS, ("p", "prod", "r"), ("x", "v", "e", "it"))
    v = r.choice(("zero", "negativo"))
    pare = C("==", V(x), I(0)) if v == "zero" else C("<", V(x), I(0))
    if v == "zero":
        corpo = [SET(p, I(1)), ["for", x, V(xs), [IF(pare, [["break"]]), SET(p, B("*", V(p), V(x)))]], RET(V(p))]
    else:
        corpo = [SET(p, I(0)), ["for", x, V(xs), [IF(pare, [["break"]]), SET(p, B("+", V(p), V(x)))]], RET(V(p))]
    return _fn(r, [[xs, "lista"]], corpo), v


def soma_ponderada(r):
    xs, s, i = _nomes(r, LISTAS, ACC, IDX)
    if r.random() < 0.5:
        off = r.choice((0, 1))
        corpo = [SET(s, I(0)), ["range", i, I(0), LEN(V(xs)), [SET(s, B("+", V(s), B("*", B("+", V(i), I(off)), IX(V(xs), V(i)))))]], RET(V(s))]
        v = "peso%d" % off
    else:
        corpo = [SET(s, I(0)), ["range", i, I(0), LEN(V(xs)), [IF(C("==", B("%", V(i), I(2)), I(0)), [SET(s, B("+", V(s), IX(V(xs), V(i))))],
                                                                  [SET(s, B("-", V(s), IX(V(xs), V(i))))])]], RET(V(s))]
        v = "alterna"
    return _fn(r, [[xs, "lista"]], corpo), v


def acima_da_media(r):
    xs, t, c, x = _nomes(r, LISTAS, ("t", "tot", "soma"), CNT, ("x", "v", "e", "it"))
    op = r.choice((">", ">=", "<"))
    corpo = [IF(C("==", LEN(V(xs)), I(0)), [RET(I(0))]), SET(t, I(0)), SET(c, I(0)), ["for", x, V(xs), [SET(t, B("+", V(t), V(x)))]],
             ["for", x, V(xs), [IF(C(op, B("*", V(x), LEN(V(xs))), V(t)), [SET(c, B("+", V(c), I(1)))])]], RET(V(c))]
    return _fn(r, [[xs, "lista"]], corpo), op


# ------------------------------------------------------------------ validação
def conta_distintos(r):
    xs, m, c, x = _nomes(r, LISTAS, ("m", "vistos", "tab"), CNT, ("x", "v", "e", "it"))
    if r.random() < 0.5:
        corpo = [SET(m, ["mnew"]), SET(c, I(0)), ["for", x, V(xs), [IF(["not", ["mhas", V(m), V(x)]], [SET(c, B("+", V(c), I(1)))]), ["mset", V(m), V(x), I(1)]]],
                 RET(V(c))]
        v = "distintos"
    else:
        lim = r.choice((2, 3))
        corpo = [SET(m, ["mnew"]), SET(c, I(0)), ["for", x, V(xs), [["mset", V(m), V(x), B("+", ["mget", V(m), V(x), I(0)], I(1))],
                                                                    IF(C("==", ["mget", V(m), V(x), I(0)], I(lim)), [SET(c, B("+", V(c), I(1)))])]], RET(V(c))]
        v = "repetidos%d" % lim
    return _fn(r, [[xs, "lista"]], corpo), v


def prefixo_max(r):
    xs, o, b, x = _nomes(r, LISTAS, OUT, ("best", "m", "cur"), ("x", "v", "e", "it"))
    if r.random() < 0.5:
        fn = r.choice(("max", "min"))
        corpo = [SET(o, ["lista"]), IF(C("==", LEN(V(xs)), I(0)), [RET(V(o))]), SET(b, IX(V(xs), I(0))),
                 ["for", x, V(xs), [SET(b, ["call", fn, [V(b), V(x)]]), ["push", o, V(b)]]], RET(V(o))]
        v = fn
    else:
        corpo = [SET(o, ["lista"]), SET(b, I(0)), ["for", x, V(xs), [SET(b, B("+", V(b), V(x))), ["push", o, V(b)]]], RET(V(o))]
        v = "soma"
    return _fn(r, [[xs, "lista"]], corpo), v


# ------------------------------------------------------------------ dev_ood
def busca_binaria(r):
    xs, k, lo, hi, mid = _nomes(r, LISTAS, KS, ("lo", "a", "ini"), ("hi", "b", "fim"), ("mid", "meio", "m"))
    op = r.choice(("<=", "<"))
    corpo = [SET(lo, I(0)), SET(hi, LEN(V(xs))), SET(mid, I(0)),
             ["while", C("<", V(lo), V(hi)), [SET(mid, B("//", B("+", V(lo), V(hi)), I(2))),
                                              IF(C(op, IX(V(xs), V(mid)), V(k)), [SET(lo, B("+", V(mid), I(1)))], [SET(hi, V(mid))])]], RET(V(lo))]
    return _fn(r, [[xs, "lista_ord"], [k, "int"]], corpo), op


def produto_escalar(r):
    xs, ys, s, n, i = _nomes(r, LISTAS, LISTAS2, ACC, ("n", "lim", "tam"), IDX)
    if r.random() < 0.5:
        termo, v = B("*", IX(V(xs), V(i)), IX(V(ys), V(i))), "produto"
        corpo_l = [SET(s, B("+", V(s), termo))]
    else:
        v = "iguais"
        corpo_l = [IF(C("==", IX(V(xs), V(i)), IX(V(ys), V(i))), [SET(s, B("+", V(s), I(1)))])]
    corpo = [SET(s, I(0)), SET(n, ["call", "min", [LEN(V(xs)), LEN(V(ys))]]), ["range", i, I(0), V(n), corpo_l], RET(V(s))]
    return _fn(r, [[xs, "lista"], [ys, "lista"]], corpo), v


def segundo_maior(r):
    xs, a, b, i = _nomes(r, LISTAS, ("a", "m1", "top"), ("b", "m2", "seg"), IDX)
    z = r.choice((0, -1))
    corpo = [IF(C("<", LEN(V(xs)), I(2)), [RET(I(z))]), SET(a, ["call", "max", [IX(V(xs), I(0)), IX(V(xs), I(1))]]),
             SET(b, ["call", "min", [IX(V(xs), I(0)), IX(V(xs), I(1))]]),
             ["range", i, I(2), LEN(V(xs)), [IF(C(">", IX(V(xs), V(i)), V(a)), [SET(b, V(a)), SET(a, IX(V(xs), V(i)))],
                                               [IF(C(">", IX(V(xs), V(i)), V(b)), [SET(b, IX(V(xs), V(i)))])])]], RET(V(b))]
    return _fn(r, [[xs, "lista"]], corpo), "z%d" % z


def intercala(r):
    xs, ys, o, i, j = _nomes(r, LISTAS, LISTAS2, OUT, ("i", "a"), ("j", "b"))
    op = r.choice(("<=", "<"))
    corpo = [SET(o, ["lista"]), SET(i, I(0)), SET(j, I(0)),
             ["while", ["log", "and", C("<", V(i), LEN(V(xs))), C("<", V(j), LEN(V(ys)))],
              [IF(C(op, IX(V(xs), V(i)), IX(V(ys), V(j))), [["push", o, IX(V(xs), V(i))], SET(i, B("+", V(i), I(1)))],
                  [["push", o, IX(V(ys), V(j))], SET(j, B("+", V(j), I(1)))])]],
             ["while", C("<", V(i), LEN(V(xs))), [["push", o, IX(V(xs), V(i))], SET(i, B("+", V(i), I(1)))]],
             ["while", C("<", V(j), LEN(V(ys))), [["push", o, IX(V(ys), V(j))], SET(j, B("+", V(j), I(1)))]], RET(V(o))]
    return _fn(r, [[xs, "lista_ord"], [ys, "lista_ord"]], corpo), op


# ------------------------------------------------------------------ teste_ood
def mais_frequente(r):
    xs, m, b, x = _nomes(r, LISTAS, ("m", "cont", "tab"), ("best", "maior", "top"), ("x", "v", "e", "it"))
    corpo = [SET(m, ["mnew"]), SET(b, I(0)), ["for", x, V(xs), [["mset", V(m), V(x), B("+", ["mget", V(m), V(x), I(0)], I(1))],
                                                                IF(C(">", ["mget", V(m), V(x), I(0)], V(b)), [SET(b, ["mget", V(m), V(x), I(0)])])]], RET(V(b))]
    return _fn(r, [[xs, "lista"]], corpo), "max"


def diferencas(r):
    xs, o, i = _nomes(r, LISTAS, OUT, IDX)
    op = r.choice(("-", "+"))
    corpo = [SET(o, ["lista"]), ["range", i, I(1), LEN(V(xs)), [["push", o, B(op, IX(V(xs), V(i)), IX(V(xs), B("-", V(i), I(1))))]]], RET(V(o))]
    return _fn(r, [[xs, "lista"]], corpo), op


def prefixo_soma_k(r):
    xs, k, s, c, x = _nomes(r, LISTAS, KS, ACC, CNT, ("x", "v", "e", "it"))
    op = r.choice((">", ">="))
    corpo = [SET(s, I(0)), SET(c, I(0)), ["for", x, V(xs), [IF(C(op, B("+", V(s), V(x)), V(k)), [["break"]]), SET(s, B("+", V(s), V(x))),
                                                            SET(c, B("+", V(c), I(1)))]], RET(V(c))]
    return _fn(r, [[xs, "lista_pos"], [k, "int_pos"]], corpo), op


def remove_repetidos(r):
    xs, o, i = _nomes(r, LISTAS, OUT, IDX)
    cond = ["log", "or", C("==", V(i), I(0)), C("!=", IX(V(xs), V(i)), IX(V(xs), B("-", V(i), I(1))))]
    corpo = [SET(o, ["lista"]), ["range", i, I(0), LEN(V(xs)), [IF(cond, [["push", o, IX(V(xs), V(i))]])]], RET(V(o))]
    return _fn(r, [[xs, "lista"]], corpo), "consecutivos"


ESTRUTURAS = {
    "soma_filtrada": soma_filtrada, "conta_while": conta_while, "maximo_indice": maximo_indice, "primeiro_indice": primeiro_indice,
    "todos_satisfazem": todos_satisfazem, "pares_soma": pares_soma, "filtra_transforma": filtra_transforma, "janela_max": janela_max,
    "maior_sequencia": maior_sequencia, "produto_ate_zero": produto_ate_zero, "soma_ponderada": soma_ponderada, "acima_da_media": acima_da_media,
    "conta_distintos": conta_distintos, "prefixo_max": prefixo_max,
    "busca_binaria": busca_binaria, "produto_escalar": produto_escalar, "segundo_maior": segundo_maior, "intercala": intercala,
    "mais_frequente": mais_frequente, "diferencas": diferencas, "prefixo_soma_k": prefixo_soma_k, "remove_repetidos": remove_repetidos}
PARTICAO_ESTRUTURAS = {
    "treino": ("soma_filtrada", "conta_while", "maximo_indice", "primeiro_indice", "todos_satisfazem", "pares_soma", "filtra_transforma", "janela_max",
               "maior_sequencia", "produto_ate_zero", "soma_ponderada", "acima_da_media"),
    "validacao": ("conta_distintos", "prefixo_max"),
    "dev_ood": ("busca_binaria", "produto_escalar", "segundo_maior", "intercala"),
    "teste_ood": ("mais_frequente", "diferencas", "prefixo_soma_k", "remove_repetidos")}
PARTICAO_ESTRUTURAS["dev_ind"] = PARTICAO_ESTRUTURAS["teste_ind"] = PARTICAO_ESTRUTURAS["treino"]


# ------------------------------------------------------------------ entradas
def _lista(r, tipo):
    n = r.choice((0, 1, 2, 3, 3, 4, 4, 5, 5, 6, 7))
    if tipo == "lista_pos":
        return [r.randint(0, 6) for _ in range(n)]
    xs = [r.randint(-4, 9) for _ in range(n)]
    if r.random() < 0.3 and n >= 2:
        xs[r.randrange(n)] = xs[r.randrange(n)]
    return sorted(xs) if tipo == "lista_ord" else xs


def entrada(r, params, estrutura):
    args = []
    for _, t in params:
        if t.startswith("lista"):
            args.append(_lista(r, t))
        elif t == "int_pos":
            args.append(r.randint(0, 15))
        else:
            args.append(r.randint(1, 3) if estrutura == "janela_max" else r.randint(-2, 7))
    return args


def entradas(semente, params, estrutura, n):
    r = random.Random(semente)
    return [entrada(r, params, estrutura) for _ in range(n)]

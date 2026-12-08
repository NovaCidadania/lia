"""E17 §4: currículo de fundamentos em 7 níveis, pedido em português gerado da AST, exemplos de entrada/saída, partições com
combinações de conceitos reservadas para OOD, e linhas de base sem rede (enumeração, templates, cópia do mais parecido).

Os programas são amostrados pelo MESMO autômato tipado da DSL, restrito aos tokens de cada nível; o oráculo independente é o
Python executando a tradução do programa de referência em subprocesso (e17_oraculo)."""
import hashlib, json, random, re
from collections import Counter

from . import e17_dsl as D

VERSAO = "lia-e17-tarefas/1"

# ------------------------------------------------------------------ níveis
_ARIT = ["ADD", "SUB", "MUL", "FDIV", "MOD"]
_CALL_INT = ["MIN", "MAX", "ABS"]
_CALL_LIST = ["LEN", "SUM", "MAXL", "MINL", "SORTED", "REV"]
_CMP = ["LT", "LE", "GT", "GE", "EQ", "NE"]
_BOOL = ["AND", "OR", "NOT", "TRUE", "FALSE"]
_BASE = ["RET", "P1", "P2", "P3"] + D.CONSTS + _ARIT
_LOOP = ["FOR", "IN_", "{", "}", "X1", "X2", "RANGE", "SET_I", "I1", "I2", "I3"]
_ESTR = ["SET_L", "SET_D", "APPEND", "DSET", "DGET", "DLEN", "HAS", "L1", "L2", "D1", "EMPTYL", "EMPTYD", "LEN", "SORTED", "REV"]
_IF = ["IF", "ELSE", "{", "}"] + _CMP + _BOOL

NIVEIS = {
    1: {"nome": "expressoes e precedencia", "tokens": _BASE, "sigs": [((D.T_INT, D.T_INT), D.T_INT), ((D.T_INT, D.T_INT, D.T_INT), D.T_INT)]},
    2: {"nome": "variaveis, atribuicao e retorno", "tokens": _BASE + ["SET_I", "I1", "I2", "I3"],
        "sigs": [((D.T_INT, D.T_INT), D.T_INT), ((D.T_INT, D.T_INT, D.T_INT), D.T_INT)]},
    3: {"nome": "chamadas e composicao", "tokens": _BASE + _CALL_INT + _CALL_LIST,
        "sigs": [((D.T_LIST, D.T_INT), D.T_INT), ((D.T_INT, D.T_INT, D.T_INT), D.T_INT), ((D.T_LIST,), D.T_INT), ((D.T_LIST,), D.T_LIST)]},
    4: {"nome": "condicionais", "tokens": _BASE + _IF + ["SET_I", "I1", "I2"],
        "sigs": [((D.T_INT, D.T_INT), D.T_INT), ((D.T_INT, D.T_INT, D.T_INT), D.T_INT), ((D.T_INT, D.T_INT), D.T_BOOL)]},
    5: {"nome": "lacos", "tokens": _BASE + _LOOP, "sigs": [((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_INT,), D.T_INT)]},
    6: {"nome": "listas e dicionarios", "tokens": _BASE + _LOOP + _ESTR,
        "sigs": [((D.T_LIST,), D.T_LIST), ((D.T_LIST,), D.T_DICT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_LIST, D.T_INT), D.T_LIST)]},
    7: {"nome": "combinacoes", "tokens": None,
        "sigs": [((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_LIST,), D.T_LIST), ((D.T_LIST, D.T_INT), D.T_LIST),
                 ((D.T_LIST,), D.T_DICT), ((D.T_INT, D.T_INT), D.T_INT), ((D.T_LIST, D.T_INT), D.T_BOOL)]},
}
PRINCIPAIS = ("var", "call", "cond", "loop", "list", "dict")


def particao_ood(conc):
    """combinações de conceitos INTEIRAS reservadas (nunca aparecem em treino, em nenhum nível):
       OOD-teste: condicional + laço + lista local (filtrar/construir lista com decisão), sem dicionário;
       OOD-val:   condicional + dicionário (decisão sobre contagens/chaves)."""
    if "cond" in conc and "loop" in conc and "list" in conc and "dict" not in conc:
        return "ood_teste"
    if "cond" in conc and "dict" in conc:
        return "ood_val"
    return None


def requisito(nivel, toks, conc):
    s = set(toks)
    if nivel == 1:
        n_ops = sum(t in _ARIT for t in toks)
        return n_ops >= 2 and bool(s & {"ADD", "SUB"}) and bool(s & {"MUL", "FDIV", "MOD"})
    if nivel == 2:
        return "SET_I" in s
    if nivel == 3:
        return sum(t in _CALL_INT + _CALL_LIST for t in toks) >= 2
    if nivel == 4:
        return "IF" in s or bool(s & set(_CMP))
    if nivel == 5:
        return "FOR" in s and "SET_I" in s
    if nivel == 6:
        return bool(s & {"SET_L", "SET_D"})
    if nivel == 7:
        return len(conc & set(PRINCIPAIS)) >= 3
    return False


# ------------------------------------------------------------------ gerador composicional (idiomas de programação)
_OPS_NIVEL = {
    1: ["ADD", "SUB", "MUL", "FDIV", "MOD"], 2: ["ADD", "SUB", "MUL", "FDIV", "MOD"],
    3: ["ADD", "SUB", "MUL", "MIN", "MAX", "ABS", "LEN", "SUM", "MAXL", "MINL", "SORTED", "REV"],
    4: ["ADD", "SUB", "MUL", "MOD"] + _CMP + ["AND", "OR", "NOT"],
    5: ["ADD", "SUB", "MUL", "FDIV", "MOD"],
    6: ["ADD", "SUB", "MUL", "MOD", "LEN", "SUM", "SORTED", "REV", "DGET", "DLEN"],
    7: ["ADD", "SUB", "MUL", "FDIV", "MOD", "MIN", "MAX", "ABS", "LEN", "SUM", "MAXL", "MINL", "SORTED", "REV", "DGET", "DLEN"] + _CMP + ["AND", "OR", "NOT", "IN", "HAS"],
}


def rexpr(r, tipo, env, ops, prof=2, precisa=None):
    """expressão tipada aleatória sobre as variáveis de env, com pelo menos uma variável (e `precisa`, se dado)"""
    for _ in range(200):
        e = _rexpr(r, tipo, env, ops, prof)
        if D._tem_var(e) and not D.degenerado([["RET", e]]) and (precisa is None or precisa in str(e)):
            return e
    raise _Falha("rexpr")


class _Falha(Exception):
    pass


def _rexpr(r, tipo, env, ops, prof):
    vs = [v for v, t in env.items() if t == tipo]
    if tipo == "kpos":
        return r.choice(D.KPOS)
    cand = [op for op in ops if D.OPS[op][0] == tipo and all(a == "kpos" or a == tipo or any(t == a for t in env.values()) for a in D.OPS[op][1])]
    if prof > 0 and cand and (r.random() < 0.55 or not vs and tipo != D.T_INT):
        op = r.choice(cand)
        return [op] + [_rexpr(r, a, env, ops, prof - 1) for a in D.OPS[op][1]]
    if tipo == D.T_INT:
        return r.choice(vs) if vs and r.random() < 0.7 else "C%d" % r.randint(0, 10)
    if tipo == D.T_BOOL:
        if cand:
            op = r.choice([c for c in cand if D.OPS[c][1][0] != D.T_BOOL] or cand)
            return [op] + [_rexpr(r, a, env, ops, 0) for a in D.OPS[op][1]]
        return r.choice(["TRUE", "FALSE"])
    if vs:
        return r.choice(vs)
    raise _Falha("sem variável do tipo " + tipo)


def serializar(ast):
    out = []

    def ex(e):
        if isinstance(e, str):
            out.append(e)
        else:
            out.append(e[0]); [ex(x) for x in e[1:]]

    def bl(ss):
        for s in ss:
            k = s[0]
            out.append(k)
            if k == "RET":
                ex(s[1])
            elif k in D.SET_DE:
                out.append(s[1]); ex(s[2])
            elif k == "IF":
                ex(s[1]); out.append("{"); bl(s[2]); out.append("}"); out.append("ELSE"); out.append("{"); bl(s[3]); out.append("}")
            elif k == "FOR":
                out.append(s[1]); out.append("IN_"); ex(s[2]); out.append("{"); bl(s[3]); out.append("}")
            elif k == "APPEND":
                out.append(s[1]); ex(s[2])
            elif k == "DSET":
                out.append(s[1]); ex(s[2]); ex(s[3])
    bl(ast)
    return out


def _env(sig):
    return {"P%d" % (i + 1): t for i, t in enumerate(sig[0])}


def _lista_iter(r, env, ops):
    ls = [v for v, t in env.items() if t == D.T_LIST]
    ints = [v for v, t in env.items() if t == D.T_INT]
    if ls and (not ints or r.random() < 0.75):
        v = r.choice(ls)
        return v if r.random() < 0.7 else [r.choice(["SORTED", "REV"]), v]
    return ["RANGE", rexpr(r, D.T_INT, {k: t for k, t in env.items() if t == D.T_INT}, ["ADD", "SUB", "MOD"], 1)]


_COMB = ["ADD", "SUB", "MUL", "MAX", "MIN"]


def _acum(r, env, ops, cond=False, init_ops=("ADD", "SUB")):
    """I1 = init; for X1 in L: [if c:] I1 = comb(I1, g(X1)) -> (stmts, env)"""
    env = dict(env)
    init = rexpr(r, D.T_INT, {**env}, list(init_ops), 1) if r.random() < 0.4 and any(t == D.T_INT for t in env.values()) else "C%d" % r.choice([0, 0, 1])
    s = [["SET_I", "I1", init]]
    lst = _lista_iter(r, env, ops)
    env.update({"I1": D.T_INT})
    corpo_env = {**env, "X1": D.T_INT}
    comb = r.choice([c for c in _COMB if c in ops] or ["ADD"])
    g = rexpr(r, D.T_INT, corpo_env, [o for o in ops if D.OPS[o][0] == D.T_INT and o not in ("DGET", "DLEN")], 1, precisa="X1")
    upd = ["SET_I", "I1", [comb, "I1", g]]
    if cond:
        c = rexpr(r, D.T_BOOL, corpo_env, [o for o in ops if o in _CMP] or _CMP, 1, precisa="X1")
        corpo = [["IF", c, [upd], []]]
    else:
        corpo = [upd]
    s.append(["FOR", "X1", lst, corpo])
    return s, env


_IDIOMA = {"k": None}


def gerar_programa(r, nivel, destino="id"):
    """-> (ast, sig). Idiomas por nível; destino 'ood_val'/'ood_teste' só no nível 7. O idioma usado fica em _IDIOMA['k']."""
    ops = _OPS_NIVEL[nivel]
    _IDIOMA["k"] = {1: "expr", 2: "vars", 3: "calls", 4: "cond", 5: "acum", 6: "estrut"}.get(nivel)
    if nivel == 1:
        sig = r.choice(NIVEIS[1]["sigs"]); env = _env(sig)
        return [["RET", rexpr(r, D.T_INT, env, ops, r.choice([2, 3]))]], sig
    if nivel == 2:
        sig = r.choice(NIVEIS[2]["sigs"]); env = _env(sig)
        s = [["SET_I", "I1", rexpr(r, D.T_INT, env, ops, r.choice([1, 2]))]]
        env["I1"] = D.T_INT
        if r.random() < 0.5:
            s.append(["SET_I", "I2", rexpr(r, D.T_INT, env, ops, 1, precisa="I1")]); env["I2"] = D.T_INT
            s.append(["RET", rexpr(r, D.T_INT, env, ops, r.choice([1, 2]), precisa="I2")])
        else:
            s.append(["RET", rexpr(r, D.T_INT, env, ops, r.choice([1, 2]), precisa="I1")])
        return s, sig
    if nivel == 3:
        sig = r.choice(NIVEIS[3]["sigs"]); env = _env(sig)
        return [["RET", rexpr(r, sig[1], env, ops, r.choice([2, 3]))]], sig
    if nivel == 4:
        sig = r.choice(NIVEIS[4]["sigs"]); env = _env(sig)
        k = r.choice(["ifret", "ifset", "bool"]) if sig[1] == D.T_INT else "bool"
        if k == "bool":
            if sig[1] == D.T_BOOL:
                return [["RET", rexpr(r, D.T_BOOL, env, ops, 2)]], sig
            k = "ifret"
        c = rexpr(r, D.T_BOOL, env, ops, 2)
        if k == "ifret":
            return [["IF", c, [["RET", rexpr(r, D.T_INT, env, ops, 1)]], [["RET", rexpr(r, D.T_INT, env, ops, 1)]]]], sig
        e0 = rexpr(r, D.T_INT, env, ops, 1); env2 = {**env, "I1": D.T_INT}
        return [["SET_I", "I1", e0], ["IF", c, [["SET_I", "I1", rexpr(r, D.T_INT, env2, ops, 1, precisa="I1")]], []],
                ["RET", rexpr(r, D.T_INT, env2, ops, 1, precisa="I1")]], sig
    if nivel == 5:
        sig = r.choice(NIVEIS[5]["sigs"]); env = _env(sig)
        s, env = _acum(r, env, ops)
        return s + [["RET", rexpr(r, D.T_INT, env, ops, 1, precisa="I1")]], sig
    if nivel == 6:
        sig = r.choice(NIVEIS[6]["sigs"]); env = _env(sig)
        lst = _lista_iter(r, env, ops)
        cenv = {**env, "X1": D.T_INT}
        if sig[1] == D.T_DICT or (sig[1] == D.T_INT and r.random() < 0.5):
            _IDIOMA["k"] = "conta"
            kx = rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MOD", "MUL"], 1, precisa="X1")
            s = [["SET_D", "D1", "EMPTYD"], ["FOR", "X1", lst, [["DSET", "D1", kx, ["ADD", ["DGET", "D1", kx], "C1"]]]]]
            env["D1"] = D.T_DICT
            ret = "D1" if sig[1] == D.T_DICT else rexpr(r, D.T_INT, env, ["DGET", "DLEN", "ADD", "SUB"], 2, precisa="D1")
            return s + [["RET", ret]], sig
        _IDIOMA["k"] = "mapa"
        g = rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1")
        s = [["SET_L", "L1", "EMPTYL"], ["FOR", "X1", lst, [["APPEND", "L1", g]]]]
        env["L1"] = D.T_LIST
        ret = rexpr(r, sig[1], env, ops, 1, precisa="L1") if sig[1] != D.T_LIST else (r.choice([["SORTED", "L1"], ["REV", "L1"], "L1", "L1"]))
        return s + [["RET", ret]], sig
    # nível 7: combinações
    sig = r.choice(NIVEIS[7]["sigs"]); env = _env(sig)
    if destino == "ood_teste":
        k = "filtro"
    elif destino == "ood_val":
        k = r.choice(["conta_cond", "dup_dict"])
    else:
        k = r.choice(["acum_cond", "mapa_agrega", "conta_call", "acum_depois_if", "call_var_if", "ordena_acum"])
    _IDIOMA["k"] = k
    if k in ("filtro",):
        if sig[1] not in (D.T_LIST, D.T_INT) or not any(t == D.T_LIST for t in sig[0]):
            raise _Falha("sig")
        lst = _lista_iter(r, env, ops); cenv = {**env, "X1": D.T_INT}
        c = rexpr(r, D.T_BOOL, cenv, _CMP + ["MOD", "ADD", "SUB"], 2, precisa="X1")
        g = "X1" if r.random() < 0.5 else rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "ABS", "MOD"], 1, precisa="X1")
        s = [["SET_L", "L1", "EMPTYL"], ["FOR", "X1", lst, [["IF", c, [["APPEND", "L1", g]], []]]]]
        env["L1"] = D.T_LIST
        ret = "L1" if sig[1] == D.T_LIST else rexpr(r, D.T_INT, env, ["LEN", "SUM", "MAXL", "MINL", "ADD"], 1, precisa="L1")
        return s + [["RET", ret]], sig
    if k in ("conta_cond", "dup_dict"):
        if not any(t == D.T_LIST for t in sig[0]) or sig[1] not in (D.T_DICT, D.T_INT):
            raise _Falha("sig")
        lst = _lista_iter(r, env, ops); cenv = {**env, "X1": D.T_INT, "D1": D.T_DICT}
        if k == "conta_cond":
            kx = rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MOD", "MUL"], 1, precisa="X1")
            c = rexpr(r, D.T_BOOL, cenv, _CMP + ["MOD", "ADD"], 2, precisa="X1")
            s = [["SET_D", "D1", "EMPTYD"], ["FOR", "X1", lst, [["IF", c, [["DSET", "D1", kx, ["ADD", ["DGET", "D1", kx], "C1"]]], []]]]]
            env["D1"] = D.T_DICT
            ret = "D1" if sig[1] == D.T_DICT else rexpr(r, D.T_INT, env, ["DGET", "DLEN", "ADD"], 2, precisa="D1")
            return s + [["RET", ret]], sig
        if sig[1] != D.T_INT:
            raise _Falha("sig")
        s = [["SET_D", "D1", "EMPTYD"], ["SET_I", "I1", "C0"],
             ["FOR", "X1", lst, [["IF", ["HAS", "D1", "X1"], [["SET_I", "I1", ["ADD", "I1", "C1"]]], [["DSET", "D1", "X1", "C1"]]]]]]
        return s + [["RET", r.choice(["I1", ["ADD", "I1", ["DLEN", "D1"]], ["SUB", ["DLEN", "D1"], "I1"]])]], sig
    if k == "acum_cond":
        if sig[1] != D.T_INT:
            raise _Falha("sig")
        s, env = _acum(r, env, ops, cond=True)
        return s + [["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "ABS", "MAX", "MIN"], 1, precisa="I1")]], sig
    if k == "mapa_agrega":
        if not any(t == D.T_LIST for t in sig[0]) or sig[1] not in (D.T_INT, D.T_LIST):
            raise _Falha("sig")
        lst = _lista_iter(r, env, ops); cenv = {**env, "X1": D.T_INT}
        g = rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "ABS", "MOD", "MAX", "MIN"], 1, precisa="X1")
        s = [["SET_L", "L1", "EMPTYL"], ["FOR", "X1", lst, [["APPEND", "L1", g]]]]
        env["L1"] = D.T_LIST
        s.append(["SET_I", "I1", [r.choice(["SUM", "LEN", "MAXL", "MINL"]), "L1"]]); env["I1"] = D.T_INT
        if sig[1] == D.T_LIST:
            s.append(["APPEND", "L1", "I1"]); return s + [["RET", r.choice(["L1", ["SORTED", "L1"]])]], sig
        return s + [["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "MAX", "MIN"], 1, precisa="I1")]], sig
    if k == "conta_call":
        if not any(t == D.T_LIST for t in sig[0]) or sig[1] not in (D.T_INT, D.T_DICT):
            raise _Falha("sig")
        lst = _lista_iter(r, env, ops); cenv = {**env, "X1": D.T_INT}
        kx = rexpr(r, D.T_INT, cenv, ["ABS", "MOD", "ADD", "MIN", "MAX"], 1, precisa="X1")
        s = [["SET_D", "D1", "EMPTYD"], ["FOR", "X1", lst, [["DSET", "D1", kx, ["ADD", ["DGET", "D1", kx], "C1"]]]]]
        env["D1"] = D.T_DICT
        s.append(["SET_I", "I1", ["DLEN", "D1"]]); env["I1"] = D.T_INT
        if sig[1] == D.T_DICT:
            s.append(["DSET", "D1", "C0", "I1"]); return s + [["RET", "D1"]], sig
        return s + [["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "DGET", "MAX"], 1, precisa="I1")]], sig
    if k == "acum_depois_if":
        if sig[1] != D.T_INT:
            raise _Falha("sig")
        s, env = _acum(r, env, ops)
        c = rexpr(r, D.T_BOOL, env, _CMP + ["MOD", "ADD"], 1, precisa="I1")
        return s + [["IF", c, [["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL"], 1, precisa="I1")]], []],
                    ["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "ABS"], 1)]], sig
    if k == "call_var_if":
        if sig[1] != D.T_INT:
            raise _Falha("sig")
        e0 = rexpr(r, D.T_INT, env, ["MIN", "MAX", "ABS", "LEN", "SUM", "MAXL", "MINL", "ADD", "SUB"], 2)
        env2 = {**env, "I1": D.T_INT}
        c = rexpr(r, D.T_BOOL, env2, _CMP + ["ADD", "SUB", "ABS"], 1, precisa="I1")
        return [["SET_I", "I1", e0], ["IF", c, [["RET", rexpr(r, D.T_INT, env2, ["ADD", "SUB", "MUL", "MAX", "MIN"], 1, precisa="I1")]],
                                      [["SET_I", "I1", rexpr(r, D.T_INT, env2, ["ADD", "SUB", "ABS"], 1, precisa="I1")]]],
                ["RET", rexpr(r, D.T_INT, env2, ["ADD", "SUB", "MUL"], 1, precisa="I1")]], sig
    if k == "ordena_acum":
        if not any(t == D.T_LIST for t in sig[0]) or sig[1] != D.T_INT:
            raise _Falha("sig")
        lv = next(v for v, t in env.items() if t == D.T_LIST)
        s = [["SET_L", "L1", [r.choice(["SORTED", "REV"]), lv]]]
        env["L1"] = D.T_LIST
        s2, env = _acum(r, {k2: t for k2, t in env.items() if k2 != lv}, ops)
        return s + s2 + [["RET", rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "MAX"], 1, precisa="I1")]], sig
    raise _Falha(k)


def amostrar_programa(r, nivel, destino="id"):
    try:
        ast, sig = gerar_programa(r, nivel, destino)
    except _Falha:
        return None, None, None
    toks = serializar(ast)
    if not D.valido(toks, *sig):
        return None, sig, None
    return toks, sig, _IDIOMA["k"]


def _gerar_valor(r, tipo):
    if tipo == D.T_INT:
        return r.randint(-9, 20)
    if tipo == D.T_LIST:
        return [r.randint(-5, 12) for _ in range(r.randint(0, 6))]
    raise ValueError(tipo)


def entradas(r, tipos, n):
    out, vistos = [], set()
    for _ in range(n * 20):
        a = [_gerar_valor(r, t) for t in tipos]
        k = json.dumps(a)
        if k not in vistos:
            vistos.add(k); out.append(a)
        if len(out) == n:
            break
    return out


def _usa_locais(toks):
    for v in ["I1", "I2", "I3", "L1", "L2", "D1", "X1", "X2"]:
        pos = [i for i, t in enumerate(toks) if t == v]
        if not pos:
            continue
        leituras = [i for i in pos if not (i > 0 and toks[i - 1] in ("SET_I", "SET_L", "SET_D", "FOR"))]
        if v[0] in "LD":
            leituras = [i for i in leituras if not (i > 0 and toks[i - 1] in ("APPEND", "DSET"))]
        if not leituras:
            return False
    return True


def _tamanho_ok(v):
    if isinstance(v, bool):
        return True
    if isinstance(v, int):
        return abs(v) <= 10 ** 6
    if isinstance(v, list):
        return len(v) <= 40 and all(_tamanho_ok(x) for x in v)
    if isinstance(v, dict):
        return len(v) <= 40 and all(_tamanho_ok(x) and _tamanho_ok(y) for x, y in v.items())
    return False


def checar_programa(toks, sig, ins):
    """-> (saídas, motivo). Rejeita: erro, saída grande, saída constante, identidade de parâmetro, local não lido."""
    if not _usa_locais(toks):
        return None, "local_nao_usado"
    ast = D.analisar(toks, *sig)
    if D.degenerado(ast):
        return None, "degenerado"
    outs, cov = [], set()
    for a in ins:
        try:
            v = D.executar(ast, a, cov)
        except D.ErroExec:
            return None, "erro_execucao"
        if not _tamanho_ok(v):
            return None, "saida_grande"
        outs.append(v)
    if not D.cobertura_completa(ast, cov):
        return None, "cobertura"
    ks = [json.dumps(o, sort_keys=True) for o in outs]
    if len(set(ks)) == 1:
        return None, "constante"
    for i in range(len(sig[0])):
        if all(json.dumps(a[i]) == k for a, k in zip(ins, ks)):
            return None, "identidade"
    if "IF" in toks:
        for s in _ifs(ast):
            if json.dumps(s[2]) == json.dumps(s[3]):
                return None, "if_ramos_iguais"
    return outs, None


def _ifs(ss):
    for s in ss:
        if s[0] == "IF":
            yield s
            yield from _ifs(s[2]); yield from _ifs(s[3])
        elif s[0] == "FOR":
            yield from _ifs(s[3])


# ------------------------------------------------------------------ nomes e pedido em português
NOMES_A = ["preco", "qtd", "total", "valor", "base", "altura", "largura", "idade", "nota", "peso", "custo", "limite", "passo", "inicio",
           "fim", "taxa", "saldo", "pontos", "meta", "fator", "nivel", "dias", "horas", "itens", "valores", "numeros", "lista", "dados",
           "elementos", "notas", "precos", "pesos", "idades", "medidas", "entrada", "seq", "xs", "ys", "a", "b", "c", "n", "m", "k", "x",
           "y", "z", "u", "v", "w", "soma", "acum", "conta", "res", "aux", "tmp", "maior", "menor", "parcial", "contagem", "freq",
           "mapa", "tabela", "visto", "saida", "resultado", "atual", "anterior", "chave", "num", "qtde", "minimo", "maximo", "resto",
           "quociente", "produto", "diferenca", "media", "indice", "pos"]
NOMES_B = ["alfa", "beta", "gama", "delta", "omega", "kappa", "sigma", "teta", "zeta", "rho", "fluxo", "carga", "volume", "estoque",
           "pedidos", "vendas", "lote", "cota", "marca", "faixa", "trecho", "bloco", "ciclo", "giro", "raio", "eixo", "grau", "ponta",
           "rotulo", "selo"]
assert not set(NOMES_A) & set(NOMES_B)

FRASES = {
    "ADD": ["{0} mais {1}", "a soma de {0} e {1}", "{0} somado com {1}"],
    "SUB": ["{0} menos {1}", "a diferença entre {0} e {1}", "{0} diminuído de {1}"],
    "MUL": ["{0} vezes {1}", "o produto de {0} por {1}", "{0} multiplicado por {1}"],
    "FDIV": ["{0} dividido inteiro por {1}", "o quociente inteiro de {0} por {1}", "a divisão inteira de {0} por {1}"],
    "MOD": ["o resto de {0} por {1}", "{0} módulo {1}", "o resto da divisão de {0} por {1}"],
    "MIN": ["o menor entre {0} e {1}", "o mínimo de {0} e {1}", "o menor valor dentre {0} e {1}"],
    "MAX": ["o maior entre {0} e {1}", "o máximo de {0} e {1}", "o maior valor dentre {0} e {1}"],
    "ABS": ["o valor absoluto de {0}", "a magnitude de {0}", "{0} sem sinal"],
    "LEN": ["o tamanho de {0}", "a quantidade de itens de {0}", "o comprimento de {0}"],
    "SUM": ["a soma dos itens de {0}", "o total de {0}", "a soma de todos os elementos de {0}"],
    "MAXL": ["o maior item de {0} (0 se vazia)", "o máximo de {0} (0 se vazia)", "o maior elemento de {0} (0 se vazia)"],
    "MINL": ["o menor item de {0} (0 se vazia)", "o mínimo de {0} (0 se vazia)", "o menor elemento de {0} (0 se vazia)"],
    "DGET": ["o valor da chave {1} em {0} (0 se ausente)", "{0} na chave {1} (0 se ausente)", "o que {0} guarda em {1} (0 se ausente)"],
    "DLEN": ["o número de chaves de {0}", "quantas chaves {0} tem", "a quantidade de chaves de {0}"],
    "LT": ["{0} menor que {1}", "{0} abaixo de {1}", "{0} inferior a {1}"],
    "LE": ["{0} menor ou igual a {1}", "{0} no máximo {1}", "{0} não maior que {1}"],
    "GT": ["{0} maior que {1}", "{0} acima de {1}", "{0} superior a {1}"],
    "GE": ["{0} maior ou igual a {1}", "{0} no mínimo {1}", "{0} não menor que {1}"],
    "EQ": ["{0} igual a {1}", "{0} coincide com {1}", "{0} idêntico a {1}"],
    "NE": ["{0} diferente de {1}", "{0} distinto de {1}", "{0} não igual a {1}"],
    "AND": ["{0} e {1}", "tanto {0} quanto {1}", "{0} e também {1}"],
    "OR": ["{0} ou {1}", "{0} ou então {1}", "pelo menos um de {0} e {1}"],
    "NOT": ["não {0}", "não é verdade que {0}", "o contrário de {0}"],
    "IN": ["{0} está em {1}", "{1} contém {0}", "{0} aparece em {1}"],
    "HAS": ["{0} tem a chave {1}", "{1} é chave de {0}", "{0} contém a chave {1}"],
    "SORTED": ["{0} ordenada", "a versão ordenada de {0}", "{0} em ordem crescente"],
    "REV": ["{0} invertida", "{0} de trás para frente", "o reverso de {0}"],
    "RANGE": ["os inteiros de 0 até {0} exclusive (máx 30)", "a sequência de 0 a {0} menos 1 (máx 30)", "os números de zero a antes de {0} (máx 30)"],
    "RET": ["retorne {0}", "devolva {0}", "o resultado é {0}"],
    "SET_I": ["seja {0} igual a {1}", "faça {0} receber {1}", "{0} passa a valer {1}"],
    "SET_L": ["seja {0} uma cópia de {1}", "faça {0} receber uma cópia de {1}", "{0} passa a ser uma cópia de {1}"],
    "SET_D": ["seja {0} uma cópia de {1}", "faça {0} receber uma cópia de {1}", "{0} passa a ser uma cópia de {1}"],
    "APPEND": ["acrescente {1} ao fim de {0}", "adicione {1} em {0}", "coloque {1} no final de {0}"],
    "DSET": ["guarde {2} na chave {1} de {0}", "faça a chave {1} de {0} valer {2}", "defina a chave {1} de {0} como {2}"],
    "IF": ["se {0}, então [{1}], senão [{2}]", "caso {0}: [{1}]; do contrário: [{2}]", "quando {0}: [{1}]; caso contrário: [{2}]"],
    "FOR": ["para cada {0} em {1}: [{2}]", "percorra {1} com {0}: [{2}]", "para todo {0} de {1}: [{2}]"],
}
FOLHAS_TXT = {"TRUE": "verdadeiro", "FALSE": "falso", "EMPTYL": "uma lista vazia", "EMPTYD": "um dicionário vazio"}
INFIX = {"ADD": ("+", 1), "SUB": ("-", 1), "MUL": ("*", 2), "FDIV": ("//", 2), "MOD": ("%", 2)}
VERBO_L1 = ["retorne", "devolva", "calcule e retorne"]


def descrever(ast, nomes, variante):
    def nm(t):
        if t[0] == "C" and t[1:].isdigit():
            return t[1:]
        return FOLHAS_TXT.get(t, nomes.get(t, t))

    def ex(e):
        if isinstance(e, str):
            return nm(e)
        args = [ex(x) if isinstance(x, str) else "(" + ex(x) + ")" for x in e[1:]]
        return FRASES[e[0]][variante].format(*args)

    def bl(ss):
        return "; ".join(st(s) for s in ss) if ss else "nada"

    def st(s):
        k = s[0]
        if k == "RET":
            return FRASES["RET"][variante].format(ex(s[1]))
        if k in ("SET_I", "SET_L", "SET_D"):
            if k != "SET_I" and isinstance(s[2], str) and s[2] in ("EMPTYL", "EMPTYD"):
                return ["seja {0} {1}", "faça {0} receber {1}", "{0} começa como {1}"][variante].format(nm(s[1]), nm(s[2]))
            return FRASES[k][variante].format(nm(s[1]), ex(s[2]))
        if k == "IF":
            return FRASES["IF"][variante].format(ex(s[1]), bl(s[2]), bl(s[3]))
        if k == "FOR":
            return FRASES["FOR"][variante].format(nm(s[1]), ex(s[2]), bl(s[3]))
        if k == "APPEND":
            return FRASES["APPEND"][variante].format(nm(s[1]), ex(s[2]))
        if k == "DSET":
            return FRASES["DSET"][variante].format(nm(s[1]), ex(s[2]), ex(s[3]))
        raise ValueError(k)
    return ". ".join(st(s) for s in ast) + "."


def infixo(e, nomes):
    """expressão aritmética com a precedência do Python e parênteses mínimos (nível 1)"""
    if isinstance(e, str):
        return e[1:] if (e[0] == "C" and e[1:].isdigit()) else nomes[e]
    s, p = INFIX[e[0]]
    a, b = e[1], e[2]
    ta, tb = infixo(a, nomes), infixo(b, nomes)
    if not isinstance(a, str) and INFIX[a[0]][1] < p:
        ta = "(" + ta + ")"
    if not isinstance(b, str) and INFIX[b[0]][1] <= p:
        tb = "(" + tb + ")"
    return "%s %s %s" % (ta, s, tb)


def nomear(r, toks, n_params, pool):
    usados = sorted({t for t in toks if t in D.VARS and t[0] != "P"})
    ns = r.sample(pool, n_params + len(usados))
    nomes = {"P%d" % (i + 1): ns[i] for i in range(n_params)}
    for v, n in zip(usados, ns[n_params:]):
        nomes[v] = n
    return nomes


def montar_tarefa(r, nivel, toks, sig, ins_vis, outs_vis, ins_ocu, pool, variante, sufixo=""):
    nomes = nomear(r, toks, len(sig[0]), pool)
    ast = D.analisar(toks, *sig)
    if nivel == 1:
        pedido = "%s %s." % (VERBO_L1[variante], infixo(ast[0][1], nomes))
    else:
        pedido = descrever(ast, nomes, variante)
    params = [nomes["P%d" % (i + 1)] for i in range(len(sig[0]))]
    locais = {k: v for k, v in nomes.items() if k[0] != "P"}
    conc = D.conceitos(toks)
    tid = "N%d|%s%s" % (nivel, hashlib.sha256(" ".join(toks).encode()).hexdigest()[:12], sufixo)
    return {"id": tid, "nivel": nivel, "conceitos": sorted(conc), "familia": D.familia(toks), "idioma": None, "variante": "original" if not sufixo else sufixo[1:],
            "assinatura": {"params": params, "tipos": list(sig[0]), "ret": sig[1]}, "pedido": pedido, "frase": variante,
            "exemplos": [[a, o if isinstance(o, str) else repr(o)] for a, o in zip(ins_vis, outs_vis)],
            # avaliador / rótulo de treino
            "ocultos": ins_ocu, "tokens": toks, "nomes_locais": locais, "python_ref": D.para_python(ast, params, "f", locais)}


def gerar_nivel(r, nivel, n, frases, pool, exclui_tokens=(), destino="id", max_tentativas=None):
    """n tarefas do nível; destino 'id' (combinações não reservadas), 'ood_val' ou 'ood_teste' (só nível 7)."""
    out, motivos, vistos = [], Counter(), set(exclui_tokens)
    tent = 0
    max_tentativas = max_tentativas or n * 400
    while len(out) < n and tent < max_tentativas:
        tent += 1
        toks, sig, idioma = amostrar_programa(r, nivel, destino)
        if toks is None:
            motivos["amostra_invalida"] += 1; continue
        k = " ".join(toks)
        if k in vistos:
            motivos["duplicado"] += 1; continue
        conc = D.conceitos(toks)
        if not requisito(nivel, toks, conc):
            motivos["requisito"] += 1; continue
        po = particao_ood(conc)
        if (destino == "id" and po is not None) or (destino != "id" and po != destino):
            motivos["particao"] += 1; continue
        ins = entradas(r, sig[0], 16)
        if len(ins) < 16:
            motivos["entradas"] += 1; continue
        outs, mot = checar_programa(toks, sig, ins)
        if mot:
            motivos[mot] += 1; continue
        vistos.add(k)
        t = montar_tarefa(r, nivel, toks, sig, ins[:4], outs[:4], ins[4:], pool, r.choice(frases))
        t["idioma"] = idioma
        t["familia"] = "N%d|%s|%s" % (nivel, idioma, D.familia([x for x in toks if x in D.STMTS or x == "ELSE"]))
        out.append(t)
    return out, dict(motivos), tent


def variante_de(r, t, tipo):
    """cópia da tarefa com UMA mudança: ids_novos (nomes do conjunto B), frase_nova (fraseado 2, nunca no treino), ordem (exemplos invertidos)"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ins_vis = [e[0] for e in t["exemplos"]]; outs_vis = [e[1] for e in t["exemplos"]]
    if tipo == "ordem":
        u = json.loads(json.dumps(t)); u["exemplos"] = u["exemplos"][::-1]; u["id"] += "|ordem"; u["variante"] = "ordem"
        return u
    pool = NOMES_B if tipo == "ids_novos" else NOMES_A
    fr = 2 if tipo == "frase_nova" else t["frase"]
    u = montar_tarefa(r, t["nivel"], t["tokens"], sig, ins_vis, outs_vis, t["ocultos"], pool, fr, "|" + tipo)
    u["idioma"], u["familia"] = t["idioma"], t["familia"]
    if tipo == "frase_nova":
        nomes = {**{"P%d" % (i + 1): n for i, n in enumerate(t["assinatura"]["params"])}, **t["nomes_locais"]}
        ast = D.analisar(t["tokens"], *sig)
        u["pedido"] = ("%s %s." % (VERBO_L1[2], infixo(ast[0][1], nomes))) if t["nivel"] == 1 else descrever(ast, nomes, 2)
        u["assinatura"] = t["assinatura"]; u["nomes_locais"] = t["nomes_locais"]
        u["python_ref"] = t["python_ref"]
    return u


# ------------------------------------------------------------------ linhas de base sem rede (propositores)
def _sig(t):
    return (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])


def _limite_comprimento(a):
    lb = 0
    for f in a.pilha:
        k = f["k"]
        if k == "stmts":
            lb += 1 if (not f["topo"] or f["fim"]) else 2
        elif k in ("tok", "expr", "setvar", "localvar"):
            lb += 1
    return lb


def enumerar(t, limite):
    """programas completos da assinatura, em ordem de comprimento e, dentro dele, na ordem fixa do vocabulário (busca sem rede).
    Gera no máximo `limite` programas."""
    tipos, ret = _sig(t)
    out = []
    for n in range(2, D.LIM.max_tokens + 1):
        pilha = [D.Automato(tipos, ret)]

        def dfs(a):
            if len(out) >= limite:
                return
            if a.terminado:
                if len(a.tokens) == n:
                    out.append(list(a.tokens))
                return
            if len(a.tokens) + _limite_comprimento(a) > n:
                return
            for tok in a.permitidos():
                b = a.copia()
                b.consumir(tok)
                if not b.invalido:
                    dfs(b)
                if len(out) >= limite:
                    return
        dfs(pilha[0])
        if len(out) >= limite:
            break
    return out


def propositor_enumeracao(limite):
    cache = {}

    def prop(t, fb):
        if t["id"] not in cache:
            cache[t["id"]] = enumerar(t, limite)
        return cache[t["id"]]
    return prop


def _palavras(s):
    return set(re.findall(r"[a-zà-ú]+", s.lower()))


def propositor_copia(treino, k=200):
    """cópia do programa do exemplo de treino mais parecido (mesma assinatura; Jaccard de palavras do pedido)"""
    por_sig = {}
    for x in treino:
        por_sig.setdefault((tuple(x["assinatura"]["tipos"]), x["assinatura"]["ret"]), []).append((_palavras(x["pedido"]), x["tokens"]))
    cache = {}

    def prop(t, fb):
        if t["id"] not in cache:
            q = _palavras(t["pedido"])
            cands = por_sig.get(_sig(t), [])
            cands = sorted(cands, key=lambda c: -len(q & c[0]) / max(1, len(q | c[0])))[:k]
            cache[t["id"]] = [c[1] for c in cands]
        return cache[t["id"]]
    return prop


def propositor_templates(treino, k=200):
    """os esqueletos mais frequentes do treino na mesma assinatura, instanciados com as constantes da instância mais comum"""
    por_sig = {}
    for x in treino:
        por_sig.setdefault((tuple(x["assinatura"]["tipos"]), x["assinatura"]["ret"]), Counter())[D.esqueleto(x["tokens"])] += 1
    inst = {}
    for x in treino:
        inst.setdefault(D.esqueleto(x["tokens"]), Counter())[tuple(x["tokens"])] += 1
    lista = {s: [list(inst[e].most_common(1)[0][0]) for e, _ in c.most_common(k)] for s, c in por_sig.items()}
    return lambda t, fb: lista.get(_sig(t), [])

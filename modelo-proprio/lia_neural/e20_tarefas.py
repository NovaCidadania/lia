"""E20: famílias de composição para o teste novo + esboços (sketches) da gramática estrutural.

Famílias de TESTE (geradas só depois do congelamento, E20.md §4):
  * as 3 células que o E18 reservou e nunca gerou: acum+pos_call, mapa+pre_var, conta+guarda (descritas em relatório; não são
    "cegas" para o autor, mas nenhum sistema foi projetado, treinado ou ajustado nelas);
  * 3 combinações de DOIS modificadores, nunca descritas nem geradas: acum+{guarda,pos_if}, mapa+{pre_var,pos_if},
    conta+{guarda,pre_var}.
O gerador de combinações é o gerar_celula do E18 com `mod == X` trocado por `X in mods` (as combinações escolhidas não juntam
pos_if com pos_call, que são exclusivos no retorno).
"""
import hashlib, itertools, json, random

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T

VERSAO = "lia-e20-tarefas/1"
_ARIT3, _CMP = T._ARIT3, T._CMP

FAMILIAS_TESTE = [("acum", ("pos_call",)), ("mapa", ("pre_var",)), ("conta", ("guarda",)),
                  ("acum", ("guarda", "pos_if")), ("mapa", ("pos_if", "pre_var")), ("conta", ("guarda", "pre_var"))]


def nome_familia(corpo, mods):
    return corpo + "+" + "+".join(sorted(mods))


def _sig_combo(r, corpo, mods):
    if "pre_var" in mods:
        return ((D.T_LIST, D.T_INT), {"acum": D.T_INT, "mapa": D.T_LIST, "conta": r.choice([D.T_DICT, D.T_INT])}[corpo]
                if not (corpo == "conta" and ("pos_if" in mods or "pos_call" in mods)) else D.T_INT)
    if corpo == "acum":
        return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_INT,), D.T_INT)])
    if corpo == "mapa":
        if "pos_call" in mods or "pos_if" in mods:
            return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_LIST), ((D.T_LIST,), D.T_LIST)])
        return r.choice([((D.T_LIST,), D.T_LIST), ((D.T_LIST, D.T_INT), D.T_LIST)])
    if "pos_if" in mods or "pos_call" in mods:
        return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT)])
    return r.choice([((D.T_LIST,), D.T_DICT), ((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_LIST, D.T_INT), D.T_DICT)])


def gerar_combo(r, corpo, mods):
    """cópia de e18_tarefas.gerar_celula com conjunto de modificadores"""
    mods = set(mods)
    sig = _sig_combo(r, corpo, mods)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    pre = []
    if "pre_var" in mods:
        e = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB", "MUL", "MOD"], 1)
        pre = [["SET_I", "I3", e]]
    lst = T._fonte(r, env)
    cenv = {**env, "X1": D.T_INT}
    if "pre_var" in mods:
        cenv["I3"] = D.T_INT
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        cenv[acc] = D.T_INT
        g = T17.rexpr(r, D.T_INT, {k: t for k, t in cenv.items() if k != acc}, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1")
        if "pre_var" in mods:
            g = [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        st = ["SET_I", acc, [r.choice(["ADD", "SUB", "MUL", "MAX", "MIN"] if "pos_call" not in mods else ["ADD", "SUB", "MUL"]), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        g = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1") if r.random() < 0.8 else "X1"
        if "pre_var" in mods:
            g = [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        k = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MOD", "MUL"], 1, precisa="X1") if r.random() < 0.75 else "X1"
        inc = "C1"
        if "pre_var" in mods:
            if r.random() < 0.5:
                inc = "I3"
            else:
                k = [r.choice(["ADD", "SUB"]), k, "I3"]
        st = ["DSET", acc, k, ["ADD", ["DGET", acc, k], inc]]
        tipo_acc = D.T_DICT
    corpo_bl = [st]
    if "guarda" in mods:
        c = T17.rexpr(r, D.T_BOOL, {kk: t for kk, t in cenv.items() if kk != acc}, _CMP + ["MOD", "ADD", "SUB"], 2, precisa="X1")
        corpo_bl = [["IF", c, [st], []]]
    s = pre + ini + [["FOR", "X1", lst, corpo_bl]]
    env2 = {**env, acc: tipo_acc}
    if "pre_var" in mods:
        env2["I3"] = D.T_INT
    ret_t = sig[1]

    def ret_simples():
        if corpo == "acum":
            ie = {kk: t for kk, t in env2.items() if t == D.T_INT}
            return acc if r.random() < 0.4 else T17.rexpr(r, D.T_INT, ie, _ARIT3, 1, precisa=acc)
        if corpo == "mapa":
            if ret_t != D.T_LIST:
                raise T17._Falha("mapa sem pos_call precisa retornar lista")
            return acc
        if ret_t == D.T_DICT:
            return acc
        kk = T17.rexpr(r, D.T_INT, {k2: t for k2, t in env.items() if t == D.T_INT}, ["ADD", "SUB"], 1) if ints and r.random() < 0.5 else "C%d" % r.randint(0, 6)
        return ["DGET", acc, kk]

    def ret_call():
        if corpo == "acum":
            op = r.choice(["ABS", "MIN", "MAX"])
            if op == "ABS":
                return ["ABS", r.choice([acc, ["SUB", acc, "C%d" % r.randint(2, 10)], ["SUB", acc, next(iter(ints), "C5")]])]
            outro = r.choice([k2 for k2 in ints] + ["C%d" % r.randint(1, 10)])
            return [op, acc, outro] if r.random() < 0.5 else [op, outro, acc]
        if corpo == "mapa":
            if ret_t == D.T_LIST:
                return [r.choice(["SORTED", "REV"]), acc]
            return [r.choice(["LEN", "SUM", "MAXL", "MINL"]), acc]
        if ret_t == D.T_DICT:
            raise T17._Falha("conta pos_call precisa retornar int")
        return ["DLEN", acc] if r.random() < 0.6 else ["ADD", ["DLEN", acc], "C%d" % r.randint(1, 5)]

    if "pos_call" in mods:
        return s + [["RET", ret_call()]], sig
    if "pos_if" in mods:
        if corpo == "acum":
            ie = {kk: t for kk, t in env2.items() if t == D.T_INT}
            c = T17.rexpr(r, D.T_BOOL, ie, _CMP + ["ADD", "SUB", "MOD"], 1, precisa=acc)
            a = T17.rexpr(r, D.T_INT, ie, _ARIT3, 1, precisa=acc)
            b = T17.rexpr(r, D.T_INT, ie, _ARIT3, 1)
        elif corpo == "mapa":
            q = [r.choice(["LEN", "SUM", "MAXL"]), acc]
            c = [r.choice(_CMP), q, r.choice(["C%d" % r.randint(1, 10)] + [k2 for k2 in ints])]
            if ret_t == D.T_LIST:
                a, b = acc, r.choice([[r.choice(["SORTED", "REV"]), acc], next(v for v, t in env.items() if t == D.T_LIST)])
            else:
                a, b = [r.choice(["LEN", "SUM", "MAXL", "MINL"]), acc], [r.choice(["LEN", "SUM"]), acc]
        else:
            q = r.choice([["DLEN", acc], ["DGET", acc, "C%d" % r.randint(0, 6)]])
            c = [r.choice(_CMP), q, r.choice(["C%d" % r.randint(1, 6)] + [k2 for k2 in ints])]
            if ret_t == D.T_DICT:
                raise T17._Falha("conta pos_if precisa retornar int")
            a = ["DGET", acc, "C%d" % r.randint(0, 6)]
            b = r.choice([["DLEN", acc], ["DGET", acc, "C%d" % r.randint(0, 6)]])
        return s + [["IF", c, [["RET", a]], []], ["RET", b]], sig
    return s + [["RET", ret_simples()]], sig


def criar_tarefa_combo(r, corpo, mods, frase, vistos, lacuna=False):
    """-> (tarefa, motivo). Exige os pares (corpo, mod) da família no programa e o esboço estrutural exato da família
    (pos_call extra é aceito quando vem do `if` pós-laço sobre o acumulador, como no treino do E18)."""
    try:
        ast, sig = gerar_combo(r, corpo, mods)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if not D.valido(toks, *sig):
        return None, "invalido"
    k = " ".join(toks)
    if k in vistos:
        return None, "duplicado"
    ast = D.analisar(toks, *sig)
    ps = T.pares(ast)
    if not {(corpo, m) for m in mods} <= ps or esboco_de_tokens(toks) != (corpo, tuple(sorted(m for m in mods if m in MODS_ESTRUT))):
        return None, "pares"
    lac = T.escolher_lacuna(r, ast, 7) if lacuna else None
    if lacuna and lac is None:
        return None, "sem_lacuna"
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, lac)
    if vis is None:
        return None, info
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = T.montar(r, 7, toks, sig, vis, outs[:4], ocu, T17.NOMES_A, frase, lac)
    t["celula"] = nome_familia(corpo, mods)
    t["pares"] = sorted("%s+%s" % p for p in ps)
    t["mutacao"] = info
    return t, None


# ------------------------------------------------------------------ esboços (gramática estrutural da busca)
MODS_ESTRUT = ("guarda", "pos_if", "pre_var")
CORPOS = ("acum", "mapa", "conta")


def esboco(corpo, mods):
    """lista de tokens com buracos '<int>', '<bool>', '<list>', '<ret>' (tipo do retorno da tarefa); nomes já canônicos."""
    mods = set(mods)
    out = []
    pv = "I1" if "pre_var" in mods else None
    acc = {"acum": ("I2" if pv else "I1"), "mapa": "L1", "conta": "D1"}[corpo]
    if pv:
        out += ["SET_I", pv, "<int>"]
    out += {"acum": ["SET_I", acc, "<int>"], "mapa": ["SET_L", acc, "EMPTYL"], "conta": ["SET_D", acc, "EMPTYD"]}[corpo]
    st = {"acum": ["SET_I", acc, "<int>"], "mapa": ["APPEND", acc, "<int>"], "conta": ["DSET", acc, "<int>", "<int>"]}[corpo]
    corpo_bl = ["IF", "<bool>", "{"] + st + ["}", "ELSE", "{", "}"] if "guarda" in mods else st
    out += ["FOR", "X1", "IN_", "<list>", "{"] + corpo_bl + ["}"]
    if "pos_if" in mods:
        out += ["IF", "<bool>", "{", "RET", "<ret>", "}", "ELSE", "{", "}"]
    out += ["RET", "<ret>"]
    return out


ESBOCOS = {(c, tuple(sorted(m))): esboco(c, m) for c in CORPOS for n in range(4) for m in itertools.combinations(MODS_ESTRUT, n)}


def pecas_de(corpo, mods):
    """as peças estruturais (rótulos fatorados) de um esboço"""
    return {"corpo": corpo, "guarda": "guarda" in mods, "pos_if": "pos_if" in mods, "pre_var": "pre_var" in mods}


def esboco_de_tokens(toks):
    """identifica o esboço de um programa (ou None se não pertence à gramática)"""
    for chave, sk in ESBOCOS.items():
        if _casa(sk, toks):
            return chave
    return None


def _casa(sk, toks):
    """casa o esboço contra os tokens consumindo cada buraco como UMA expressão completa"""
    i = 0
    for s in sk:
        if s.startswith("<"):
            need = 1
            while need:
                if i >= len(toks):
                    return False
                t = toks[i]; i += 1
                if t in D.STMTS or t in ("{", "}", "ELSE", "IN_"):
                    return False
                need += (len(D.OPS[t][1]) - 1) if t in D.OPS else -1
        else:
            if i >= len(toks) or toks[i] != s:
                return False
            i += 1
    return i == len(toks)

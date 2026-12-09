"""E23 (docs/avaliacao/E23.md §1): partições.

Desenvolvimento (não cego: as formas foram NOMEADAS no E22.md, mas nenhuma tarefa com elas foi gerada antes):
  * dev_in: as 9 famílias do val_in do E21 (in-dist), tarefas novas;
  * dev_ood: as formas do E22 (guarda composta AND/OR, expressão do corpo um nível mais funda) COMBINADAS com modificadores —
    combinação que nem o E22 previa (lá elas só existiam em famílias de 0–1 modificador). Família crítica
    acum+guarda+pre_var e o corpo acum com 30+ tarefas.
Teste (gerado só depois do congelamento; dimensões nunca geradas nem descritas antes do E23.md):
  * teste_in: as 9 famílias do dev_in, tarefas novas;
  * teste_ood: "guarda_acum" (a condição da guarda LÊ o acumulador) e "upd_chamada" (a expressão do corpo do laço contém
    uma chamada ABS/MIN/MAX). Nenhuma tarefa anterior (E18, E20, E21, E22, dev do E23) tem isso no mesmo papel; conferido por
    `novidade` na geração.
A referência só é lida pela geração, pela verificação e pelos diagnósticos marcados como tal.
"""
from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e21_tarefas as F21
from . import e21_buracos as H

VERSAO = "lia-e23-tarefas/1"
FAM_DEV_IN = [(f, ()) for f in F21.FAM_VAL_IN]
FAM_DEV_OOD = [  # ((corpo, mods), formas), n
    ((("acum", ("guarda", "pre_var")), ("guarda_composta",)), 30),
    ((("acum", ("pos_call",)), ("aninhada",)), 30),
    ((("acum", ("guarda", "pos_if")), ("guarda_composta",)), 15),
    ((("acum", ("pos_if", "pre_var")), ("aninhada",)), 15),
    ((("mapa", ("guarda", "pre_var")), ("guarda_composta",)), 15),
    ((("mapa", ("pos_call", "pre_var")), ("aninhada",)), 15),
    ((("conta", ("guarda", "pos_call")), ("guarda_composta",)), 15),
    ((("conta", ("guarda", "pre_var")), ("guarda_composta",)), 15),
]
FAM_TESTE_IN = FAM_DEV_IN
FAM_TESTE_OOD = [
    (("acum", ("guarda",)), ("guarda_acum",)),
    (("conta", ("guarda",)), ("guarda_acum",)),
    (("acum", ("pre_var",)), ("upd_chamada",)),
    (("mapa", ("guarda",)), ("upd_chamada",)),
    (("conta", ()), ("upd_chamada",)),
]
FORMAS = ("guarda_composta", "aninhada", "guarda_acum", "upd_chamada")
CRITICAS = {"acum": lambda nome: nome.startswith("acum+"), "acum+guarda+pre_var": lambda nome: nome.split("@")[0] == "acum+guarda+pre_var"}
_ARIT3, _CMP = E._ARIT3, E._CMP


def nome(f, formas=()):
    corpo, mods = f
    return E.nome_familia(corpo, mods) + "".join("@" + x for x in formas)


def prof(e):
    return 0 if isinstance(e, str) else 1 + max(prof(x) for x in e[1:])


def _leaf(r, ints):
    return r.choice(sorted(ints)) if ints and r.random() < 0.5 else "C%d" % r.randint(1, 10)


def _expr(r, env, aninhada, precisa="X1"):
    """expressão do corpo: normal = rexpr de profundidade 1 com X1 (como E18/E20); aninhada = um nível a mais: OP(prof 2, folha)"""
    if not aninhada:
        return T17.rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "MOD"], 1, precisa=precisa)
    ints = {k for k, t in env.items() if t == D.T_INT}
    for _ in range(200):
        g = T17.rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "MOD"], 1, precisa=precisa)
        if prof(g) != 1:
            continue
        op = r.choice(_ARIT3)
        e = [op, g, _leaf(r, ints - {precisa})] if r.random() < 0.6 else [op, _leaf(r, ints - {precisa}), g]
        if not D.degenerado([["RET", e]]):
            return e
    raise T17._Falha("aninhar")


def _chamada(r, g, ints):
    op = r.choice(["ABS", "MIN", "MAX"])
    if op == "ABS":
        return ["ABS", g]
    k = _leaf(r, ints) if ints else "C%d" % r.randint(1, 10)
    return [op, g, k] if r.random() < 0.5 else [op, k, g]


def gerar(r, corpo, mods, formas=()):
    """gerador do E20 (e20_tarefas.gerar_combo) com as formas como opções explícitas"""
    mods, formas = set(mods), set(formas)
    if not formas:
        return E.gerar_combo(r, corpo, mods)
    if formas & {"guarda_composta", "guarda_acum"} and "guarda" not in mods:
        raise ValueError("forma de guarda sem guarda")
    sig = E._sig_combo(r, corpo, mods)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    pre = []
    if "pre_var" in mods:
        pre = [["SET_I", "I3", T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB", "MUL", "MOD"], 1)]]
    lst = T._fonte(r, env)
    cenv = {**env, "X1": D.T_INT}
    if "pre_var" in mods:
        cenv["I3"] = D.T_INT
    anin = "aninhada" in formas
    cham = "upd_chamada" in formas

    def com_pre(g):
        if "pre_var" in mods:
            return [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        return g
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        cenv[acc] = D.T_INT
        g = com_pre(_expr(r, {k: t for k, t in cenv.items() if k != acc}, anin))
        if cham:
            g = _chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k not in (acc, "X1")})
        st = ["SET_I", acc, [r.choice(["ADD", "SUB", "MUL", "MAX", "MIN"] if "pos_call" not in mods else ["ADD", "SUB", "MUL"]), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        g = com_pre(_expr(r, cenv, anin) if (anin or r.random() < 0.8) else "X1")
        if cham:
            g = _chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k != "X1"})
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        k = _expr(r, cenv, anin) if (anin or r.random() < 0.75) else "X1"
        if cham:
            k = _chamada(r, k, {kk for kk, t in cenv.items() if t == D.T_INT and kk != "X1"})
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
        genv = {kk: t for kk, t in cenv.items() if kk != acc}
        ops = _CMP + ["MOD", "ADD", "SUB"]
        if "guarda_composta" in formas:
            c1 = T17.rexpr(r, D.T_BOOL, genv, ops, 2, precisa="X1")
            c2 = T17.rexpr(r, D.T_BOOL, genv, ops, 2)
            if c1[0] not in _CMP or c2[0] not in _CMP or c1 == c2:
                raise T17._Falha("guarda_composta")
            c = [r.choice(["AND", "OR"]), c1, c2]
        elif "guarda_acum" in formas:
            if corpo == "acum":
                lado = T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1") if r.random() < 0.5 else "X1"
                c = [r.choice(_CMP), acc, lado] if r.random() < 0.5 else [r.choice(_CMP), lado, acc]
            elif corpo == "conta":
                kk = st[2]
                c = ["NOT", ["HAS", acc, kk]] if r.random() < 0.5 else [r.choice(["LT", "LE"]), ["DGET", acc, kk], "C%d" % r.randint(1, 3)]
            else:
                c = [r.choice(_CMP), ["LEN", acc], T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1")]
        else:
            c = T17.rexpr(r, D.T_BOOL, genv, ops, 2, precisa="X1")
        corpo_bl = [["IF", c, [st], []]]
    s = pre + ini + [["FOR", "X1", lst, corpo_bl]]
    env2 = {**env, acc: tipo_acc}
    if "pre_var" in mods:
        env2["I3"] = D.T_INT
    ret_t = sig[1]
    # retorno: o mesmo do E20 (gerar_combo), reconstruído aqui para aceitar o corpo novo
    ie = {kk: t for kk, t in env2.items() if t == D.T_INT}
    if "pos_call" in mods:
        if corpo == "acum":
            op = r.choice(["ABS", "MIN", "MAX"])
            if op == "ABS":
                rt = ["ABS", r.choice([acc, ["SUB", acc, "C%d" % r.randint(2, 10)], ["SUB", acc, next(iter(ints), "C5")]])]
            else:
                outro = r.choice([k2 for k2 in ints] + ["C%d" % r.randint(1, 10)])
                rt = [op, acc, outro] if r.random() < 0.5 else [op, outro, acc]
        elif corpo == "mapa":
            rt = [r.choice(["SORTED", "REV"]), acc] if ret_t == D.T_LIST else [r.choice(["LEN", "SUM", "MAXL", "MINL"]), acc]
        else:
            if ret_t == D.T_DICT:
                raise T17._Falha("conta pos_call precisa retornar int")
            rt = ["DLEN", acc] if r.random() < 0.6 else ["ADD", ["DLEN", acc], "C%d" % r.randint(1, 5)]
        return s + [["RET", rt]], sig
    if "pos_if" in mods:
        if corpo == "acum":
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
    if corpo == "acum":
        rt = acc if r.random() < 0.4 else T17.rexpr(r, D.T_INT, ie, _ARIT3, 1, precisa=acc)
    elif corpo == "mapa":
        if ret_t != D.T_LIST:
            raise T17._Falha("mapa sem pos_call precisa retornar lista")
        rt = acc
    elif ret_t == D.T_DICT:
        rt = acc
    else:
        kk = T17.rexpr(r, D.T_INT, {k2: t for k2, t in env.items() if t == D.T_INT}, ["ADD", "SUB"], 1) if ints and r.random() < 0.5 else "C%d" % r.randint(0, 6)
        rt = ["DGET", acc, kk]
    return s + [["RET", rt]], sig


# ------------------------------------------------------------------ papéis do corpo e conferência das formas
_PAPEL_CORPO = {"acum": "acum.upd", "mapa": "mapa.item", "conta": "conta.chave"}
_CHAMADAS = {"ABS", "MIN", "MAX"}


def papeis_ref(toks):
    """{papel: árvore} da referência (só geração/diagnóstico)"""
    from . import e21_pontuar as Q
    ch = E.esboco_de_tokens(toks)
    if ch is None:
        return None, None
    return ch, {p: H._arv(e) for p, e in zip(Q.papeis(ch), H.buracos(E.ESBOCOS[ch], toks))}


def _vars(e):
    return {e} if isinstance(e, str) else set().union(*[_vars(x) for x in e[1:]])


def _ops(e):
    return set() if isinstance(e, str) else {e[0]}.union(*[_ops(x) for x in e[1:]])


def _corpo_expr(ch, bs):
    """expressão do corpo SEM o acumulador externo (acum: OP(acc, g) -> g; conta: a chave)"""
    e = bs.get(_PAPEL_CORPO[ch[0]])
    if e is None:
        return None
    if ch[0] == "acum" and isinstance(e, list) and len(e) == 3:
        acc = "I2" if "pre_var" in ch[1] else "I1"
        return e[2] if e[1] == acc else e[1] if e[2] == acc else e
    return e


def tracos(toks):
    """traços estruturais usados para conferir formas e novidade: {guarda_composta, guarda_acum, upd_chamada, prof_corpo}"""
    ch, bs = papeis_ref(toks)
    if ch is None:
        return None
    acc = {"acum": ("I2" if "pre_var" in ch[1] else "I1"), "mapa": "L1", "conta": "D1"}[ch[0]]
    g = bs.get("guarda.cond")
    ce = _corpo_expr(ch, bs)
    return {"esboco": ch,
            "guarda_composta": isinstance(g, list) and g[0] in ("AND", "OR"),
            "guarda_acum": g is not None and acc in _vars(g),
            "upd_chamada": ce is not None and bool(_ops(ce) & _CHAMADAS),
            "prof_corpo": prof(ce) if ce is not None else None}


def forma_ok(toks, formas, prof_max_normal):
    tr = tracos(toks)
    if tr is None:
        return False
    for f in formas:
        if f == "aninhada":
            if tr["prof_corpo"] is None or tr["prof_corpo"] <= prof_max_normal.get((tr["esboco"][0], "pre_var" in tr["esboco"][1]), 99):
                return False
        elif not tr[f]:
            return False
    return True


def criar(r, f, formas, frase, vistos, prof_max_normal):
    """-> (tarefa, motivo). Sem formas: exatamente o gerador do E21 (in-dist)."""
    corpo, mods = f
    if not formas:
        return F21.criar(r, f, frase, vistos)
    try:
        ast, sig = gerar(r, corpo, mods, formas)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if len(toks) > D.LIM.max_tokens or not D.valido(toks, *sig):
        return None, "invalido"
    if " ".join(toks) in vistos:
        return None, "duplicado"
    ast = D.analisar(toks, *sig)
    ps = T.pares(ast)
    if not {(corpo, m) for m in mods} <= ps or E.esboco_de_tokens(toks) != (corpo, tuple(sorted(m for m in mods if m in E.MODS_ESTRUT))):
        return None, "pares"
    if not forma_ok(toks, formas, prof_max_normal):
        return None, "forma"
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, None)
    if vis is None:
        return None, info
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = T.montar(r, 7, toks, sig, vis, outs[:4], ocu, T17.NOMES_A, frase, None)
    t["celula"] = E.nome_familia(corpo, mods)
    t["pares"] = sorted("%s+%s" % p for p in ps)
    t["mutacao"] = info
    t["formas"] = list(formas)
    return t, None

"""E27 (docs/avaliacao/E27.md §1): famílias-alvo nas células do E26, variantes de guarda e partições.

Variantes (aplicadas sobre a AST do gerador do E26, antes da canonicalização; só em células com guarda):
  * simples:  a guarda do E26;
  * forma:    (só has/dget) dget: um dos 6 comparadores contra constante C1..C4 ou variável inteira;
              has: "não é chave" com outra expressão de X1 no lugar da chave da atualização;
  * composta: AND/OR da guarda da célula com uma comparação normal (que não lê o acumulador);
  * aninhada: o lado da guarda que não é o acumulador ganha um nível (expressão OP(prof 2, folha) do E23).
Holdout: FA-A com "ret_aninhado" (dimensão do E24, nunca gerada): o retorno vira OP(OP(acc, folha), folha).
A célula de um programa com guarda composta é a célula da parte que lê o acumulador (ou da 1ª parte, se nenhuma lê).
A referência só é lida pela geração, pela verificação e pelos diagnósticos marcados como tal.
"""
from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e23_tarefas as F23
from . import e26_tarefas as F

VERSAO = "lia-e27-tarefas/1"
ALVO_A = [("acum", "-", "c", 1), ("acum", "g", "c", 1)]
ALVO_B = [("conta", "has", "u", 0), ("conta", "dget", "u", 0), ("conta", "has", "u", 1), ("conta", "dget", "u", 1),
          ("conta", "dget", "c", 0)]
ALVO = ALVO_A + ALVO_B
RESERVA = [("acum", "cmp", "c", 1), ("conta", "dget", "c", 1)]          # trios do E26: só no holdout
FAMILIA = {**{c: "FA-A" for c in ALVO_A + RESERVA[:1]}, **{c: "FA-B" for c in ALVO_B + RESERVA[1:]}}
CEL_BASE = list(F.CEL_TREINO)                                           # 27 células de ordem ≤ 1 do E26
CEL_OOD = [c for c in F.CEL_DEV if c not in ALVO]                       # pares do E26 que não são alvo
VAR_EXTRA = [c for c in F.CEL_TREINO if c[1] in ("has", "in", "len", "cmp") and c not in ALVO]   # composta/aninhada para variedade
VARIANTES = ("simples", "forma", "composta", "aninhada")
_CMP, _ARIT3 = E._CMP, E._ARIT3


def variantes(cel):
    g = cel[1]
    if g == "-":
        return ("simples",)
    if g in ("has", "dget"):
        return VARIANTES
    return ("simples", "composta", "aninhada")


def _acc(corpo):
    return {"acum": "I1", "mapa": "L1", "conta": "D1"}[corpo]


def _genv(sig, cel):
    env = {**T17._env(sig), "X1": D.T_INT}
    if cel[3]:
        env["I3"] = D.T_INT
    return {k: t for k, t in env.items() if k != _acc(cel[0])}


def _ints(env):
    return {k for k, t in env.items() if t == D.T_INT}


def _cmp_normal(r, genv, evitar=None):
    c = T17.rexpr(r, D.T_BOOL, genv, _CMP + ["MOD", "ADD", "SUB"], 2, precisa="X1")
    if c[0] not in _CMP or c == evitar:
        raise T17._Falha("cmp_normal")
    return c


def _transformar_guarda(r, cel, var, cond, chave, genv):
    corpo, gk, _u, _p = cel
    acc = _acc(corpo)
    if var == "simples":
        return cond
    if var == "composta":
        c2 = _cmp_normal(r, genv, cond)
        op = r.choice(["AND", "OR"])
        return [op, cond, c2] if r.random() < 0.5 else [op, c2, cond]
    if var == "forma":
        if gk == "dget":
            rhs = "C%d" % r.randint(1, 4) if r.random() < 0.5 else r.choice(sorted(_ints(genv)))
            return [r.choice(_CMP), ["DGET", acc, chave], rhs]
        if gk == "has":
            k2 = T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1")
            if k2 == chave:
                raise T17._Falha("forma_has")
            return ["NOT", ["HAS", acc, k2]]
        raise ValueError((gk, var))
    if var == "aninhada":
        deep = F23._expr(r, genv, True)
        if gk == "g":
            return [r.choice(_CMP), deep, F23._leaf(r, _ints(genv) - {"X1"})]
        if gk == "cmp":
            return [r.choice(_CMP), acc, deep] if r.random() < 0.5 else [r.choice(_CMP), deep, acc]
        if gk == "dget":
            return [cond[0], ["DGET", acc, chave], deep]
        if gk == "has":
            return ["NOT", ["HAS", acc, deep]]
        if gk == "len":
            return [r.choice(_CMP), ["LEN", acc], deep]
        if gk == "in":
            return ["NOT", ["IN", deep, acc]]
    raise ValueError((gk, var))


def _ret_aninhado(r, ast, cel, sig):
    """E24 ret_aninhado no retorno do acumulador: OP(OP(acc, folha), folha) (com o acumulador)"""
    acc = _acc(cel[0])
    ints = _ints(_genv(sig, cel)) - {"X1"}
    ints_acc = {k: D.T_INT for k in ints | {acc}}
    g = T17.rexpr(r, D.T_INT, ints_acc, _ARIT3, 1, precisa=acc)
    if F23.prof(g) != 1:
        raise T17._Falha("ret_aninhado")
    e = [r.choice(_ARIT3), g, F23._leaf(r, ints)] if r.random() < 0.6 else [r.choice(_ARIT3), F23._leaf(r, ints), g]
    if D.degenerado([["RET", e]]):
        raise T17._Falha("ret_aninhado")
    return ast[:-1] + [["RET", e]]


def gerar(r, cel, var="simples", ret_aninhado=False):
    if var not in variantes(cel):
        raise ValueError((cel, var))
    ast, sig = F.gerar(r, cel)
    if var != "simples":
        loop = next(s for s in ast if s[0] == "FOR")
        nd = loop[3][0]
        st = nd[2][0]
        chave = st[2] if cel[0] == "conta" else None
        nd[1] = _transformar_guarda(r, cel, var, nd[1], chave, _genv(sig, cel))
    if ret_aninhado:
        if cel[0] != "acum":
            raise ValueError("ret_aninhado só em acum")
        ast = _ret_aninhado(r, ast, cel, sig)
    return ast, sig


# ------------------------------------------------------------------ classificação
def _plano(e):
    return [e] if isinstance(e, str) else [e[0]] + [x for a in e[1:] for x in _plano(a)]


def reduzir_composta(toks):
    """-> (tokens com a guarda composta trocada pela parte que lê o acumulador, composta?)"""
    ch = E.esboco_de_tokens(toks)
    if ch is None or "guarda" not in ch[1]:
        return toks, False
    from . import e21_pontuar as Q
    sk = E.ESBOCOS[ch]
    bs = H.buracos(sk, toks)
    i = list(Q.papeis(ch)).index("guarda.cond")
    g = H._arv(bs[i])
    if not (isinstance(g, list) and g[0] in ("AND", "OR")):
        return toks, False
    corpo = ch[0]
    acc = {"acum": ("I2" if "pre_var" in ch[1] else "I1"), "mapa": "L1", "conta": "D1"}[corpo]
    parte = next((p for p in g[1:] if acc in F23._vars(p)), g[1])
    bs = list(bs); bs[i] = _plano(parte)
    return H.montar(sk, bs), True


def celula_de(toks):
    """célula do E26 (a de guarda composta é a da parte que lê o acumulador) ou None"""
    t2, _comp = reduzir_composta(toks)
    return F.celula_de(t2)


def familia(cel):
    return FAMILIA.get(tuple(cel))


# ------------------------------------------------------------------ teste discriminante
def _mutantes(ast, cel):
    out = list(F._mutantes_alvo(ast, cel))
    loop = next(s for s in ast if s[0] == "FOR")
    nd = loop[3][0]
    if nd[0] == "IF" and isinstance(nd[1], list) and nd[1][0] in ("AND", "OR"):
        for parte in nd[1][1:]:
            out.append(("parte", [F._subst_eq(s, nd[1], parte) if s is loop else s for s in ast]))
    return out


def discriminante(ast, cel, vis):
    for tipo, m in _mutantes(ast, cel):
        if all(T.saida(m, a) == T.saida(ast, a) for a in vis):
            return False, "inocua_" + tipo
    return True, None


def criar(r, cel, var, frase, vistos, ret_aninhado=False):
    """-> (tarefa, motivo)"""
    try:
        ast, sig = gerar(r, cel, var, ret_aninhado)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if len(toks) > D.LIM.max_tokens or not D.valido(toks, *sig):
        return None, "invalido"
    if " ".join(toks) in vistos:
        return None, "duplicado"
    ast = D.analisar(toks, *sig)
    if E.esboco_de_tokens(toks) != (cel[0], F.mods(cel)):
        return None, "esboco"
    if celula_de(toks) != tuple(cel):
        return None, "celula"
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, None)
    if vis is None:
        return None, info
    ok, mot = discriminante(ast, cel, vis)
    if not ok:
        return None, mot
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = T.montar(r, 7, toks, sig, vis, outs[:4], ocu, T17.NOMES_A, frase, None)
    t["celula"] = E.nome_familia(cel[0], F.mods(cel))
    t["celula_e26"] = F.nome(cel)
    t["ordem"] = F.ordem(cel)
    t["variante"] = var
    t["ret_aninhado"] = bool(ret_aninhado)
    t["familia_alvo"] = familia(cel)
    t["mutacao"] = info
    return t, None

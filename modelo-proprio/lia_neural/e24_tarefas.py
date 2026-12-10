"""E24 (docs/avaliacao/E24.md §1): partições.

Treino novo (estruturas básicas, cada uma SOZINHA; usado só na continuação do treino do gerador):
  * guarda composta AND/OR de duas comparações, com cada corpo e só o modificador guarda;
  * expressão do corpo aninhada (um nível acima do normal), com cada corpo e nenhum modificador.
Desenvolvimento (composições dessas estruturas que nunca foram geradas no E18–E23 nem no treino novo):
  * dev_in: as 9 famílias do val_in do E21 (in-dist), tarefas novas;
  * dev_ood: guarda composta E aninhamento no MESMO programa, e cada um com modificadores que o treino novo não combina.
Holdout estrutural (gerado só depois do congelamento; dimensões nunca geradas nem descritas antes do E24.md):
  * teste_in: as 9 famílias do dev_in, tarefas novas;
  * teste_ood: "pos_if_composta" (a condição do if depois do laço é AND/OR de duas comparações) e "ret_aninhado" (a expressão
    do retorno final tem um nível a mais que em qualquer dado anterior). Estruturas aprendidas em PAPÉIS novos.
A referência só é lida pela geração, pela verificação e pelos diagnósticos marcados como tal.
"""
from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e21_tarefas as F21
from . import e23_tarefas as F23

VERSAO = "lia-e24-tarefas/1"
FAM_TREINO = [  # ((corpo, mods), formas)
    (("acum", ("guarda",)), ("guarda_composta",)),
    (("mapa", ("guarda",)), ("guarda_composta",)),
    (("conta", ("guarda",)), ("guarda_composta",)),
    (("acum", ()), ("aninhada",)),
    (("mapa", ()), ("aninhada",)),
    (("conta", ()), ("aninhada",)),
]
FAM_DEV_IN = [(f, ()) for f in F21.FAM_VAL_IN]
FAM_DEV_OOD = [  # ((corpo, mods), formas), n
    ((("acum", ("guarda", "pre_var")), ("guarda_composta", "aninhada")), 30),
    ((("acum", ("guarda",)), ("guarda_composta", "aninhada")), 30),
    ((("acum", ("guarda", "pos_call")), ("guarda_composta",)), 15),
    ((("acum", ("pos_call", "pre_var")), ("aninhada",)), 15),
    ((("mapa", ("guarda",)), ("guarda_composta", "aninhada")), 15),
    ((("conta", ("guarda", "pos_if")), ("guarda_composta",)), 15),
    ((("mapa", ("guarda", "pos_if")), ("guarda_composta",)), 15),
]
FAM_TESTE_IN = FAM_DEV_IN
FAM_TESTE_OOD = [
    (("acum", ("pos_if",)), ("pos_if_composta",)),
    (("conta", ("pos_if",)), ("pos_if_composta",)),
    (("acum", ()), ("ret_aninhado",)),
    (("acum", ("guarda",)), ("ret_aninhado",)),
]
HOLDOUT = ("pos_if_composta", "ret_aninhado")
CRITICAS = {"acum": lambda nome: nome.startswith("acum"), "acum+guarda+pre_var": lambda nome: nome.split("@")[0] == "acum+guarda+pre_var"}
_ARIT3, _CMP = E._ARIT3, E._CMP
_ARIT_OPS = {"ADD", "SUB", "MUL", "MOD", "FDIV"}


def nome(f, formas=()):
    return F23.nome(f, formas)


def _leaf(r, ints):
    return F23._leaf(r, ints)


def gerar(r, corpo, mods, formas=()):
    """gerador do E23 (formas guarda_composta, aninhada, guarda_acum, upd_chamada) + as duas formas do holdout, aplicadas
    sobre a AST: pos_if_composta troca a condição do if depois do laço por AND/OR dela com outra comparação; ret_aninhado
    troca a expressão do retorno final por OP(OP(acc, folha), folha) (com o acumulador)."""
    base = tuple(f for f in formas if f not in HOLDOUT)
    if "pos_if_composta" in formas and "pos_if" not in mods:
        raise ValueError("pos_if_composta sem pos_if")
    if "ret_aninhado" in formas and ("pos_if" in mods or "pos_call" in mods or corpo != "acum"):
        raise ValueError("ret_aninhado só no retorno simples do acumulador")
    ast, sig = F23.gerar(r, corpo, mods, base) if base else E.gerar_combo(r, corpo, set(mods))
    if not set(formas) & set(HOLDOUT):
        return ast, sig
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    acc = {"acum": "I1", "mapa": "L1", "conta": "D1"}[corpo]
    if "pre_var" in mods:
        ints["I3"] = D.T_INT
    if corpo == "acum":
        ints[acc] = D.T_INT
    if "pos_if_composta" in formas:
        k = next(j for j, s in enumerate(ast) if s[0] == "IF")
        c = ast[k][1]
        c2 = T17.rexpr(r, D.T_BOOL, {kk: t for kk, t in ints.items() if kk != acc}, _CMP + ["ADD", "SUB", "MOD"], 1)
        if c2[0] not in _CMP or c2 == c:
            raise T17._Falha("pos_if_composta")
        ast[k] = ["IF", [r.choice(["AND", "OR"]), c, c2] if r.random() < 0.5 else [r.choice(["AND", "OR"]), c2, c], ast[k][2], ast[k][3]]
    if "ret_aninhado" in formas:
        g = T17.rexpr(r, D.T_INT, ints, _ARIT3, 1, precisa=acc)
        if F23.prof(g) != 1:
            raise T17._Falha("ret_aninhado")
        outros = {kk for kk in ints if kk != acc}
        e = [r.choice(_ARIT3), g, _leaf(r, outros)] if r.random() < 0.6 else [r.choice(_ARIT3), _leaf(r, outros), g]
        if D.degenerado([["RET", e]]):
            raise T17._Falha("ret_aninhado")
        ast[-1] = ["RET", e]
    return ast, sig


def tracos(toks):
    """traços do E23 + pos_if_composta (condição do if de depois do laço é AND/OR) + prof_ret (profundidade do retorno final)
    + ret_arit (o retorno final só tem operações aritméticas)"""
    tr = F23.tracos(toks)
    if tr is None:
        return None
    ch, bs = F23.papeis_ref(toks)
    tr = dict(tr)
    c = bs.get("posif.cond")
    tr["pos_if_composta"] = isinstance(c, list) and c[0] in ("AND", "OR")
    rt = bs.get("ret")
    tr["prof_ret"] = F23.prof(rt) if rt is not None else None
    tr["ret_arit"] = rt is not None and F23._ops(rt) <= _ARIT_OPS     # retorno só com aritmética (sem chamada)
    return tr


def assinatura(toks):
    """chave estrutural usada na conferência de novidade: (esboço, guarda_composta, aninhada?, guarda_acum, upd_chamada,
    pos_if_composta, prof_corpo, prof_ret)"""
    tr = tracos(toks)
    if tr is None:
        return None
    return (tr["esboco"][0], tuple(tr["esboco"][1]), tr["guarda_composta"], tr["guarda_acum"], tr["upd_chamada"], tr["pos_if_composta"],
            tr["prof_corpo"], tr["prof_ret"])


def forma_ok(toks, formas, pm, pm_ret):
    tr = tracos(toks)
    if tr is None:
        return False
    for f in formas:
        if f == "aninhada":
            if tr["prof_corpo"] is None or tr["prof_corpo"] <= pm.get((tr["esboco"][0], "pre_var" in tr["esboco"][1]), 99):
                return False
        elif f == "ret_aninhado":
            if not tr["ret_arit"] or tr["prof_ret"] is None or tr["prof_ret"] <= pm_ret:
                return False
        elif not tr[f]:
            return False
    return True


def criar(r, f, formas, frase, vistos, pm, pm_ret=99):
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
    if not forma_ok(toks, formas, pm, pm_ret):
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

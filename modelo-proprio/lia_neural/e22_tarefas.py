"""E22: partições e a dimensão estrutural nova do teste (formas de expressão nunca geradas antes).

Desenvolvimento (tudo já descrito em relatórios: NÃO é teste cego):
  * dev_in: as 9 famílias do val_in do E21 (6 células de treino do E18 + 3 simples), tarefas novas;
  * dev_ood: as 18 famílias de 2+ modificadores reservadas no E21 (nunca geradas, mas nomeadas no E21.md), tarefas novas.
Teste (gerado só depois do congelamento):
  * teste_in: as 9 famílias do dev_in, tarefas novas (não inferioridade, C4);
  * teste_ood: dimensão NOVA de forma de expressão, sobre famílias de 0–1 modificador:
      - "guarda_composta": a condição da guarda é AND/OR de duas comparações (corpo+guarda). Nenhuma guarda do treino do
        E18, do treino_div, do E20 ou do E21 tem conectivo lógico (AND/OR só aparecem no currículo do E17, fora de esboço);
      - "aninhada": a expressão do corpo do laço (atualização do acumulador, item do mapa, chave da contagem) ganha um nível
        a mais de aritmética do que qualquer tarefa anterior no mesmo papel (corpo+simples).
A referência só é lida pela verificação e pelos diagnósticos marcados como tal.
"""
import random

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e21_tarefas as F21

VERSAO = "lia-e22-tarefas/1"
FAM_DEV_IN = list(F21.FAM_VAL_IN)
FAM_DEV_OOD = list(F21.FAM_TESTE)
FAM_TESTE_IN = list(F21.FAM_VAL_IN)
FAM_TESTE_OOD = [((c, ("guarda",)), "guarda_composta") for c in E.CORPOS] + [((c, ()), "aninhada") for c in ("acum", "mapa")]
_ARIT3 = E._ARIT3


def nome(f, forma="normal"):
    return F21.nome(f) + ("" if forma == "normal" else "@" + forma)


def prof(e):
    return 0 if isinstance(e, str) else 1 + max(prof(x) for x in e[1:])


def _leaf(r, ints):
    return r.choice(sorted(ints)) if ints and r.random() < 0.5 else "C%d" % r.randint(1, 10)


def _aninhar(r, env, precisa="X1"):
    """expressão inteira de profundidade exatamente 3: OP(rexpr prof 2 com X1, folha) — um nível acima do treino"""
    ints = {k for k, t in env.items() if t == D.T_INT}
    for _ in range(200):
        g = T17.rexpr(r, D.T_INT, env, ["ADD", "SUB", "MUL", "MOD"], 2, precisa=precisa)
        if prof(g) != 2:
            continue
        op = r.choice(_ARIT3)
        e = [op, g, _leaf(r, ints - {precisa})] if r.random() < 0.6 else [op, _leaf(r, ints - {precisa}), g]
        if not D.degenerado([["RET", e]]):
            return e
    raise T17._Falha("aninhar")


def gerar_combo(r, corpo, mods, forma="normal"):
    """cópia de e20_tarefas.gerar_combo com a forma nova (só nas famílias do teste_ood)"""
    if forma == "normal":
        return E.gerar_combo(r, corpo, mods)
    mods = set(mods)
    if forma == "guarda_composta" and mods != {"guarda"} or forma == "aninhada" and (mods or corpo == "conta"):
        raise ValueError("forma %s só em %s" % (forma, "corpo+guarda" if forma == "guarda_composta" else "corpo+simples"))
    sig = E._sig_combo(r, corpo, mods)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    lst = T._fonte(r, env)
    cenv = {**env, "X1": D.T_INT}
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        cenv[acc] = D.T_INT
        g_env = {k: t for k, t in cenv.items() if k != acc}
        g = _aninhar(r, g_env) if forma == "aninhada" else T17.rexpr(r, D.T_INT, g_env, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1")
        st = ["SET_I", acc, [r.choice(["ADD", "SUB", "MUL", "MAX", "MIN"]), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        if forma == "aninhada":
            g = _aninhar(r, cenv)
        else:
            g = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1") if r.random() < 0.8 else "X1"
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        if forma == "aninhada":
            k = _aninhar(r, cenv)
        else:
            k = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MOD", "MUL"], 1, precisa="X1") if r.random() < 0.75 else "X1"
        st = ["DSET", acc, k, ["ADD", ["DGET", acc, k], "C1"]]
        tipo_acc = D.T_DICT
    corpo_bl = [st]
    if forma == "guarda_composta":
        genv = {kk: t for kk, t in cenv.items() if kk != acc}
        ops = E._CMP + ["MOD", "ADD", "SUB"]
        c1 = T17.rexpr(r, D.T_BOOL, genv, ops, 2, precisa="X1")
        c2 = T17.rexpr(r, D.T_BOOL, genv, ops, 2)
        if c1[0] not in E._CMP or c2[0] not in E._CMP or c1 == c2:
            raise T17._Falha("guarda_composta")
        c = [r.choice(["AND", "OR"]), c1, c2]
        corpo_bl = [["IF", c, [st], []]]
    s = ini + [["FOR", "X1", lst, corpo_bl]]
    env2 = {**env, acc: tipo_acc}
    ret_t = sig[1]
    if corpo == "acum":
        ie = {kk: t for kk, t in env2.items() if t == D.T_INT}
        ret = acc if r.random() < 0.4 else T17.rexpr(r, D.T_INT, ie, _ARIT3, 1, precisa=acc)
    elif corpo == "mapa":
        if ret_t != D.T_LIST:
            raise T17._Falha("mapa sem pos_call precisa retornar lista")
        ret = acc
    elif ret_t == D.T_DICT:
        ret = acc
    else:
        kk = T17.rexpr(r, D.T_INT, {k2: t for k2, t in env.items() if t == D.T_INT}, ["ADD", "SUB"], 1) if ints and r.random() < 0.5 else "C%d" % r.randint(0, 6)
        ret = ["DGET", acc, kk]
    return s + [["RET", ret]], sig


def forma_ok(toks, sig, forma):
    """confere a forma nova na tarefa gerada (lê a referência: só geração)"""
    if forma == "normal":
        return True
    from . import e21_buracos as H
    from . import e21_pontuar as Q
    ch = E.esboco_de_tokens(toks)
    if ch is None:
        return False
    ps = Q.papeis(ch)
    bs = {p: H._arv(e) for p, e in zip(ps, H.buracos(E.ESBOCOS[ch], toks))}
    if forma == "guarda_composta":
        g = bs.get("guarda.cond")
        return isinstance(g, list) and g[0] in ("AND", "OR")
    papel = {"acum": "acum.upd", "mapa": "mapa.item", "conta": "conta.chave"}[ch[0]]
    e = bs.get(papel)
    if e is None:
        return False
    return prof(e) >= (4 if papel == "acum.upd" else 3)


def criar(r, f, forma, frase, vistos):
    """-> (tarefa, motivo); forma normal = exatamente o gerador do E20/E21"""
    corpo, mods = f
    if forma == "normal":
        return F21.criar(r, f, frase, vistos)
    try:
        ast, sig = gerar_combo(r, corpo, mods, forma)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if not D.valido(toks, *sig):
        return None, "invalido"
    if " ".join(toks) in vistos:
        return None, "duplicado"
    if len(toks) > D.LIM.max_tokens:
        return None, "longo"
    ast = D.analisar(toks, *sig)
    ps = T.pares(ast)
    if not {(corpo, m) for m in mods} <= ps or E.esboco_de_tokens(toks) != (corpo, tuple(sorted(mods))):
        return None, "pares"
    if not forma_ok(toks, sig, forma):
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
    t["forma"] = forma
    return t, None

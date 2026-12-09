"""E21: decomposição por buracos e candidatos por buraco SEM consultar a referência.

Para um esboço e seus preenchimentos pelo gerador E18 (fluxo do E20), os candidatos de cada buraco são:
  (a) as expressões que os preenchimentos puseram naquele buraco;
  (b) as subexpressões de TODOS os buracos de todos os preenchimentos (transplante entre buracos);
  (d) folhas: variáveis (as dos preenchimentos, os parâmetros e os locais DECLARADOS pelo esboço) e constantes do contrato;
  (c) vizinhos de uma edição das expressões de (a): troca de operador no grupo, constante (±1, constantes citadas no
      contrato, C0, C1), troca de variável (variáveis presentes nos preenchimentos e parâmetros), troca de argumentos,
      rotação de árvore binária, remoção de chamada unária.
Validade de tipo: cada candidato é posto no 1º preenchimento válido e conferido pelo autômato.
"""
import json, re

from . import e17_dsl as D
from . import e18_contrato as K
from . import e18_tarefas as T
from . import e19_ranking as Rk

VERSAO = "lia-e21-buracos/1"
EXTRA = True
MAX_CAND = 200          # teto por buraco (ordem fixa: (a), (b), (c)), independente de pontuador


def _arv(toks):
    it = iter(toks)

    def ex():
        t = next(it)
        return [t] + [ex() for _ in D.OPS[t][1]] if t in D.OPS else t
    e = ex()
    return e


def _ser(e):
    out = []

    def f(x):
        if isinstance(x, str):
            out.append(x)
        else:
            out.append(x[0]); [f(y) for y in x[1:]]
    f(e)
    return out


def buracos(sk, toks):
    """-> lista de expressões (listas de tokens), uma por buraco, na ordem do esboço"""
    out, i = [], 0
    for s in sk:
        if s.startswith("<"):
            need, ini = 1, i
            while need:
                t = toks[i]; i += 1
                need += (len(D.OPS[t][1]) - 1) if t in D.OPS else -1
            out.append(toks[ini:i])
        else:
            i += 1
    return out


def montar(sk, exprs):
    out, k = [], 0
    for s in sk:
        if s.startswith("<"):
            out += exprs[k]; k += 1
        else:
            out.append(s)
    return out


def _subexprs(e):
    out = [e]
    if not isinstance(e, str):
        for x in e[1:]:
            out += _subexprs(x)
    return out


def _vizinhos(e, consts, vars_):
    """vizinhos de uma edição (expressões completas)"""
    out = []
    for cam, x in Rk._subexprs(e):
        if isinstance(x, str):
            if x[0] == "C" and x[1:].isdigit():
                v = int(x[1:])
                for w in sorted({v - 1, v + 1} | {int(c[1:]) for c in consts}):
                    if 0 <= w <= 10 and w != v:
                        out.append(Rk._set(e, cam, "C%d" % w))
            elif x in D.VARS:
                for y in vars_:
                    if y != x:
                        out.append(Rk._set(e, cam, y))
            continue
        g = next((g for g in T._TROCAS if x[0] in g), None)
        if g:
            out += [Rk._set(e, cam, [o] + x[1:]) for o in g if o != x[0]]
        if x[0] in T._UNARIAS_MESMO_TIPO:
            out.append(Rk._set(e, cam, x[1]))
    out += Rk._rot_expr(e)
    return out


def candidatos(t, sk, fills):
    """-> lista (por buraco) de candidatos [tokens]; fills: preenchimentos válidos do esboço (listas de tokens)"""
    if not fills:
        return None
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    c = K.contrato_de(t, "parser")
    consts = set(re.findall(r"\bC\d+\b", c["texto_ligado"])) | {"C0", "C1"}
    hs = [buracos(sk, f) for f in fills]
    nb = len(hs[0])
    vars_ = sorted({tok for h in hs for e in h for tok in e if tok in D.VARS} | {"P%d" % (i + 1) for i in range(len(sig[0]))}
                   | {tok for tok in sk if tok in D.VARS})
    folhas = vars_ + sorted(consts, key=lambda x: int(x[1:])) + ["EMPTYL", "EMPTYD", "TRUE", "FALSE"]
    todas_sub = []
    for h in hs:
        for e in h:
            for s in _subexprs(_arv(e)):
                todas_sub.append(_ser(s))
    base = hs[0]
    out = []
    for i in range(nb):
        vistos, lst = set(), []

        def add(x):
            k = tuple(x)
            if k in vistos or len(lst) >= MAX_CAND:
                return
            vistos.add(k)
            prog = montar(sk, base[:i] + [x] + base[i + 1:])
            if len(prog) <= D.LIM.max_tokens and D.valido(prog, *sig):
                lst.append(x)
        for h in hs:
            add(h[i])
        for s in todas_sub:
            add(s)
        for f in folhas:                                   # (d) folhas: locais do esboço, parâmetros, X1, constantes
            add([f])
        for h in hs:
            for v in _vizinhos(_arv(h[i]), consts, vars_):
                add(_ser(v))
        if EXTRA:
            pool = [_arv(x) for x in dict.fromkeys(tuple(s) for s in todas_sub + [[f] for f in folhas])]
            for h in hs:                                   # (e) troca de uma subárvore por um elemento do pool
                e = _arv(h[i])
                for cam, x in Rk._subexprs(e):
                    for y in pool:
                        if y != x:
                            add(_ser(Rk._set(e, cam, y) if cam else y))
            for h in hs:                                   # (f) envolver: op(e, folha) / op(folha, e)
                e = _arv(h[i])
                for op in ("ADD", "SUB", "MUL", "MOD", "FDIV", "MIN", "MAX"):
                    for y in folhas:
                        add(_ser([op, e, y])); add(_ser([op, y, e]))
        out.append(lst)
    return out

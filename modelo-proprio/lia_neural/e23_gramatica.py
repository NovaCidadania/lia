"""E23 (docs/avaliacao/E23.md §2): gramática tipada de expressões por buraco, sem ler a referência.

Para um buraco i de um esboço, com o contexto guloso `ctx` nos outros buracos (o mesmo do F2 do E22):
  * escopo e tipo vêm do autômato da DSL, consumindo o esboço até o buraco (variáveis definidas e visíveis ali, por tipo);
  * constantes Kc = as citadas no contrato (texto ligado do parser) ∪ {C0, C1}; KPOS = Kc ∩ C2..C9 (divisor de MOD/FDIV);
  * base B = F2[i] (feixe W64 do gerador E18 + F1 do E21, na ordem do E22).
Produções (genéricas: toda variável do escopo do tipo certo, nenhuma regra por família, papel ou tarefa):
  todos  P0       e[v := w]                              troca de UMA ocorrência de variável por outra visível do mesmo tipo
                                                         (e ∈ topo-M de B)
  int   folhas   v | k                                   v ∈ V_int, k ∈ Kc
        P1       ABS v | LEN l | SUM l | MAXL l | MINL l | DLEN d | DGET d a
        P2       BIN a b | MOD a q | FDIV a q            BIN ∈ {ADD, SUB, MUL, MIN, MAX}; a, b folhas (≥ 1 variável); q ∈ KPOS
        P3       BIN v e | BIN e v                       e ∈ topo-M de B ∪ topo-M das subexpressões inteiras de B
        P4       ABS e | BIN e k | BIN k e | MOD e q     e ∈ topo-M de B (envoltório da expressão da base)
  bool  P2       CMP a b | HAS d a | IN a l              CMP ∈ {LT, LE, GT, GE, EQ, NE}
        P3       CMP v e | CMP e v | CMP e k             e ∈ topo-M das subexpressões inteiras de B
        P4       AND c1 c2 | OR c1 c2 | NOT c            c ∈ topo-M de B (bool) ∪ topo de P2
  list  P1       SORTED l | REV l | RANGE a
Limites: profundidade ≤ prof_expr da DSL (4), tamanho ≤ MAXLEN_BURACO (13), sem formas degeneradas (D.degenerado), tipagem e
escopo conferidos pelo autômato no programa montado com o contexto.
Lista F3 por buraco: teto MAX_F3 = 1024 candidatos (o feixe continua W64; o teto é o orçamento de candidatos registrado no
E23.md §2, com a curva 256/512/1024/sem teto medida só em dados de projeto já consumidos). Ordem: os N_BASE primeiros de F2,
depois as produções novas em ordem de logprob do gerador E18 s1 no mesmo contexto (sem referência), depois o resto de F2.
"""
import re

from . import e17_dsl as D
from . import e18_contrato as K
from . import e21_buracos as H

VERSAO = "lia-e23-gramatica/1"
MAX_F3 = 1024
N_BASE = 128
M_TOPO = 24
MAXLEN = 13
BIN = ("ADD", "SUB", "MUL", "MIN", "MAX")
CMP = ("LT", "LE", "GT", "GE", "EQ", "NE")


def prof(e):
    return 0 if isinstance(e, str) else 1 + max(prof(x) for x in e[1:])


def escopo(sig, sk, ctx, i):
    """-> (tipo do buraco, {tipo: [variáveis visíveis]}) pelo autômato, consumindo o esboço com `ctx` até o buraco i"""
    a = D.Automato(*sig)
    k = 0
    for s in sk:
        if s.startswith("<"):
            if k == i:
                break
            for t in ctx[k]:
                a.consumir(t)
            k += 1
        else:
            a.consumir(s)
    f = a.pilha[-1]
    assert f["k"] == "expr", f
    return f["tipo"], {t: a._vars(t) for t in (D.T_INT, D.T_BOOL, D.T_LIST, D.T_DICT)}


def constantes(t):
    c = K.contrato_de(t, "parser")
    ks = set(re.findall(r"\bC\d+\b", c["texto_ligado"])) | {"C0", "C1"}
    ks = sorted((k for k in ks if k in D.CONSTS), key=lambda x: int(x[1:]))
    return ks, [k for k in ks if k in D.KPOS]


def _tipo(e, vt):
    """tipo de uma expressão (árvore) ou None"""
    if isinstance(e, str):
        if e in vt:
            return vt[e]
        if e in D.CONSTS:
            return D.T_INT
        return {"TRUE": D.T_BOOL, "FALSE": D.T_BOOL, "EMPTYL": D.T_LIST, "EMPTYD": D.T_DICT}.get(e)
    return D.OPS[e[0]][0]


def _trocas(e, vt):
    """todas as árvores obtidas trocando UMA ocorrência de variável por outra visível do mesmo tipo"""
    out = []
    for cam, x in _subs_cam(e):
        if isinstance(x, str) and x in vt:
            for y in sorted(vt):
                if y != x and vt[y] == vt[x]:
                    out.append(_set(e, cam, y))
    return out


def _subs_cam(e, cam=()):
    out = [(cam, e)]
    if not isinstance(e, str):
        for j, x in enumerate(e[1:]):
            out += _subs_cam(x, cam + (j + 1,))
    return out


def _set(e, cam, y):
    if not cam:
        return y
    e = list(e)
    e[cam[0]] = _set(e[cam[0]], cam[1:], y)
    return e


def producoes(tipo, vs, ks, kpos, base, M=M_TOPO):
    """-> [(classe, árvore)] gerados pela gramática a partir do escopo e da base (ordem determinística, sem duplicatas)"""
    vi, vl, vd = vs[D.T_INT], vs[D.T_LIST], vs[D.T_DICT]
    folhas = vi + ks
    vt = {v: t for t, xs in vs.items() for v in xs}
    arv = [H._arv(b) for b in base]
    topo = arv[:M]
    subs_int = []
    for b in topo:
        for s in H._subexprs(b):
            if _tipo(s, vt) == D.T_INT and not isinstance(s, str) and s not in subs_int:
                subs_int.append(s)
    subs_int = subs_int[:M]
    out = []

    def add(c, xs):
        out.extend((c, x) for x in xs)
    add("renomear", [y for e in topo for y in _trocas(e, vt)])
    if tipo == D.T_INT:
        add("folha", folhas)
        add("chamada", [["ABS", v] for v in vi] + [[f, l] for l in vl for f in ("LEN", "SUM", "MAXL", "MINL")] + [["DLEN", d] for d in vd]
            + [["DGET", d, a] for d in vd for a in folhas])
        for op in BIN:
            add("binaria", [[op, a, b] for a in folhas for b in folhas if a != b and (a in vi or b in vi)])
        add("binaria", [[op, a, q] for op in ("MOD", "FDIV") for a in vi for q in kpos])
        for e in topo + subs_int:
            add("variavel", [[op, v, e] for op in BIN for v in vi] + [[op, e, v] for op in BIN for v in vi])
        for e in topo:
            add("envolver", [["ABS", e]] + [[op, e, k] for op in BIN for k in ks] + [[op, k, e] for op in BIN for k in ks]
                + [["MOD", e, q] for q in kpos])
    elif tipo == D.T_BOOL:
        for op in CMP:
            add("binaria", [[op, a, b] for a in folhas for b in folhas if a != b and (a in vi or b in vi)])
        add("chamada", [["HAS", d, a] for d in vd for a in folhas] + [["IN", a, l] for a in folhas for l in vl])
        for e in subs_int:
            add("variavel", [[op, v, e] for op in CMP for v in vi] + [[op, e, v] for op in CMP for v in vi]
                + [[op, e, k] for op in CMP for k in ks])
        cs = [b for b in topo if _tipo(b, vt) == D.T_BOOL][:M] + [[op, a, b] for op in CMP for a in vi[:2] for b in folhas if a != b][:M]
        for x in range(len(cs)):
            add("envolver", [["NOT", cs[x]]])
            for y in range(len(cs)):
                if x != y:
                    add("conectivo", [["AND", cs[x], cs[y]], ["OR", cs[x], cs[y]]])
    elif tipo == D.T_LIST:
        add("chamada", vl + [["SORTED", l] for l in vl] + [["REV", l] for l in vl] + [["RANGE", a] for a in folhas])
    vistos, res = set(), []
    for c, e in out:
        s = tuple(H._ser(e))
        if s in vistos or len(s) > MAXLEN or prof(e) > D.LIM.prof_expr or D.degenerado([["RET", e]]):
            continue
        vistos.add(s)
        res.append((c, list(s)))
    return res


def ordenar(novos, ordem, lp=None):
    """novos: [(classe, toks)]. ordem: 'gen' (logprob do gerador), 'tamanho' (menor primeiro, depois a ordem das produções),
    'rodizio' (uma de cada classe por vez, cada classe em ordem de logprob)"""
    idx = list(range(len(novos)))
    if ordem == "gen":
        idx.sort(key=lambda j: (-lp[j], j))
    elif ordem == "tamanho":
        idx.sort(key=lambda j: (len(novos[j][1]), j))
    elif ordem == "rodizio":
        por = {}
        for j in sorted(idx, key=lambda j: (-lp[j], j)):
            por.setdefault(novos[j][0], []).append(j)
        cls = sorted(por)
        idx, k = [], 0
        while any(por.values()):
            c = cls[k % len(cls)]; k += 1
            if por[c]:
                idx.append(por[c].pop(0))
    else:
        raise ValueError(ordem)
    return [novos[j][1] for j in idx]


def f3(t, sig, sk, ctx, i, f2, logp=None, ordem="gen", K=None, devolver_novos=False):
    """lista F3 do buraco i (teto K, padrão MAX_F3). `logp(cands)` -> logprob do gerador por candidato (sem referência)."""
    K = K or MAX_F3
    tipo, vs = escopo(sig, sk, ctx, i)
    ks, kpos = constantes(t)
    f2s = {tuple(e) for e in f2}
    novos = [(c, e) for c, e in producoes(tipo, vs, ks, kpos, f2) if tuple(e) not in f2s]
    lp = logp([e for _, e in novos]) if (logp is not None and novos and ordem != "tamanho") else None
    novos = ordenar(novos, ordem, lp) if novos else []
    out, vistos = [], set()

    def add(e):
        k = tuple(e)
        if k in vistos or len(out) >= K:
            return
        prog = H.montar(sk, ctx[:i] + [e] + ctx[i + 1:])
        if len(prog) <= D.LIM.max_tokens and D.valido(prog, *sig):
            vistos.add(k); out.append(e)
    for e in f2[:N_BASE]:
        add(e)
    for e in novos:
        if len(out) >= K:
            break
        add(e)
    for e in f2[N_BASE:]:
        add(e)
    if devolver_novos:
        return out, len(novos), novos
    return out, len(novos)

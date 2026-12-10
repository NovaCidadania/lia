"""E24 (docs/avaliacao/E24.md §2): gramática G24 = gramática do E23 + duas classes novas, sem ler a referência.

Linguagem L(G24) por tipo de buraco (escopo e tipo pelo autômato; folhas = variáveis visíveis do tipo ∪ Kc; Kc = constantes
citadas no contrato ∪ {C0, C1}; KPOS = Kc ∩ C2..C9):
  átomo   a ::= v | k | LEN l | SUM l | MAXL l | MINL l | DLEN d
  espinha E_n ::= a | BIN a E_{n-1} | BIN E_{n-1} a | MOD E_{n-1} q | FDIV E_{n-1} q | ABS E_{n-1} | DGET d E_{n-1}
                  (cada nó tem no máximo um filho que não é átomo)                 BIN ∈ {ADD, SUB, MUL, MIN, MAX}, q ∈ KPOS
  int     E_4
  bool    CMP E_2 E_2 | CONN (CMP E_1 E_1) (CMP E_1 E_1) | NOT (CMP E_2 E_2) | HAS d E_1 | NOT (HAS d E_1) | IN E_1 l
                  CMP ∈ {LT, LE, GT, GE, EQ, NE}, CONN ∈ {AND, OR}
  list    l | SORTED L | REV L | RANGE E_1
  dict    d
Limites: profundidade ≤ 4 (DSL), tamanho ≤ MAXLEN = 15 tokens, sem formas degeneradas.
Classe nova 1 (conjunção): CONN de duas comparações de espinhas de profundidade ≤ 1 (comparações compostas dos dois lados).
Classe nova 2 (espinha profunda): espinhas de profundidade 3–4, que misturam variáveis de escopos diferentes (pré-laço, laço,
acumulador) porque toda variável visível do tipo é folha.

L(G24) é grande demais para listar (≈10^12 conjunções por buraco). A lista OPERACIONAL F4 de cada buraco (teto 1024) é:
  F2[:128] do gerador em uso, depois a união (sem duplicatas) de
    * as produções do E23 (e23_gramatica.producoes sobre F2) e
    * as composições novas, construídas a partir das produções do E23 ordenadas pelo gerador:
        conjunção: CONN c1 c2 com c1 ≠ c2 entre as MC primeiras comparações (produções do E23 e F2 com CMP no topo);
        espinha: BIN v e | BIN e v | MOD e q | ABS e, com v ∈ V_int e e entre as M2 primeiras produções inteiras de
                 profundidade ≥ 2,
  em ordem de logprob do gerador em uso no contexto guloso; depois o resto de F2.
Nenhuma regra recebe família, papel, tarefa ou referência (assinaturas testadas no teste_e24).
`pertence` (pertinência em L(G24)) lê a referência: é diagnóstico (teto teórico), nunca usado por sistema.
"""
from . import e17_dsl as D
from . import e21_buracos as H
from . import e23_gramatica as G

VERSAO = "lia-e24-gramatica/1"
MAXLEN = 15
MAX_F4 = 1024
N_BASE = 128
M2, MC = 16, 16
BIN, CMP = G.BIN, G.CMP
prof, escopo, constantes = G.prof, G.escopo, G.constantes


def linguagem(vs, ks, kpos):
    """-> {tipo: predicado(árvore)} de L(G24) para o escopo dado"""
    vi, vl, vd = set(vs[D.T_INT]), set(vs[D.T_LIST]), set(vs[D.T_DICT])
    fol = vi | set(ks)

    def atomo(e):
        if isinstance(e, str):
            return e in fol
        if e[0] in ("LEN", "SUM", "MAXL", "MINL"):
            return e[1] in vl
        return e[0] == "DLEN" and e[1] in vd

    def esp(e, n):
        if atomo(e):
            return True
        if isinstance(e, str) or n == 0:
            return False
        o = e[0]
        if o in BIN:
            return (atomo(e[1]) and esp(e[2], n - 1)) or (atomo(e[2]) and esp(e[1], n - 1))
        if o in ("MOD", "FDIV"):
            return e[2] in kpos and esp(e[1], n - 1)
        if o == "ABS":
            return esp(e[1], n - 1)
        if o == "DGET":
            return e[1] in vd and esp(e[2], n - 1)
        return False

    def cmp_(e, n):
        return not isinstance(e, str) and e[0] in CMP and esp(e[1], n) and esp(e[2], n)

    def has(e):
        return not isinstance(e, str) and e[0] == "HAS" and e[1] in vd and esp(e[2], 1)

    def bol(e):
        if isinstance(e, str):
            return False
        if e[0] in CMP:
            return cmp_(e, 2)
        if e[0] in ("AND", "OR"):
            return cmp_(e[1], 1) and cmp_(e[2], 1)
        if e[0] == "NOT":
            return cmp_(e[1], 2) or has(e[1])
        if e[0] == "HAS":
            return has(e)
        if e[0] == "IN":
            return esp(e[1], 1) and e[2] in vl
        return False

    def lst(e):
        if isinstance(e, str):
            return e in vl
        if e[0] in ("SORTED", "REV"):
            return lst(e[1])
        return e[0] == "RANGE" and esp(e[1], 1)
    return {D.T_INT: lambda e: esp(e, 4), D.T_BOOL: bol, D.T_LIST: lst, D.T_DICT: lambda e: isinstance(e, str) and e in vd}


def pertence(t, sig, sk, ctx, i, toks):
    """DIAGNÓSTICO: a expressão `toks` do buraco i (escopo com o contexto `ctx`) está em L(G24)?"""
    if len(toks) > MAXLEN:
        return False
    tipo, vs = escopo(sig, sk, ctx, i)
    ks, kpos = constantes(t)
    e = H._arv(toks)
    return prof(e) <= D.LIM.prof_expr and linguagem(vs, ks, kpos)[tipo](e)


def composicoes(tipo, vs, ks, kpos, prod_ord, f2, m2=M2, mc=MC):
    """classes novas a partir das produções do E23 já ordenadas pelo gerador (`prod_ord`, árvores) e da base F2 (tokens)"""
    vi = vs[D.T_INT]
    out = []
    if tipo == D.T_INT:
        es = [e for e in prod_ord if not isinstance(e, str) and prof(e) >= 2][:m2]
        for e in es:
            out += [[op, v, e] for op in BIN for v in vi] + [[op, e, v] for op in BIN for v in vi] + [["MOD", e, q] for q in kpos] + [["ABS", e]]
    elif tipo == D.T_BOOL:
        cs = []
        for c in [c for c in prod_ord if not isinstance(c, str) and c[0] in CMP] + [c for c in (H._arv(b) for b in f2) if not isinstance(c, str) and c[0] in CMP]:
            if c not in cs:
                cs.append(c)
        cs = cs[:mc]
        for x in range(len(cs)):
            for y in range(len(cs)):
                if x != y:
                    out += [["AND", cs[x], cs[y]], ["OR", cs[x], cs[y]]]
    res, vis = [], set()
    for e in out:
        s = tuple(H._ser(e))
        if s in vis or len(s) > MAXLEN or prof(e) > D.LIM.prof_expr or D.degenerado([["RET", e]]):
            continue
        vis.add(s)
        res.append(list(s))
    return res


def f4(t, sig, sk, ctx, i, f2, logp, K=None):
    """lista F4 do buraco i. `logp(cands)` -> logprob do gerador em uso (sem referência). -> (lista, n_e23, n_novas, tudo)"""
    K = K or MAX_F4
    tipo, vs = escopo(sig, sk, ctx, i)
    ks, kpos = constantes(t)
    f2s = {tuple(e) for e in f2}
    p23 = [e for _, e in G.producoes(tipo, vs, ks, kpos, f2) if tuple(e) not in f2s]
    l23 = logp(p23) if p23 else []
    ord23 = [p23[j] for j in sorted(range(len(p23)), key=lambda j: (-l23[j], j))]
    vistos = f2s | {tuple(e) for e in p23}
    nov = [e for e in composicoes(tipo, vs, ks, kpos, [H._arv(e) for e in ord23], f2) if tuple(e) not in vistos]
    lnov = logp(nov) if nov else []
    todos = [(l23[j], 0, j, p23[j]) for j in range(len(p23))] + [(lnov[j], 1, j, nov[j]) for j in range(len(nov))]
    todos.sort(key=lambda x: (-x[0], x[1], x[2]))
    out, vis = [], set()

    def add(e):
        k = tuple(e)
        if k in vis or len(out) >= K:
            return
        prog = H.montar(sk, ctx[:i] + [e] + ctx[i + 1:])
        if len(prog) <= D.LIM.max_tokens and D.valido(prog, *sig):
            vis.add(k); out.append(e)
    for e in f2[:N_BASE]:
        add(e)
    for x in todos:
        if len(out) >= K:
            break
        add(x[3])
    for e in f2[N_BASE:]:
        add(e)
    tudo = f2 + [x[3] for x in todos]
    return out, len(p23), len(nov), tudo

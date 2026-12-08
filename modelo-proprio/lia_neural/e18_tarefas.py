"""E18 trilha A: gerador v2 de tarefas da DSL (reaproveita a DSL e os níveis N1–N6 do E17).

Mudanças em relação ao E17:
  * REGRA DE DISCRIMINÂNCIA: cada tarefa é descartada se algum mutante estrutural relevante (remover o `if` ficando com o
    ramo então ou com o senão = trocar a condição por TRUE/FALSE; remover o laço; remover uma chamada unária) NÃO for
    reprovado pela suíte oculta. Os exemplos visíveis e ocultos são escolhidos de 40 entradas candidatas para matar
    mutantes (gulosamente) e a força da suíte (mutantes de troca de operador/constante mortos) é medida e registrada.
  * N7 em GRADE COMPOSICIONAL: corpo de laço {acum, mapa, conta} × modificador {guarda, pos_if, pre_var, pos_call}.
    Células inteiras são reservadas: 3 para o dev OOD e 3 para o teste final (gerado só depois do congelamento).
  * Identificadores entre crases no pedido (`nome`) — convenção da interface do contrato (E18.md §3).
  * Variáveis locais canonizadas pela ordem da primeira ocorrência (I1 é o primeiro int local declarado etc.).
  * Lacunas: cópias de tarefas em que UM operador binário ou UMA constante do pedido vira `?op`/`?k`; os exemplos visíveis
    são escolhidos para que SÓ a referência passe entre todas as alternativas: os exemplos passam a ser necessários.
"""
import hashlib, json, random, re
from collections import Counter

from . import e17_dsl as D
from . import e17_tarefas as T17

VERSAO = "lia-e18-tarefas/1"

# ------------------------------------------------------------------ grade composicional (N7)
CORPOS = ("acum", "mapa", "conta")
MODS = ("guarda", "pos_if", "pre_var", "pos_call")
CELULAS = {
    ("acum", "guarda"): "treino", ("acum", "pos_if"): "treino", ("acum", "pre_var"): "dev", ("acum", "pos_call"): "teste",
    ("mapa", "guarda"): "dev", ("mapa", "pos_if"): "treino", ("mapa", "pre_var"): "teste", ("mapa", "pos_call"): "treino",
    ("conta", "guarda"): "teste", ("conta", "pos_if"): "dev", ("conta", "pre_var"): "treino", ("conta", "pos_call"): "treino",
}
CELULAS_TREINO = [c for c, p in CELULAS.items() if p == "treino"]
CELULAS_DEV = [c for c, p in CELULAS.items() if p == "dev"]
CELULAS_TESTE = [c for c, p in CELULAS.items() if p == "teste"]
_CALLS_POS = {"acum": {"ABS", "MIN", "MAX"}, "mapa": {"SORTED", "REV", "LEN", "SUM", "MAXL", "MINL"}, "conta": {"DLEN"}}
_ARIT3 = ["ADD", "SUB", "MUL"]
_CMP = T17._CMP


def _vars_lidas(e):
    if isinstance(e, str):
        return {e} if e in D.VARS else set()
    out = set()
    for x in e[1:]:
        out |= _vars_lidas(x)
    return out


def _stmts_rec(ss):
    for s in ss:
        yield s
        if s[0] == "IF":
            yield from _stmts_rec(s[2]); yield from _stmts_rec(s[3])
        elif s[0] == "FOR":
            yield from _stmts_rec(s[3])


def _exprs_de(s):
    k = s[0]
    if k == "RET":
        return [s[1]]
    if k in D.SET_DE or k == "APPEND":
        return [s[2]]
    if k == "IF":
        return [s[1]]
    if k == "FOR":
        return [s[2]]
    if k == "DSET":
        return [s[2], s[3]]
    return []


def _tem_call_sobre(e, calls, var):
    if isinstance(e, str):
        return False
    if e[0] in calls and var in json.dumps(e):
        return True
    return any(_tem_call_sobre(x, calls, var) for x in e[1:])


def pares(ast):
    """conjunto de pares (corpo, modificador) presentes no programa — usado para particionar e para AUDITAR vazamento.
    'simples' = laço sem modificador. Programas sem laço -> conjunto vazio."""
    out = set()
    for i, s in enumerate(ast):
        if s[0] != "FOR":
            continue
        corpo_st = list(_stmts_rec(s[3]))
        atrib = {x[1] for x in corpo_st if x[0] == "SET_I"}
        if any(x[0] == "APPEND" for x in corpo_st):
            corpo, acc = "mapa", next(x[1] for x in corpo_st if x[0] == "APPEND")
        elif any(x[0] == "DSET" for x in corpo_st):
            corpo, acc = "conta", next(x[1] for x in corpo_st if x[0] == "DSET")
        elif atrib:
            corpo, acc = "acum", sorted(atrib)[0]
        else:
            continue
        mods = set()
        if any(x[0] == "IF" for x in corpo_st):
            mods.add("guarda")
        depois = ast[i + 1:]
        if any(x[0] == "IF" for x in depois):
            mods.add("pos_if")
        lidas_corpo = set()
        for x in corpo_st:
            for e in _exprs_de(x):
                lidas_corpo |= _vars_lidas(e)
        for x in ast[:i]:
            if x[0] == "SET_I" and x[1] != acc and x[1] not in atrib and x[1] in lidas_corpo:
                mods.add("pre_var")
        for x in _stmts_rec(depois):
            if any(_tem_call_sobre(e, _CALLS_POS[corpo], acc) for e in _exprs_de(x)):
                mods.add("pos_call")
        if not mods:
            out.add((corpo, "simples"))
        for m in mods:
            out.add((corpo, m))
    return out


def particao_de_pares(ps):
    """'teste' se tem algum par reservado ao teste; senão 'dev' se tem par do dev; senão 'treino'"""
    ps = {p for p in ps if p[1] != "simples"}
    if any(CELULAS.get(p) == "teste" for p in ps):
        return "teste"
    if any(CELULAS.get(p) == "dev" for p in ps):
        return "dev"
    return "treino"


def _fonte(r, env):
    return T17._lista_iter(r, env, [])


def _sig_celula(r, corpo, mod):
    """assinatura compatível com a célula"""
    if mod == "pre_var":
        return ((D.T_LIST, D.T_INT), {"acum": D.T_INT, "mapa": D.T_LIST, "conta": r.choice([D.T_DICT, D.T_INT])}[corpo])
    if corpo == "acum":
        return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_INT,), D.T_INT)])
    if corpo == "mapa":
        if mod in ("pos_call", "pos_if"):
            return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_LIST), ((D.T_LIST,), D.T_LIST)])
        return r.choice([((D.T_LIST,), D.T_LIST), ((D.T_LIST, D.T_INT), D.T_LIST)])
    if mod in ("pos_if", "pos_call"):
        return r.choice([((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT)])
    return r.choice([((D.T_LIST,), D.T_DICT), ((D.T_LIST,), D.T_INT), ((D.T_LIST, D.T_INT), D.T_INT), ((D.T_LIST, D.T_INT), D.T_DICT)])


def gerar_celula(r, corpo, mod):
    """-> (ast, sig) de um programa da célula (corpo, mod). Variáveis provisórias; canon() renumera depois."""
    sig = _sig_celula(r, corpo, mod)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    pre = []
    if mod == "pre_var":
        e = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB", "MUL", "MOD"], 1)
        pre = [["SET_I", "I3", e]]
    lst = _fonte(r, env)
    cenv = {**env, "X1": D.T_INT}
    if mod == "pre_var":
        cenv["I3"] = D.T_INT
    # corpo do laço
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        cenv[acc] = D.T_INT
        g = T17.rexpr(r, D.T_INT, {k: t for k, t in cenv.items() if k != acc}, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1")
        if mod == "pre_var":
            g = [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        st = ["SET_I", acc, [r.choice(["ADD", "SUB", "MUL", "MAX", "MIN"] if mod != "pos_call" else ["ADD", "SUB", "MUL"]), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        g = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1") if r.random() < 0.8 else "X1"
        if mod == "pre_var":
            g = [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        k = T17.rexpr(r, D.T_INT, cenv, ["ADD", "SUB", "MOD", "MUL"], 1, precisa="X1") if r.random() < 0.75 else "X1"
        inc = "C1"
        if mod == "pre_var":
            if r.random() < 0.5:
                inc = "I3"
            else:
                k = [r.choice(["ADD", "SUB"]), k, "I3"]
        st = ["DSET", acc, k, ["ADD", ["DGET", acc, k], inc]]
        tipo_acc = D.T_DICT
    corpo_bl = [st]
    if mod == "guarda":
        c = T17.rexpr(r, D.T_BOOL, {kk: t for kk, t in cenv.items() if kk != acc}, _CMP + ["MOD", "ADD", "SUB"], 2, precisa="X1")
        corpo_bl = [["IF", c, [st], []]]
    s = pre + ini + [["FOR", "X1", lst, corpo_bl]]
    env2 = {**env, acc: tipo_acc}
    if mod == "pre_var":
        env2["I3"] = D.T_INT
    ret_t = sig[1]

    def ret_simples():
        """retorno sem chamada pós-laço sobre o acumulador"""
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

    if mod == "pos_call":
        return s + [["RET", ret_call()]], sig
    if mod == "pos_if":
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
                a, b = acc, acc
                raise T17._Falha("conta pos_if precisa retornar int")
            a = ["DGET", acc, "C%d" % r.randint(0, 6)]
            b = r.choice([["DLEN", acc], ["DGET", acc, "C%d" % r.randint(0, 6)]])
        return s + [["IF", c, [["RET", a]], []], ["RET", b]], sig
    return s + [["RET", ret_simples()]], sig


# ------------------------------------------------------------------ canonização e mutantes
def canon(toks):
    """renumera locais/variáveis de laço por tipo na ordem da primeira ocorrência (I1 = primeiro int local etc.)"""
    mp, cnt, out = {}, Counter(), []
    for t in toks:
        if t in D.VARS and t[0] != "P":
            if t not in mp:
                cnt[t[0]] += 1; mp[t] = "%s%d" % (t[0], cnt[t[0]])
            out.append(mp[t])
        else:
            out.append(t)
    return out


RELEVANTES = ("if_entao", "if_senao", "sem_laco", "sem_chamada")
_TROCAS = [["ADD", "SUB", "MUL"], ["FDIV", "MOD"], ["MIN", "MAX"], ["LT", "LE", "GT", "GE", "EQ", "NE"], ["AND", "OR"],
           ["LEN", "SUM", "MAXL", "MINL"], ["SORTED", "REV"]]
_UNARIAS_MESMO_TIPO = {"ABS", "SORTED", "REV", "NOT"}


def _mut_expr(e):
    """-> [(tipo, e')] mutações de UM ponto na expressão"""
    out = []
    if isinstance(e, str):
        if e[0] == "C" and e[1:].isdigit():
            v = int(e[1:])
            for d in (-1, 1):
                w = v + d
                if (2 <= v <= 9 and 2 <= w <= 9) or (not 2 <= v <= 9 and 0 <= w <= 10):
                    out.append(("troca_const", "C%d" % w))
        return out
    op = e[0]
    g = next((g for g in _TROCAS if op in g), None)
    if g:
        out += [("troca_op", [o] + e[1:]) for o in g if o != op]
    if op in _UNARIAS_MESMO_TIPO:
        out.append(("sem_chamada", e[1]))
    if op in ("MIN", "MAX"):
        out += [("sem_chamada", e[1]), ("sem_chamada", e[2])]
    for i in range(1, len(e)):
        for tipo, x in _mut_expr(e[i]):
            out.append((tipo, e[:i] + [x] + e[i + 1:]))
    return out


def _mut_stmt_exprs(s):
    k = s[0]
    out = []
    pos = {"RET": [1], "SET_I": [2], "SET_L": [2], "SET_D": [2], "APPEND": [2], "IF": [1], "FOR": [2], "DSET": [2, 3]}[k]
    for i in pos:
        for tipo, x in _mut_expr(s[i]):
            out.append((tipo, s[:i] + [x] + s[i + 1:]))
    return out


def _mut_bloco(ss):
    for i, s in enumerate(ss):
        k = s[0]
        for tipo, s2 in _mut_stmt_exprs(s):
            yield tipo, ss[:i] + [s2] + ss[i + 1:]
        if k == "IF":
            yield "if_entao", ss[:i] + s[2] + ss[i + 1:]
            yield "if_senao", ss[:i] + s[3] + ss[i + 1:]
            for tipo, b in _mut_bloco(s[2]):
                yield tipo, ss[:i] + [["IF", s[1], b, s[3]]] + ss[i + 1:]
            for tipo, b in _mut_bloco(s[3]):
                yield tipo, ss[:i] + [["IF", s[1], s[2], b]] + ss[i + 1:]
        elif k == "FOR":
            yield "sem_laco", ss[:i] + ss[i + 1:]
            for tipo, b in _mut_bloco(s[3]):
                yield tipo, ss[:i] + [["FOR", s[1], s[2], b]] + ss[i + 1:]


def mutantes(ast):
    """todos os mutantes de um ponto: [(tipo, ast_mutante)]; tipos em RELEVANTES devem ser reprovados pela suíte oculta"""
    return list(_mut_bloco(ast))


def saida(ast, args):
    try:
        v = D.executar(ast, args)
    except D.ErroExec:
        return "ERRO"
    return json.dumps(v, sort_keys=True) + "|" + type(v).__name__


# ------------------------------------------------------------------ lacunas (exemplos necessários)
_GRUPOS_LACUNA = [["ADD", "SUB", "MUL", "MIN", "MAX"], ["FDIV", "MOD"], ["LT", "LE", "GT", "GE", "EQ", "NE"], ["AND", "OR"]]


def _caminhos(ast):
    """caminhos (listas de índices) para nós de expressão; cada item (caminho, nó)"""
    out = []

    def ex(e, cam):
        out.append((cam, e))
        if not isinstance(e, str):
            for i in range(1, len(e)):
                ex(e[i], cam + [i])

    def bl(ss, cam):
        for i, s in enumerate(ss):
            k = s[0]
            pos = {"RET": [1], "SET_I": [2], "SET_L": [2], "SET_D": [2], "APPEND": [2], "IF": [1], "FOR": [2], "DSET": [2, 3]}[k]
            for j in pos:
                ex(s[j], cam + [i, j])
            if k == "IF":
                bl(s[2], cam + [i, 2]); bl(s[3], cam + [i, 3])
            elif k == "FOR":
                bl(s[3], cam + [i, 3])
    bl(ast, [])
    return out


def _subst(ast, cam, novo):
    a = json.loads(json.dumps(ast))
    x = a
    for i in cam[:-1]:
        x = x[i]
    x[cam[-1]] = novo
    return a


def escolher_lacuna(r, ast, nivel):
    """-> (caminho, alternativas[ast]) ou None. Lacuna num operador binário (grupo) ou numa constante do pedido."""
    cands = []
    for cam, e in _caminhos(ast):
        if isinstance(e, str):
            if e[0] == "C" and e[1:].isdigit():
                v = int(e[1:])
                alts = ["C%d" % w for w in (range(2, 10) if 2 <= v <= 9 else range(0, 11)) if w != v]
                cands.append((cam, e, "k", alts))
        elif nivel >= 1:
            g = next((g for g in _GRUPOS_LACUNA if e[0] in g), None)
            if g and nivel != 1:
                cands.append((cam, e, "op", [[o] + e[1:] for o in g if o != e[0]]))
    if not cands:
        return None
    cam, e, tipo, alts = r.choice(cands)
    return {"caminho": cam, "tipo": tipo, "alternativas": [_subst(ast, cam, a) for a in alts]}


# ------------------------------------------------------------------ seleção de exemplos (visíveis e ocultos)
def escolher_exemplos(r, ast, sig, lacuna=None, n_cand=40, n_vis=4, n_ocu=12):
    """-> (vis, ocu, info) ou (None, None, motivo). Visíveis: gulosos para matar alternativas da lacuna (peso 10),
    mutantes relevantes (3) e os demais (1). Ocultos: gulosos sobre os mutantes ainda vivos + aleatórios."""
    cands = T17.entradas(r, sig[0], n_cand)
    ref = [saida(ast, a) for a in cands]
    ok = [i for i, s in enumerate(ref) if s != "ERRO"]
    if len(ok) < n_vis + n_ocu:
        return None, None, "entradas"
    muts = mutantes(ast)
    alvos = [(3 if t in RELEVANTES else 1, t, m) for t, m in muts]
    if lacuna:
        alvos += [(10, "lacuna", m) for m in lacuna["alternativas"]]
    mata = []
    for peso, tipo, m in alvos:
        so = [saida(m, cands[i]) for i in ok]
        mata.append({ok[j] for j, s in enumerate(so) if s != ref[ok[j]]})
    vivos = set(range(len(alvos)))
    escolhidos = []

    def guloso(n, pool, so_tipos=None):
        sel = []
        pool = list(pool)
        r.shuffle(pool)
        for _ in range(n):
            melhor, bm = None, -1
            for i in pool:
                if i in sel or i in escolhidos:
                    continue
                g = sum(alvos[k][0] for k in vivos if i in mata[k] and (so_tipos is None or alvos[k][1] in so_tipos))
                if g > bm:
                    melhor, bm = i, g
            if melhor is None:
                break
            sel.append(melhor)
            for k in list(vivos):
                if melhor in mata[k]:
                    vivos.discard(k)
        return sel
    vis = guloso(n_vis, ok)
    escolhidos += vis
    if lacuna and any(alvos[k][1] == "lacuna" for k in vivos):
        return None, None, "lacuna_ambigua"
    ocu = guloso(n_ocu, ok)
    escolhidos += ocu
    # mutantes relevantes que ninguém mata (nem nas 40) => tarefa não discriminante
    rel_vivos = [alvos[k][1] for k in vivos if alvos[k][1] in RELEVANTES]
    if rel_vivos:
        return None, None, "nao_discriminante"
    # força da suíte oculta: mutantes reprovados SÓ pelos ocultos
    so_ocu = set(ocu)
    rel = [k for k in range(len(alvos)) if alvos[k][1] in RELEVANTES]
    outros = [k for k in range(len(alvos)) if alvos[k][1] not in RELEVANTES and alvos[k][1] != "lacuna"]
    if any(not (mata[k] & so_ocu) for k in rel):
        return None, None, "nao_discriminante_ocultos"
    info = {"mutantes_relevantes": len(rel), "relevantes_mortos_ocultos": sum(bool(mata[k] & so_ocu) for k in rel),
            "relevantes_mortos_visiveis": sum(bool(mata[k] & set(vis)) for k in rel),
            "outros": len(outros), "outros_mortos_ocultos": sum(bool(mata[k] & so_ocu) for k in outros)}
    return [cands[i] for i in vis], [cands[i] for i in ocu], info


# ------------------------------------------------------------------ pedido em português (identificadores entre crases)
def renderizar(ast, nomes, variante, nivel, crase=True, lacuna_cam=None):
    """pedido a partir da AST. nomes: var canônica -> nome. lacuna_cam: caminho do nó oculto (vira ?op / ?k)."""
    alvo = list(lacuna_cam) if lacuna_cam is not None else None
    F = T17.FRASES

    def nm(t):
        if t[0] == "C" and t[1:].isdigit():
            return t[1:]
        if t in T17.FOLHAS_TXT:
            return T17.FOLHAS_TXT[t]
        n = nomes.get(t, t)
        return "`%s`" % n if crase else n

    def arg(x, cam):
        return ex(x, cam) if isinstance(x, str) or cam == alvo else "(" + ex(x, cam) + ")"

    def ex(e, cam):
        if cam == alvo:
            if isinstance(e, str):
                return "?k"
            a = [arg(x, cam + [i]) for i, x in enumerate(e[1:], 1)]
            return "(%s ?op %s)" % (a[0], a[1])
        if isinstance(e, str):
            return nm(e)
        return F[e[0]][variante].format(*[arg(x, cam + [i]) for i, x in enumerate(e[1:], 1)])

    def infixo(e, cam):
        if cam == alvo and isinstance(e, str):
            return "?k"
        if isinstance(e, str):
            return nm(e)
        s, p = T17.INFIX[e[0]]
        a, b = e[1], e[2]
        ta, tb = infixo(a, cam + [1]), infixo(b, cam + [2])
        if not isinstance(a, str) and T17.INFIX[a[0]][1] < p:
            ta = "(" + ta + ")"
        if not isinstance(b, str) and T17.INFIX[b[0]][1] <= p:
            tb = "(" + tb + ")"
        return "%s %s %s" % (ta, s, tb)

    def bl(ss, cam):
        return "; ".join(st(s, cam + [i]) for i, s in enumerate(ss)) if ss else "nada"

    def st(s, cam):
        k = s[0]
        if k == "RET":
            return F["RET"][variante].format(ex(s[1], cam + [1]))
        if k in ("SET_I", "SET_L", "SET_D"):
            if k != "SET_I" and isinstance(s[2], str) and s[2] in ("EMPTYL", "EMPTYD"):
                return ["seja {0} {1}", "faça {0} receber {1}", "{0} começa como {1}"][variante].format(nm(s[1]), nm(s[2]))
            return F[k][variante].format(nm(s[1]), ex(s[2], cam + [2]))
        if k == "IF":
            return F["IF"][variante].format(ex(s[1], cam + [1]), bl(s[2], cam + [2]), bl(s[3], cam + [3]))
        if k == "FOR":
            return F["FOR"][variante].format(nm(s[1]), ex(s[2], cam + [2]), bl(s[3], cam + [3]))
        if k == "APPEND":
            return F["APPEND"][variante].format(nm(s[1]), ex(s[2], cam + [2]))
        if k == "DSET":
            return F["DSET"][variante].format(nm(s[1]), ex(s[2], cam + [2]), ex(s[3], cam + [3]))
        raise ValueError(k)
    if nivel == 1:
        return "%s %s." % (T17.VERBO_L1[variante], infixo(ast[0][1], [0, 1]))
    return ". ".join(st(s, [i]) for i, s in enumerate(ast)) + "."


def nomear(r, toks, n_params, pool):
    usados = []
    for t in toks:
        if t in D.VARS and t[0] != "P" and t not in usados:
            usados.append(t)
    ns = r.sample(pool, n_params + len(usados))
    nomes = {"P%d" % (i + 1): ns[i] for i in range(n_params)}
    for v, n in zip(usados, ns[n_params:]):
        nomes[v] = n
    return nomes


# ------------------------------------------------------------------ montagem de tarefas
def _ast_de(toks, sig):
    return D.analisar(toks, *sig)


def amostrar(r, nivel, celula=None):
    """-> (toks, sig, celula) canonizado e válido, ou None"""
    try:
        if nivel == 7:
            ast, sig = gerar_celula(r, *celula)
        else:
            ast, sig = T17.gerar_programa(r, nivel)
    except T17._Falha:
        return None
    toks = canon(T17.serializar(ast))
    if not D.valido(toks, *sig):
        return None
    return toks, sig


def criar_tarefa(r, nivel, frase, pool, celula=None, lacuna=False, vistos=None, destino="treino"):
    """-> (tarefa, motivo). destino: partição de pares exigida ('treino', 'dev' ou 'teste')."""
    a = amostrar(r, nivel, celula)
    if a is None:
        return None, "amostra"
    toks, sig = a
    k = " ".join(toks)
    if vistos is not None and k in vistos:
        return None, "duplicado"
    if not T17.requisito(nivel, toks, D.conceitos(toks)) and nivel != 7:
        return None, "requisito"
    ast = _ast_de(toks, sig)
    ps = pares(ast)
    if particao_de_pares(ps) != destino:
        return None, "particao"
    if nivel == 7 and celula not in ps:
        return None, "celula"
    lac = escolher_lacuna(r, ast, nivel) if lacuna else None
    if lacuna and lac is None:
        return None, "sem_lacuna"
    vis, ocu, info = escolher_exemplos(r, ast, sig, lac)
    if vis is None:
        return None, info
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = montar(r, nivel, toks, sig, vis, outs[:4], ocu, pool, frase, lac)
    t["celula"] = "%s+%s" % celula if celula else None
    t["pares"] = sorted("%s+%s" % p for p in ps)
    t["particao_pares"] = destino
    t["mutacao"] = info
    return t, None


def montar(r, nivel, toks, sig, vis, outs_vis, ocu, pool, frase, lac=None, nomes=None):
    nomes = nomes or nomear(r, toks, len(sig[0]), pool)
    ast = _ast_de(toks, sig)
    pedido = renderizar(ast, nomes, frase, nivel, True, lac["caminho"] if lac else None)
    params = [nomes["P%d" % (i + 1)] for i in range(len(sig[0]))]
    locais = {k: v for k, v in nomes.items() if k[0] != "P"}
    tid = "N%d|%s%s" % (nivel, hashlib.sha256(" ".join(toks).encode()).hexdigest()[:12], "|lac" if lac else "")
    return {"id": tid, "nivel": nivel, "conceitos": sorted(D.conceitos(toks)), "estrutura": D.familia(toks),
            "familia": "N%d|%s" % (nivel, D.familia([x for x in toks if x in D.STMTS or x == "ELSE"])),
            "variante": "original", "frase": frase, "lacuna": (lac["tipo"] if lac else None),
            "lacuna_caminho": (lac["caminho"] if lac else None),
            "assinatura": {"params": params, "tipos": list(sig[0]), "ret": sig[1]}, "pedido": pedido,
            "exemplos": [[a, o if isinstance(o, str) else repr(o)] for a, o in zip(vis, outs_vis)],
            "ocultos": ocu, "tokens": toks, "nomes_locais": locais, "python_ref": D.para_python(ast, params, "f", locais)}


def variante(r, t, tipo, pool_b=None):
    """frase_nova (fraseado 2) ou ids_novos (nomes do conjunto B), mesma AST, mesmos exemplos"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    u = json.loads(json.dumps(t))
    ast = _ast_de(t["tokens"], sig)
    nomes = {**{"P%d" % (i + 1): n for i, n in enumerate(t["assinatura"]["params"])}, **t["nomes_locais"]}
    if tipo == "ids_novos":
        nomes = nomear(r, t["tokens"], len(sig[0]), pool_b or T17.NOMES_B)
        u["assinatura"]["params"] = [nomes["P%d" % (i + 1)] for i in range(len(sig[0]))]
        u["nomes_locais"] = {k: v for k, v in nomes.items() if k[0] != "P"}
        u["python_ref"] = D.para_python(ast, u["assinatura"]["params"], "f", u["nomes_locais"])
        fr = t["frase"]
    else:
        fr = 2
    u["frase"] = fr
    u["pedido"] = renderizar(ast, nomes, fr, t["nivel"], True, t.get("lacuna_caminho"))
    u["variante"] = tipo
    u["id"] = t["id"] + "|" + tipo
    return u


# ------------------------------------------------------------------ auditoria do E17 (diagnóstico)
def auditar_e17(t):
    """aplica a regra de discriminância às tarefas consumidas do E17 usando os ocultos já gravados -> dict"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    ocu = t["ocultos"]
    ref = [saida(ast, a) for a in ocu]
    res = Counter()
    for tipo, m in mutantes(ast):
        morto = any(saida(m, a) != s for a, s in zip(ocu, ref))
        res[(tipo, morto)] += 1
    rel_vivos = sum(v for (tp, morto), v in res.items() if tp in RELEVANTES and not morto)
    return {"relevantes": sum(v for (tp, _), v in res.items() if tp in RELEVANTES), "relevantes_vivos": rel_vivos,
            "outros": sum(v for (tp, _), v in res.items() if tp not in RELEVANTES),
            "outros_mortos": sum(v for (tp, morto), v in res.items() if tp not in RELEVANTES and morto),
            "discriminante": rel_vivos == 0}


def equivalente(toks_a, toks_b, sig, r, n=300):
    """equivalência empírica pelo interpretador em n entradas novas (não é prova)"""
    try:
        a = D.analisar(toks_a, *sig)
    except ValueError:
        return False
    b = D.analisar(toks_b, *sig)
    for x in T17.entradas(r, sig[0], n):
        if saida(a, x) != saida(b, x):
            return False
    return True

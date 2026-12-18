"""E30 fase 2 (docs/avaliacao/E30.md §4): células de "aridade 4" = célula do E26 (corpo, guarda, atualização, pre) × segundo laço.

Segundo laço (decisão do usuário, §4.0), sem mudar a DSL (prof_bloco = 2):
  * "seq":  o 1º laço é a célula do E26 (constrói I1/L1/D1); um 2º laço, EM SEQUÊNCIA, percorre uma lista e acumula num
            inteiro novo que lê o resultado do 1º (mapa: percorre a própria L1; acum: usa o I1; conta: lê DGET D1);
  * "anin": laço aninhado SEM guarda: FOR X1 IN a { FOR X2 IN b { corpo } }, com o corpo lendo X1 e X2.
Aninhado com guarda (FOR > FOR > IF) fica fora por limite da DSL (registrado).

Os esboços da busca ganham as formas de dois laços (`instalar_esbocos`); as chaves novas têm um modificador
"laco_seq" | "laco_anin" a mais, que `e20_tarefas.pecas_de` ignora (as cabeças antigas pontuam igual).
"""
import itertools

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e23_tarefas as F23
from . import e26_tarefas as C26

VERSAO = "lia-e30-tarefas/1"
LACOS = ("seq", "anin")
MOD_LACO = {"seq": "laco_seq", "anin": "laco_anin"}
_ARIT3, _COMB = E._ARIT3, ["ADD", "SUB", "MUL", "MAX", "MIN"]


# ------------------------------------------------------------------ células
def possivel(cel5):
    c, g, u, p, l = cel5
    if not C26.possivel((c, g, u, p)):
        return False
    if l == "anin" and g != "-":
        return False                                   # FOR > FOR > IF passa de prof_bloco = 2
    return True


def celulas():
    return [cel + (l,) for l in LACOS for cel in C26.celulas() if possivel(cel + (l,))]


def nome(cel5):
    return C26.nome(cel5[:4]) + "|l=" + cel5[4]


def de_nome(s):
    a, l = s.rsplit("|l=", 1)
    return C26.de_nome(a) + (l,)


def mods(cel5):
    return tuple(sorted(C26.mods(cel5[:4]) + (MOD_LACO[cel5[4]],)))


# ------------------------------------------------------------------ esboços de dois laços
def _ints_esboco(sk):
    return sorted({t for t in sk if t.startswith("I") and t[1:].isdigit()}, key=lambda x: int(x[1:]))


def esboco2(corpo, ms):
    """ms: modificadores do E20 (guarda, pre_var) + laco_seq|laco_anin; sem pos_if"""
    ms = set(ms)
    base = [m for m in ms if m in ("guarda", "pre_var")]
    if "laco_seq" in ms:
        sk = E.esboco(corpo, base)[:-2]                # sem "RET <ret>"
        acc2 = "I%d" % (len(_ints_esboco(sk)) + 1)
        return sk + ["SET_I", acc2, "<int>", "FOR", "X1", "IN_", "<list>", "{", "SET_I", acc2, "<int>", "}", "RET", "<ret>"]
    assert "laco_anin" in ms and "guarda" not in ms
    out = []
    pv = "I1" if "pre_var" in ms else None
    acc = {"acum": ("I2" if pv else "I1"), "mapa": "L1", "conta": "D1"}[corpo]
    if pv:
        out += ["SET_I", pv, "<int>"]
    out += {"acum": ["SET_I", acc, "<int>"], "mapa": ["SET_L", acc, "EMPTYL"], "conta": ["SET_D", acc, "EMPTYD"]}[corpo]
    st = {"acum": ["SET_I", acc, "<int>"], "mapa": ["APPEND", acc, "<int>"], "conta": ["DSET", acc, "<int>", "<int>"]}[corpo]
    out += ["FOR", "X1", "IN_", "<list>", "{", "FOR", "X2", "IN_", "<list>", "{"] + st + ["}", "}"]
    return out + ["RET", "<ret>"]


def chaves2():
    out = []
    for c in E.CORPOS:
        for n in range(3):
            for m in itertools.combinations(("guarda", "pre_var"), n):
                out.append((c, tuple(sorted(m + ("laco_seq",)))))
                if "guarda" not in m:
                    out.append((c, tuple(sorted(m + ("laco_anin",)))))
    return out


ESBOCOS2 = {k: esboco2(*k) for k in chaves2()}
ESBOCOS_ORIG = dict(E.ESBOCOS)


def instalar_esbocos():
    """acrescenta os esboços de dois laços ao dicionário global da busca (mesma busca para todos os sistemas)"""
    E.ESBOCOS.clear()
    E.ESBOCOS.update(ESBOCOS_ORIG)
    E.ESBOCOS.update(ESBOCOS2)


def laco_de_chave(ch):
    m = set(ch[1])
    return "seq" if "laco_seq" in m else "anin" if "laco_anin" in m else "-"


# ------------------------------------------------------------------ geração
def _gerar_anin(r, cel4):
    """cópia de e26_tarefas.gerar sem guarda, com o corpo dentro de FOR X2 (o corpo lê X1 e X2)"""
    corpo, gk, uk, p = cel4
    assert gk == "-"
    ms = set(C26.mods(cel4))
    sig = E._sig_combo(r, corpo, ms)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    pre = []
    if p:
        pre = [["SET_I", "I3", T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB", "MUL", "MOD"], 1)]]
    l1 = T._fonte(r, env)
    l2 = T._fonte(r, env)
    cenv = {**env, "X1": D.T_INT, "X2": D.T_INT}
    if p:
        cenv["I3"] = D.T_INT
    anin, cham = uk == "cc", uk in ("c", "cc")

    def com_pre(g):
        if p:
            return [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        return g

    def ex(env_):
        for _ in range(60):
            e = F23._expr(r, env_, anin, precisa="X2")
            if "X1" in F23._vars(e):
                return e
        raise T17._Falha("corpo sem X1")
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        g = com_pre(ex({k: t for k, t in cenv.items() if k != acc}))
        if cham:
            g = F23._chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k not in (acc, "X1", "X2")})
        st = ["SET_I", acc, [r.choice(_COMB), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        g = com_pre(ex(cenv))
        if cham:
            g = F23._chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k not in ("X1", "X2")})
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        k = ex(cenv)
        if cham:
            k = F23._chamada(r, k, {kk for kk, t in cenv.items() if t == D.T_INT and kk not in ("X1", "X2")})
        inc = "C1"
        if p:
            if r.random() < 0.5:
                inc = "I3"
            else:
                k = [r.choice(["ADD", "SUB"]), k, "I3"]
        st = ["DSET", acc, k, ["ADD", ["DGET", acc, k], inc]]
        tipo_acc = D.T_DICT
    s = pre + ini + [["FOR", "X1", l1, [["FOR", "X2", l2, [st]]]]]
    env2 = {**env, acc: tipo_acc}
    if p:
        env2["I3"] = D.T_INT
    ret_t = sig[1]
    ie = {kk: t for kk, t in env2.items() if t == D.T_INT}
    if corpo == "acum":
        rt = acc if r.random() < 0.4 else T17.rexpr(r, D.T_INT, ie, _ARIT3, 1, precisa=acc)
    elif corpo == "mapa":
        if ret_t != D.T_LIST:
            raise T17._Falha("mapa precisa retornar lista")
        rt = acc
    elif ret_t == D.T_DICT:
        rt = acc
    else:
        kk = T17.rexpr(r, D.T_INT, {k2: t for k2, t in env.items() if t == D.T_INT}, ["ADD", "SUB"], 1) if ints and r.random() < 0.5 else "C%d" % r.randint(0, 6)
        rt = ["DGET", acc, kk]
    return s + [["RET", rt]], sig


def _gerar_seq(r, cel4):
    """1º laço = e26_tarefas.gerar(cel4) sem o RET; 2º laço em sequência acumula num inteiro novo que lê o resultado do 1º"""
    corpo = cel4[0]
    ast, sig = C26.gerar(r, cel4)
    s = ast[:-1]
    env = T17._env(sig)
    p = cel4[3]
    acc1 = {"acum": "I1", "mapa": "L1", "conta": "D1"}[corpo]
    acc2 = "I2"
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    if p:
        ints["I3"] = D.T_INT
    if corpo == "acum":
        ints["I1"] = D.T_INT
    init2 = "C%d" % r.choice([0, 0, 1])
    env2 = dict(ints)
    env2["X1"] = D.T_INT
    if corpo == "mapa":
        lst = acc1 if r.random() < 0.7 else [r.choice(["SORTED", "REV"]), acc1]
        e2 = T17.rexpr(r, D.T_INT, {k: t for k, t in env2.items()}, ["ADD", "SUB", "MUL", "MOD"], 1, precisa="X1") if r.random() < 0.6 else "X1"
    else:
        lst = T._fonte(r, {k: t for k, t in env.items()})
        if corpo == "acum":
            e2 = [r.choice(_ARIT3), "X1", acc1] if r.random() < 0.5 else [r.choice(_ARIT3), acc1, "X1"]
        else:
            e2 = ["DGET", acc1, "X1"] if r.random() < 0.5 else [r.choice(["ADD", "SUB"]), ["DGET", acc1, "X1"], "X1"]
    st2 = ["SET_I", acc2, [r.choice(_COMB), acc2, e2]]
    s = s + [["SET_I", acc2, init2], ["FOR", "X1", lst, [st2]]]
    rt = acc2
    return s + [["RET", rt]], (sig[0], D.T_INT)


def gerar(r, cel5):
    return _gerar_seq(r, cel5[:4]) if cel5[4] == "seq" else _gerar_anin(r, cel5[:4])


# ------------------------------------------------------------------ classificação
def _fors(ast):
    return [i for i, s in enumerate(ast) if s[0] == "FOR"]


def _subst(e, a, b):
    if e == a:
        return b
    if not isinstance(e, list):
        return e
    return [_subst(x, a, b) for x in e]


def estrutura(toks, sig):
    """-> (laco, ast_1_laco) ou None. ast_1_laco = a parte de um laço (célula do E26) para classificar"""
    try:
        ast = D.analisar(toks, *sig)
    except Exception:
        return None
    fs = _fors(ast)
    if len(fs) == 2 and ast[-1][0] == "RET":
        i2 = fs[1]
        if i2 < 1 or ast[i2 - 1][0] != "SET_I":
            return None
        um = ast[:i2 - 1]
        loop = ast[fs[0]]
        corpo_bl = loop[3]
        st = corpo_bl[0][2][0] if corpo_bl and corpo_bl[0][0] == "IF" else corpo_bl[0] if corpo_bl else None
        if st is None:
            return None
        acc = st[1]
        return "seq", um + [["RET", acc]]
    if len(fs) == 1:
        loop = ast[fs[0]]
        bl = loop[3]
        if len(bl) == 1 and bl[0][0] == "FOR":
            inner = bl[0]
            if len(inner[3]) != 1 or inner[3][0][0] == "IF":
                return None
            st = _subst(inner[3][0], "X2", "X1")
            plano = [s if s is not loop else ["FOR", "X1", loop[2], [st]] for s in ast]
            return "anin", plano
        return "-", ast
    return None


def celula_de(toks, sig):
    e = estrutura(toks, sig)
    if e is None or e[0] == "-":
        return None
    laco, um = e
    c4 = C26.celula_de(T.canon(T17.serializar(um)))
    if c4 is None:
        return None
    return c4 + (laco,)


# ------------------------------------------------------------------ teste discriminante
def _mutantes(ast, cel5):
    """mutantes das peças não triviais: as do E26 (guarda, chamada) no 1º laço / corpo; e o segundo laço:
    seq -> sem o 2º laço (retorna o valor inicial); anin -> sem o laço interno (corpo com X2 -> X1)"""
    corpo, gk, uk, _p, laco = cel5
    out = []
    fs = _fors(ast)
    loop = ast[fs[0]]
    if laco == "seq":
        out += C26._mutantes_alvo(ast, cel5[:4])
        out.append(("laco", [s for i, s in enumerate(ast) if i != fs[1]]))
    else:
        inner = loop[3][0]
        st = inner[3][0]
        if uk != "u":
            if corpo == "acum":
                e = st[2]
                busca = [x for x in e[1:] if x not in ("I1", "I2")] if isinstance(e, list) else []
            else:
                busca = [st[2]]
            cm = next((c for c in (C26._chamada_mais_externa(x) for x in busca) if c is not None), None)
            if cm is not None:
                arg = max(cm[1:], key=F23.prof)
                out.append(("chamada", [_subst(s, cm, arg) if s is loop else s for s in ast]))
        plano = ["FOR", "X1", loop[2], [_subst(st, "X2", "X1")]]
        out.append(("laco", [plano if s is loop else s for s in ast]))
    return out


def discriminante(ast, sig, vis, cel5):
    for tipo, m in _mutantes(ast, cel5):
        if all(T.saida(m, a) == T.saida(ast, a) for a in vis):
            return False, "inocua_" + tipo
    return True, None


def criar(r, cel5, frase, vistos):
    """-> (tarefa, motivo); mesmo funil do e26_tarefas.criar, com os esboços de dois laços instalados"""
    try:
        ast, sig = gerar(r, cel5)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if len(toks) > D.LIM.max_tokens:
        return None, "tokens"
    if not D.valido(toks, *sig):
        return None, "invalido"
    if " ".join(toks) in vistos:
        return None, "duplicado"
    ast = D.analisar(toks, *sig)
    if E.esboco_de_tokens(toks) != (cel5[0], mods(cel5)):
        return None, "esboco"
    if celula_de(toks, sig) != cel5:
        return None, "celula"
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, None)
    if vis is None:
        return None, info
    ok, mot = discriminante(ast, sig, vis, cel5)
    if not ok:
        return None, mot
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = T.montar(r, 7, toks, sig, vis, outs[:4], ocu, T17.NOMES_A, frase, None)
    t["celula"] = E.nome_familia(cel5[0], mods(cel5))
    t["celula_e26"] = C26.nome(cel5[:4])
    t["celula_e30"] = nome(cel5)
    t["laco"] = cel5[4]
    t["ordem"] = C26.ordem(cel5[:4])
    t["mutacao"] = info
    return t, None


# ------------------------------------------------------------------ divisão por combinação (registrada no adendo §4)
# células sem rendimento no piloto (semente 30999, 200 tentativas, < 2 %): fora da matriz, registradas antes dos dados
SEM_RENDIMENTO = ("conta|g=g|u=c|p=1|l=seq", "conta|g=dget|u=c|p=1|l=seq", "conta|g=dget|u=c|p=0|l=seq")
SEM_DIVISAO = 30001


def celulas_validas():
    return [c for c in celulas() if nome(c) not in SEM_RENDIMENTO]


def divisao():
    """estratos (laço, corpo); em cada um, ordem por nome embaralhada com Random(SEM_DIVISAO + índice do estrato):
    a 1ª metade (arredondada para cima) vai ao treino; do resto, posições 0, 3, 6, … ao dev e as demais ao holdout"""
    out = {"treino": [], "dev": [], "teste": []}
    estratos = sorted({(c[4], c[0]) for c in celulas_validas()})
    for i, (l, corpo) in enumerate(estratos):
        cs = sorted((c for c in celulas_validas() if c[4] == l and c[0] == corpo), key=nome)
        __import__("random").Random(SEM_DIVISAO + i).shuffle(cs)
        k = (len(cs) + 1) // 2
        out["treino"] += cs[:k]
        for j, c in enumerate(cs[k:]):
            out["dev" if j % 3 == 0 else "teste"].append(c)
    return out

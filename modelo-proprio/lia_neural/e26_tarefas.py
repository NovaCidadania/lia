"""E26 (docs/avaliacao/E26.md §1): matriz de células por eixos e partições por ordem de composição.

Eixos (registrados antes da geração):
  * corpo:  acum | conta | mapa
  * guarda: "-" (sem guarda) | "g" (guarda normal, não lê o acumulador) | guarda que LÊ o acumulador:
            acum: "cmp" (comparação com o acumulador); conta: "has" ((não) chave em) | "dget" (contagem da chave comparada);
            mapa: "len" (tamanho da lista comparado) | "in" ((não) elemento da lista)
  * atualização (expressão do corpo): "u" (normal) | "c" (chamada ABS/MIN/MAX sobre a expressão normal)
            | "cc" (chamada sobre a expressão aninhada, um nível mais funda)
  * pre: 0 | 1 (variável calculada antes do laço e usada no corpo)
Níveis não triviais: guarda que lê o acumulador (G*), atualização com chamada (U* = c|cc) e pre = 1 (P).
Ordem da célula = quantos dos três são não triviais. Treino (currículo): ordem ≤ 1 (toda peça aparece SOZINHA);
dev: ordem 2 (pares de peças nunca combinadas no treino); holdout: ordem 3 (as três juntas).
A referência só é lida pela geração, pela verificação do RFT (só no currículo) e pelos diagnósticos marcados como tal.
"""
import itertools, re

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e21_tarefas as F21
from . import e23_tarefas as F23

VERSAO = "lia-e26-tarefas/1"
CORPOS = ("acum", "conta", "mapa")
GUARDAS = {"acum": ("-", "g", "cmp"), "conta": ("-", "g", "has", "dget"), "mapa": ("-", "g", "len", "in")}
UPDS = ("u", "c", "cc")
G_ACUM = {"cmp", "has", "dget", "len", "in"}
PM = {("acum", False): 1, ("acum", True): 2, ("conta", False): 1, ("conta", True): 2, ("mapa", False): 1, ("mapa", True): 2}
_ARIT3, _CMP = E._ARIT3, E._CMP
_CHAM = ("ABS", "MIN", "MAX")


def possivel(cel):
    """células impossíveis na DSL (registradas antes da geração): a expressão passa da profundidade máxima 4
    (e17_dsl.LIM.prof_expr) — acum com chamada sobre expressão aninhada E variável pré-laço (OP(acc, CALL(OP(OP(OP(..)))))),
    e conta com chamada sobre expressão aninhada (a chave aparece dentro de ADD(DGET(d, chave), inc));
    e (piloto registrado, semente 26999) conta com guarda "has" e chamada na chave: nenhuma de 300 tentativas passa o
    teste discriminante do E18 (o mutante sem_chamada sobrevive: a chave aparece três vezes)"""
    c, g, u, p = cel
    return not ((c == "acum" and u == "cc" and p == 1) or (c == "conta" and u == "cc") or (c == "conta" and g == "has" and u == "c"))


def celulas(todas=False):
    return [(c, g, u, p) for c in CORPOS for g in GUARDAS[c] for u in UPDS for p in (0, 1) if todas or possivel((c, g, u, p))]


def ordem(cel):
    _c, g, u, p = cel
    return int(g in G_ACUM) + int(u != "u") + int(p == 1)


def nome(cel):
    c, g, u, p = cel
    return "%s|g=%s|u=%s|p=%d" % (c, g, u, p)


def de_nome(s):
    c, g, u, p = s.split("|")
    return (c, g[2:], u[2:], int(p[2:]))


def mods(cel):
    c, g, u, p = cel
    return tuple(sorted((["guarda"] if g != "-" else []) + (["pre_var"] if p else [])))


CEL_TREINO = [x for x in celulas() if ordem(x) <= 1]
CEL_DEV = [x for x in celulas() if ordem(x) == 2]
CEL_TESTE = [x for x in celulas() if ordem(x) == 3]
FAM_RET = list(F21.FAM_VAL_IN)                     # retenção e teste_in: as 9 famílias in-dist (tarefas novas); D1: era [(f, ()) …], que aninhava a família


# ------------------------------------------------------------------ geração
def gerar(r, cel):
    """gerador do E23 (e23_tarefas.gerar) com os eixos explícitos; mesmo formato de AST, sem pos_if/pos_call"""
    corpo, gk, uk, p = cel
    ms = set(mods(cel))
    sig = E._sig_combo(r, corpo, ms)
    env = T17._env(sig)
    ints = {k: t for k, t in env.items() if t == D.T_INT}
    pre = []
    if p:
        pre = [["SET_I", "I3", T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB", "MUL", "MOD"], 1)]]
    lst = T._fonte(r, env)
    cenv = {**env, "X1": D.T_INT}
    if p:
        cenv["I3"] = D.T_INT
    anin, cham = uk == "cc", uk in ("c", "cc")

    def com_pre(g):
        if p:
            return [r.choice(_ARIT3), g, "I3"] if r.random() < 0.6 else [r.choice(_ARIT3), "I3", g]
        return g
    if corpo == "acum":
        acc = "I1"
        init = T17.rexpr(r, D.T_INT, ints, ["ADD", "SUB"], 1) if ints and r.random() < 0.35 else "C%d" % r.choice([0, 0, 1])
        ini = [["SET_I", acc, init]]
        cenv[acc] = D.T_INT
        g = com_pre(F23._expr(r, {k: t for k, t in cenv.items() if k != acc}, anin))
        if cham:
            g = F23._chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k not in (acc, "X1")})
        st = ["SET_I", acc, [r.choice(["ADD", "SUB", "MUL", "MAX", "MIN"]), acc, g]]
        tipo_acc = D.T_INT
    elif corpo == "mapa":
        acc = "L1"
        ini = [["SET_L", acc, "EMPTYL"]]
        g = com_pre(F23._expr(r, cenv, anin) if (anin or cham or r.random() < 0.8) else "X1")
        if cham:
            g = F23._chamada(r, g, {k for k, t in cenv.items() if t == D.T_INT and k != "X1"})
        st = ["APPEND", acc, g]
        tipo_acc = D.T_LIST
    else:
        acc = "D1"
        ini = [["SET_D", acc, "EMPTYD"]]
        k = F23._expr(r, cenv, anin) if (anin or cham or r.random() < 0.75) else "X1"
        if cham:
            k = F23._chamada(r, k, {kk for kk, t in cenv.items() if t == D.T_INT and kk != "X1"})
        inc = "C1"
        if p:
            if r.random() < 0.5:
                inc = "I3"
            else:
                k = [r.choice(["ADD", "SUB"]), k, "I3"]
        st = ["DSET", acc, k, ["ADD", ["DGET", acc, k], inc]]
        tipo_acc = D.T_DICT
    corpo_bl = [st]
    if gk != "-":
        genv = {kk: t for kk, t in cenv.items() if kk != acc}
        if gk == "g":
            c = T17.rexpr(r, D.T_BOOL, genv, _CMP + ["MOD", "ADD", "SUB"], 2, precisa="X1")
            if c[0] in ("AND", "OR"):
                raise T17._Falha("guarda composta")
        elif gk == "cmp":
            lado = T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1") if r.random() < 0.5 else "X1"
            c = [r.choice(_CMP), acc, lado] if r.random() < 0.5 else [r.choice(_CMP), lado, acc]
        elif gk == "has":
            c = ["NOT", ["HAS", acc, st[2]]]                     # positiva é degenerada (o dicionário começa vazio)
        elif gk == "dget":
            c = [r.choice(["LT", "LE"]), ["DGET", acc, st[2]], "C%d" % r.randint(1, 3)]
        elif gk == "len":
            c = [r.choice(_CMP), ["LEN", acc], T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1")]
        elif gk == "in":
            x = st[2] if r.random() < 0.5 else T17.rexpr(r, D.T_INT, genv, ["ADD", "SUB", "MOD"], 1, precisa="X1")
            c = ["NOT", ["IN", x, acc]]                          # positiva é degenerada (a lista começa vazia)
        else:
            raise ValueError(gk)
        corpo_bl = [["IF", c, [st], []]]
    s = pre + ini + [["FOR", "X1", lst, corpo_bl]]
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


# ------------------------------------------------------------------ classificação (a partir dos tokens; usada em tudo)
def _chamada_mais_externa(e):
    if not isinstance(e, list):
        return None
    if e and e[0] in _CHAM:
        return e
    for x in e[1:]:
        c = _chamada_mais_externa(x)
        if c is not None:
            return c
    return None


def celula_de(toks):
    """(corpo, guarda, upd, pre) da matriz, ou None se o programa estiver fora dela (pos_if, pos_call, guarda composta,
    corpo aninhado sem chamada, etc.)"""
    try:
        ch, bs = F23.papeis_ref(toks)
    except Exception:
        return None
    if ch is None:
        return None
    corpo, ms = ch
    if set(ms) - {"guarda", "pre_var"}:
        return None
    p = int("pre_var" in ms)
    acc = {"acum": ("I2" if p else "I1"), "mapa": "L1", "conta": "D1"}[corpo]
    g = bs.get("guarda.cond")
    if g is None:
        gk = "-"
    elif isinstance(g, list) and g[0] in ("AND", "OR"):
        return None
    elif acc in F23._vars(g):
        ops = F23._ops(g)
        if corpo == "acum":
            gk = "cmp"
        elif corpo == "conta":
            gk = "has" if "HAS" in ops else "dget" if "DGET" in ops else None
        else:
            gk = "in" if "IN" in ops else "len" if "LEN" in ops else None
        if gk is None:
            return None
    else:
        gk = "g"
    ce = F23._corpo_expr(ch, bs)
    if ce is None:
        return None
    cm = _chamada_mais_externa(ce)
    if cm is None:
        if F23.prof(ce) > PM[(corpo, bool(p))]:
            return None
        uk = "u"
    else:
        arg = max(cm[1:], key=F23.prof)
        uk = "cc" if F23.prof(arg) > PM[(corpo, bool(p))] else "c"
    return (corpo, gk, uk, p)


_VAR = re.compile(r"^(P|I|L|D|X)\d+$")


def abstrata(toks):
    """estrutura abstrata (para contar subestruturas distintas): variáveis viram a classe, constantes viram C"""
    return tuple(("C" if re.match(r"^C\d+$", x) else (_VAR.match(x).group(1) if _VAR.match(x) else x)) for x in toks)


# ------------------------------------------------------------------ teste discriminante (mutantes da peça-alvo)
def _subst_eq(e, alvo, novo):
    if e == alvo:
        return novo
    if not isinstance(e, list):
        return e
    return [_subst_eq(x, alvo, novo) for x in e]


def _mutantes_alvo(ast, cel):
    """mutantes que removem as peças não triviais da célula: guarda -> sempre verdadeira e guarda negada;
    chamada da atualização -> só o argumento (sem a chamada; todas as ocorrências iguais trocadas)"""
    corpo, gk, uk, _p = cel
    out = []
    loop = next(s for s in ast if s[0] == "FOR")
    bl = loop[3]
    if gk != "-":
        cond = bl[0][1]
        for novo in ("TRUE", ["NOT", cond]):
            out.append(("guarda", [_subst_eq(s, cond, novo) if s is loop else s for s in ast]))
    if uk != "u":
        st = bl[0][2][0] if gk != "-" else bl[0]
        if corpo == "acum":
            e = st[2]
            busca = [x for x in e[1:] if x not in ("I1", "I2")] if isinstance(e, list) else []
        else:
            busca = [st[2]]
        cm = next((c for c in (_chamada_mais_externa(x) for x in busca) if c is not None), None)
        if cm is not None:
            arg = max(cm[1:], key=F23.prof)
            out.append(("chamada", [_subst_eq(s, cm, arg) if s is loop else s for s in ast]))
    return out


def discriminante(ast, sig, vis):
    """True se cada mutante da peça-alvo diverge da referência em pelo menos um exemplo VISÍVEL"""
    cel = celula_de(T.canon(T17.serializar(ast)))
    if cel is None:
        return False, "fora_da_matriz"
    for tipo, m in _mutantes_alvo(ast, cel):
        if all(T.saida(m, a) == T.saida(ast, a) for a in vis):
            return False, "inocua_" + tipo
    return True, None


def criar(r, cel, frase, vistos):
    """-> (tarefa, motivo)"""
    try:
        ast, sig = gerar(r, cel)
    except T17._Falha:
        return None, "amostra"
    toks = T.canon(T17.serializar(ast))
    if len(toks) > D.LIM.max_tokens or not D.valido(toks, *sig):
        return None, "invalido"
    if " ".join(toks) in vistos:
        return None, "duplicado"
    ast = D.analisar(toks, *sig)
    corpo = cel[0]
    if E.esboco_de_tokens(toks) != (corpo, mods(cel)):
        return None, "esboco"
    if celula_de(toks) != cel:
        return None, "celula"
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, None)
    if vis is None:
        return None, info
    ok, mot = discriminante(ast, sig, vis)
    if not ok:
        return None, mot
    outs, mot = T17.checar_programa(toks, sig, vis + ocu)
    if mot:
        return None, mot
    t = T.montar(r, 7, toks, sig, vis, outs[:4], ocu, T17.NOMES_A, frase, None)
    t["celula"] = E.nome_familia(corpo, mods(cel))
    t["celula_e26"] = nome(cel)
    t["ordem"] = ordem(cel)
    t["mutacao"] = info
    return t, None


def criar_in(r, f, frase, vistos):
    """retenção / teste_in: o gerador in-dist do E21"""
    return F21.criar(r, f, frase, vistos)

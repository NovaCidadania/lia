"""E17 §3: DSL tipada de fundamentos de programação (subconjunto de Python), serializada em PREFIXO.

Um programa é o CORPO de `def f(p1, p2, ...)`, com assinatura dada pela tarefa. Tipos: int, bool, list[int], dict[int,int].
Nomes canônicos posicionais na DSL (P1..P3 parâmetros, I1..I3 locais int, L1..L2 listas, D1 dicionário, X1..X2 variáveis de laço);
os nomes reais aparecem só no pedido e na assinatura e só voltam na tradução para Python.

Componentes (todos determinísticos e sem aprendizado):
  Automato     — dado o prefixo, o conjunto de tokens válidos (tipo, escopo, aridade, limites). Usado para decodificação restrita
                 da rede, para gerar dados e para a enumeração sem rede.
  analisar     — tokens -> AST (recusa o que não for programa completo e bem tipado).
  executar     — interpretador próprio (limite de passos).
  para_python  — tradutor AST -> código Python; o oráculo independente executa ESTE código em subprocesso.
"""
import random

VERSAO = "lia-e17-dsl/1"
T_INT, T_BOOL, T_LIST, T_DICT = "int", "bool", "list", "dict"

OPS = {
    "ADD": (T_INT, [T_INT, T_INT]), "SUB": (T_INT, [T_INT, T_INT]), "MUL": (T_INT, [T_INT, T_INT]),
    "FDIV": (T_INT, [T_INT, "kpos"]), "MOD": (T_INT, [T_INT, "kpos"]),
    "MIN": (T_INT, [T_INT, T_INT]), "MAX": (T_INT, [T_INT, T_INT]), "ABS": (T_INT, [T_INT]),
    "LEN": (T_INT, [T_LIST]), "SUM": (T_INT, [T_LIST]), "MAXL": (T_INT, [T_LIST]), "MINL": (T_INT, [T_LIST]),
    "DGET": (T_INT, [T_DICT, T_INT]), "DLEN": (T_INT, [T_DICT]),
    "LT": (T_BOOL, [T_INT, T_INT]), "LE": (T_BOOL, [T_INT, T_INT]), "GT": (T_BOOL, [T_INT, T_INT]), "GE": (T_BOOL, [T_INT, T_INT]),
    "EQ": (T_BOOL, [T_INT, T_INT]), "NE": (T_BOOL, [T_INT, T_INT]),
    "AND": (T_BOOL, [T_BOOL, T_BOOL]), "OR": (T_BOOL, [T_BOOL, T_BOOL]), "NOT": (T_BOOL, [T_BOOL]),
    "IN": (T_BOOL, [T_INT, T_LIST]), "HAS": (T_BOOL, [T_DICT, T_INT]),
    "SORTED": (T_LIST, [T_LIST]), "REV": (T_LIST, [T_LIST]), "RANGE": (T_LIST, [T_INT]),
}
CONSTS = ["C%d" % i for i in range(11)]
KPOS = ["C%d" % i for i in range(2, 10)]
FOLHAS = {T_INT: CONSTS, T_BOOL: ["TRUE", "FALSE"], T_LIST: ["EMPTYL"], T_DICT: ["EMPTYD"]}
VARS = ["P1", "P2", "P3", "I1", "I2", "I3", "L1", "L2", "D1", "X1", "X2"]
LOCAIS = {T_INT: ["I1", "I2", "I3"], T_LIST: ["L1", "L2"], T_DICT: ["D1"]}
SET_DE = {"SET_I": T_INT, "SET_L": T_LIST, "SET_D": T_DICT}
STMTS = ["RET", "SET_I", "SET_L", "SET_D", "IF", "FOR", "APPEND", "DSET"]
ESTRUT = ["{", "}", "ELSE", "IN_"]
TOKENS = STMTS + ESTRUT + VARS + CONSTS + list(OPS) + ["TRUE", "FALSE", "EMPTYL", "EMPTYD"]
IDX = {t: i for i, t in enumerate(TOKENS)}
RANGE_MAX = 30
PASSOS_MAX = 3000


class Limites:
    def __init__(self, prof_expr=4, stmts_topo=5, stmts_bloco=3, prof_bloco=2, max_tokens=90):
        self.prof_expr, self.stmts_topo, self.stmts_bloco, self.prof_bloco, self.max_tokens = prof_expr, stmts_topo, stmts_bloco, prof_bloco, max_tokens


LIM = Limites()


# ------------------------------------------------------------------ autômato de prefixo (decodificação restrita)
class Automato:
    """Estado do prefixo. permitidos() -> tokens válidos; consumir(t). terminado quando o RET do nível superior se completa.
    `filtro` (opcional) restringe os tokens permitidos (usado pelos níveis do gerador de dados)."""

    def __init__(self, tipos_params, tipo_ret, lim=LIM, filtro=None):
        self.tipos_params, self.ret, self.lim, self.filtro = list(tipos_params), tipo_ret, lim, filtro
        self.escopos = [{"P%d" % (i + 1): t for i, t in enumerate(tipos_params)}]
        self.pilha = [{"k": "stmts", "topo": True, "n": 0, "prof": 0, "fim": False}]
        self.tokens, self.terminado, self.invalido = [], False, False

    def copia(self):
        a = Automato.__new__(Automato)
        a.tipos_params, a.ret, a.lim, a.filtro = self.tipos_params, self.ret, self.lim, self.filtro
        a.escopos = [dict(e) for e in self.escopos]
        a.pilha = [dict(f) for f in self.pilha]
        a.tokens, a.terminado, a.invalido = list(self.tokens), self.terminado, self.invalido
        return a

    def _vars(self, tipo):
        vs = {}
        for e in self.escopos:
            vs.update(e)
        return sorted(v for v, t in vs.items() if t == tipo)

    def _definidas(self):
        vs = set()
        for e in self.escopos:
            vs |= set(e)
        return vs

    def _auto(self):
        while self.pilha and self.pilha[-1]["k"] in ("push", "pop", "def"):
            f = self.pilha.pop()
            if f["k"] == "push":
                self.escopos.append(dict(f.get("vars", {})))
            elif f["k"] == "pop":
                self.escopos.pop()
            elif f["nome"]:
                self.escopos[-1][f["nome"]] = f["tipo"]
        if not self.pilha:
            self.terminado = True

    def permitidos(self):
        if self.terminado or self.invalido:
            return []
        p = self._permitidos()
        if self.filtro is not None:
            p = [t for t in p if t in self.filtro]
        return p

    def _permitidos(self):
        f = self.pilha[-1]
        k = f["k"]
        perto_fim = len(self.tokens) >= self.lim.max_tokens - 12
        if k == "tok":
            return [f["t"]]
        if k == "stmts":
            if f["fim"]:
                return ["}"]
            cap = self.lim.stmts_topo if f["topo"] else self.lim.stmts_bloco
            out = ["RET"]
            if not f["topo"]:
                out.append("}")
            if f["n"] < cap and not perto_fim:
                out += ["SET_I", "SET_L", "SET_D"]
                if f["prof"] < self.lim.prof_bloco:
                    out += ["IF", "FOR"]
                if self._vars(T_LIST) and any(v.startswith("L") for v in self._vars(T_LIST)):
                    out.append("APPEND")
                if any(v.startswith("D") for v in self._vars(T_DICT)):
                    out.append("DSET")
            return out
        if k == "setvar":
            tipo = SET_DE[f["set"]]
            exist = [v for v in self._vars(tipo) if v in LOCAIS[tipo]]
            defin = self._definidas()
            novo = next((v for v in LOCAIS[tipo] if v not in defin), None)
            return exist + ([novo] if novo else [])
        if k == "localvar":
            return [v for v in self._vars(f["tipo"]) if v in LOCAIS[f["tipo"]]]
        if k == "expr":
            tipo, prof = f["tipo"], f["prof"]
            if tipo == "kpos":
                return list(KPOS)
            out = list(FOLHAS[tipo]) + self._vars(tipo)
            if prof < self.lim.prof_expr and not perto_fim:
                out += [op for op, (r, _) in OPS.items() if r == tipo]
            return out
        raise AssertionError(k)

    def consumir(self, t):
        if t not in self.permitidos():
            self.invalido = True
            raise ValueError("token %r inválido aqui (permitidos: %s)" % (t, self.permitidos()[:12]))
        self.tokens.append(t)
        f = self.pilha.pop()
        k = f["k"]
        if k == "stmts":
            if t == "}":
                pass
            elif t == "RET":
                if f["topo"]:
                    self.pilha.append({"k": "expr", "tipo": self.ret, "prof": 0})
                else:
                    self.pilha.append(dict(f, n=f["n"] + 1, fim=True))
                    self.pilha.append({"k": "expr", "tipo": self.ret, "prof": 0})
            else:
                self.pilha.append(dict(f, n=f["n"] + 1))
                d = f["prof"] + 1
                if t in SET_DE:
                    dfr = {"k": "def", "nome": None, "tipo": SET_DE[t]}
                    self.pilha += [dfr, {"k": "expr", "tipo": SET_DE[t], "prof": 0}, {"k": "setvar", "set": t, "def": dfr}]
                elif t == "IF":
                    blk = {"k": "stmts", "topo": False, "n": 0, "prof": d, "fim": False}
                    self.pilha += [{"k": "pop"}, dict(blk), {"k": "push"}, {"k": "tok", "t": "{"}, {"k": "tok", "t": "ELSE"},
                                   {"k": "pop"}, dict(blk), {"k": "push"}, {"k": "tok", "t": "{"}, {"k": "expr", "tipo": T_BOOL, "prof": 0}]
                elif t == "FOR":
                    x = "X1" if "X1" not in self._definidas() else "X2"
                    blk = {"k": "stmts", "topo": False, "n": 0, "prof": d, "fim": False}
                    self.pilha += [{"k": "pop"}, blk, {"k": "push", "vars": {x: T_INT}}, {"k": "tok", "t": "{"},
                                   {"k": "expr", "tipo": T_LIST, "prof": 0}, {"k": "tok", "t": "IN_"}, {"k": "tok", "t": x}]
                elif t == "APPEND":
                    self.pilha += [{"k": "expr", "tipo": T_INT, "prof": 0}, {"k": "localvar", "tipo": T_LIST}]
                elif t == "DSET":
                    self.pilha += [{"k": "expr", "tipo": T_INT, "prof": 0}, {"k": "expr", "tipo": T_INT, "prof": 0}, {"k": "localvar", "tipo": T_DICT}]
        elif k == "setvar":
            if t not in self._definidas():
                f["def"]["nome"] = t
        elif k == "expr" and t in OPS:
            args = OPS[t][1]
            for a in reversed(args):
                self.pilha.append({"k": "expr", "tipo": a, "prof": f["prof"] + 1})
        self._auto()
        if len(self.tokens) > self.lim.max_tokens:
            self.invalido = True
        return self


def valido(tokens, tipos_params, tipo_ret):
    a = Automato(tipos_params, tipo_ret)
    try:
        for t in tokens:
            a.consumir(t)
    except ValueError:
        return False
    return a.terminado


# ------------------------------------------------------------------ tokens -> AST
def analisar(tokens, tipos_params, tipo_ret):
    """-> AST (listas aninhadas) ou levanta ValueError. Usa o autômato para garantir tipos e escopos."""
    if not valido(tokens, tipos_params, tipo_ret):
        raise ValueError("programa inválido")
    it = iter(tokens)

    def expr():
        t = next(it)
        if t in OPS:
            return [t] + [expr() for _ in OPS[t][1]]
        return t

    def bloco():
        assert next(it) == "{"
        out = []
        while True:
            t = next(it)
            if t == "}":
                return out
            s = stmt(t)
            out.append(s)

    def stmt(t):
        if t == "RET":
            return ["RET", expr()]
        if t in SET_DE:
            return [t, next(it), expr()]
        if t == "IF":
            c = expr(); a = bloco(); assert next(it) == "ELSE"; b = bloco()
            return ["IF", c, a, b]
        if t == "FOR":
            x = next(it); assert next(it) == "IN_"; l = expr(); b = bloco()
            return ["FOR", x, l, b]
        if t == "APPEND":
            return ["APPEND", next(it), expr()]
        if t == "DSET":
            return ["DSET", next(it), expr(), expr()]
        raise ValueError(t)

    corpo = []
    while True:
        s = stmt(next(it))
        corpo.append(s)
        if s[0] == "RET":
            return corpo


# ------------------------------------------------------------------ interpretador
class ErroExec(Exception):
    pass


class _Ret(Exception):
    def __init__(self, v):
        self.v = v


def executar(ast, args, cov=None):
    """cov (opcional): conjunto onde se registram comandos executados, ramos de IF tomados e laços que iteraram"""
    amb = {"P%d" % (i + 1): (list(a) if isinstance(a, list) else dict(a) if isinstance(a, dict) else a) for i, a in enumerate(args)}
    passos = [0]

    def ev(e):
        if isinstance(e, str):
            if e[0] == "C" and e[1:].isdigit():
                return int(e[1:])
            if e == "TRUE":
                return True
            if e == "FALSE":
                return False
            if e == "EMPTYL":
                return []
            if e == "EMPTYD":
                return {}
            if e not in amb:
                raise ErroExec("variável não definida " + e)
            return amb[e]
        op, a = e[0], [ev(x) for x in e[1:]] if e[0] not in ("AND", "OR") else None
        if op == "AND":
            return ev(e[1]) and ev(e[2])
        if op == "OR":
            return ev(e[1]) or ev(e[2])
        if op == "ADD": return a[0] + a[1]
        if op == "SUB": return a[0] - a[1]
        if op == "MUL":
            r = a[0] * a[1]
            if abs(r) > 10 ** 12:
                raise ErroExec("inteiro grande")
            return r
        if op == "FDIV": return a[0] // a[1]
        if op == "MOD": return a[0] % a[1]
        if op == "MIN": return min(a[0], a[1])
        if op == "MAX": return max(a[0], a[1])
        if op == "ABS": return abs(a[0])
        if op == "LEN": return len(a[0])
        if op == "SUM": return sum(a[0])
        if op == "MAXL": return max(a[0], default=0)
        if op == "MINL": return min(a[0], default=0)
        if op == "DGET": return a[0].get(a[1], 0)
        if op == "DLEN": return len(a[0])
        if op == "LT": return a[0] < a[1]
        if op == "LE": return a[0] <= a[1]
        if op == "GT": return a[0] > a[1]
        if op == "GE": return a[0] >= a[1]
        if op == "EQ": return a[0] == a[1]
        if op == "NE": return a[0] != a[1]
        if op == "NOT": return not a[0]
        if op == "IN": return a[0] in a[1]
        if op == "HAS": return a[1] in a[0]
        if op == "SORTED": return sorted(a[0])
        if op == "REV": return list(reversed(a[0]))
        if op == "RANGE": return list(range(max(0, min(a[0], RANGE_MAX))))
        raise ErroExec(op)

    def bloco(ss):
        for s in ss:
            if cov is not None:
                cov.add(id(s))
            passos[0] += 1
            if passos[0] > PASSOS_MAX:
                raise ErroExec("passos")
            k = s[0]
            if k == "RET":
                raise _Ret(ev(s[1]))
            if k == "SET_I":
                amb[s[1]] = ev(s[2])
            elif k == "SET_L":
                amb[s[1]] = list(ev(s[2]))
            elif k == "SET_D":
                amb[s[1]] = dict(ev(s[2]))
            elif k == "IF":
                c = ev(s[1])
                if cov is not None:
                    cov.add((id(s), bool(c)))
                bloco(s[2] if c else s[3])
            elif k == "FOR":
                for x in list(ev(s[2])):
                    if cov is not None:
                        cov.add((id(s), "iter"))
                    amb[s[1]] = x
                    bloco(s[3])
                amb.pop(s[1], None)
            elif k == "APPEND":
                if len(amb[s[1]]) > 10000:
                    raise ErroExec("lista grande")
                amb[s[1]].append(ev(s[2]))
            elif k == "DSET":
                amb[s[1]][ev(s[2])] = ev(s[3])
        return None

    try:
        bloco(ast)
    except _Ret as r:
        return r.v
    except ErroExec:
        raise
    except (ZeroDivisionError, TypeError, KeyError, RecursionError, OverflowError) as ex:
        raise ErroExec(type(ex).__name__)
    raise ErroExec("sem retorno")


# ------------------------------------------------------------------ tradução para Python (o oráculo executa isto)
_PY_BIN = {"ADD": "+", "SUB": "-", "MUL": "*", "FDIV": "//", "MOD": "%", "LT": "<", "LE": "<=", "GT": ">", "GE": ">=", "EQ": "==", "NE": "!="}


def para_python(ast, nomes_params, nome_func="f", nomes_locais=None):
    nl = dict(nomes_locais or {})
    nomes = {"P%d" % (i + 1): n for i, n in enumerate(nomes_params)}
    nomes.update({v: nl.get(v, v.lower()) for v in VARS if not v.startswith("P")})

    def ex(e):
        if isinstance(e, str):
            if e[0] == "C" and e[1:].isdigit():
                return e[1:]
            return {"TRUE": "True", "FALSE": "False", "EMPTYL": "[]", "EMPTYD": "{}"}.get(e, nomes.get(e, e))
        op, a = e[0], [ex(x) for x in e[1:]]
        if op in _PY_BIN:
            return "(%s %s %s)" % (a[0], _PY_BIN[op], a[1])
        return {"MIN": "min(%s, %s)", "MAX": "max(%s, %s)", "ABS": "abs(%s)", "LEN": "len(%s)", "SUM": "sum(%s)",
                "MAXL": "max(%s, default=0)", "MINL": "min(%s, default=0)", "DGET": "%s.get(%s, 0)", "DLEN": "len(%s)",
                "AND": "(%s and %s)", "OR": "(%s or %s)", "NOT": "(not %s)", "IN": "(%s in %s)", "HAS": "(%s in %s)",
                "SORTED": "sorted(%s)", "REV": "list(reversed(%s))", "RANGE": "list(range(max(0, min(%s, " + str(RANGE_MAX) + "))))"}[op] % (
            tuple(a) if op != "HAS" else (a[1], a[0]))

    linhas = ["def %s(%s):" % (nome_func, ", ".join(nomes_params))]

    def bl(ss, ind):
        if not ss:
            linhas.append(ind + "pass")
        for s in ss:
            k = s[0]
            if k == "RET":
                linhas.append(ind + "return " + ex(s[1]))
            elif k == "SET_I":
                linhas.append("%s%s = %s" % (ind, nomes[s[1]], ex(s[2])))
            elif k == "SET_L":
                linhas.append("%s%s = list(%s)" % (ind, nomes[s[1]], ex(s[2])))
            elif k == "SET_D":
                linhas.append("%s%s = dict(%s)" % (ind, nomes[s[1]], ex(s[2])))
            elif k == "IF":
                linhas.append("%sif %s:" % (ind, ex(s[1]))); bl(s[2], ind + "    ")
                linhas.append(ind + "else:"); bl(s[3], ind + "    ")
            elif k == "FOR":
                linhas.append("%sfor %s in list(%s):" % (ind, nomes[s[1]], ex(s[2]))); bl(s[3], ind + "    ")
            elif k == "APPEND":
                linhas.append("%s%s.append(%s)" % (ind, nomes[s[1]], ex(s[2])))
            elif k == "DSET":
                linhas.append("%s%s[%s] = %s" % (ind, nomes[s[1]], ex(s[2]), ex(s[3])))
    bl(ast, "    ")
    return "\n".join(linhas) + "\n"


# ------------------------------------------------------------------ conceitos (para níveis e partição OOD)
def conceitos(tokens):
    ts = set(tokens)
    c = {"expr"}
    if ts & {"SET_I"}:
        c.add("var")
    if ts & {"MIN", "MAX", "ABS", "LEN", "SUM", "MAXL", "MINL", "SORTED", "REV", "DLEN"}:
        c.add("call")
    if ts & {"IF"}:
        c.add("cond")
    if ts & {"FOR"}:
        c.add("loop")
    if ts & {"SET_L", "APPEND"}:
        c.add("list")
    if ts & {"SET_D", "DSET", "DGET", "HAS", "DLEN"}:
        c.add("dict")
    return c


def _tem_var(e):
    if isinstance(e, str):
        return e in VARS
    return any(_tem_var(x) for x in e[1:])


def degenerado(ast):
    """forma sem sentido: operação só sobre constantes/vazios, vazio fora de atribuição direta, cópia de si mesmo, IF/FOR sem variável"""
    def ex(e, topo_set=False):
        if isinstance(e, str):
            return e in ("EMPTYL", "EMPTYD") and not topo_set
        if not _tem_var(e):
            return True
        if len(e) == 3 and e[0] in ("SUB", "EQ", "NE", "LT", "LE", "GT", "GE", "MIN", "MAX", "AND", "OR") and str(e[1]) == str(e[2]):
            return True
        return any(ex(x) for x in e[1:])

    def bl(ss):
        for s in ss:
            k = s[0]
            if k == "RET" and ex(s[1]):
                return True
            if k in SET_DE and (s[1] == s[2] or ex(s[2], topo_set=True)):
                return True
            if k == "IF" and (not _tem_var(s[1]) or ex(s[1]) or bl(s[2]) or bl(s[3])):
                return True
            if k == "FOR" and (not _tem_var(s[2]) or ex(s[2]) or bl(s[3])):
                return True
            if k == "APPEND" and ex(s[2]):
                return True
            if k == "DSET" and (ex(s[2]) or ex(s[3])):
                return True
        return False
    return bl(ast)


def cobertura_completa(ast, cov):
    """todo comando executou em alguma entrada, todo IF tomou os dois ramos, todo FOR iterou"""
    def bl(ss):
        for s in ss:
            if id(s) not in cov:
                return False
            if s[0] == "IF" and not ((id(s), True) in cov and (id(s), False) in cov and bl(s[2]) and bl(s[3])):
                return False
            if s[0] == "FOR" and not ((id(s), "iter") in cov and bl(s[3])):
                return False
        return True
    return bl(ast)


def esqueleto(tokens):
    """forma estrutural: constantes abstraídas (para a linha de base de templates e para famílias)"""
    return tuple("C?" if (t[0] == "C" and t[1:].isdigit()) else t for t in tokens)


def familia(tokens):
    """família estrutural para IC: sequência de tokens de comando/operador (sem variáveis nem constantes)"""
    return " ".join(t for t in tokens if t in OPS or t in STMTS or t in ("ELSE",))

"""E14: IR/AST única para programas pequenos, renderizada em Python e JavaScript (docs/avaliacao/E14.md §3).

Nós são listas JSON. Expressões: ["var",n] ["int",v] ["bool",b] ["bin",op,a,b] ["cmp",op,a,b] ["log",op,a,b] ["not",a]
["call",fn,[args]] ["idx",a,i] ["lista"] ["mnew"] ["mget",m,k,padrao] ["mhas",m,k] ["msize",m].
Comandos: ["set",n,e] ["if",c,[...],[...]] ["for",n,e,[...]] ["range",n,a,b,[...]] ["while",c,[...]] ["ret",e] ["break"]
["push",n,e] ["mset",m,k,v]. Função: {"nome","params":[[n,tipo]],"corpo":[...]}.

Execução: renderização INSTRUMENTADA (combustível nos laços, índice/divisão/resto com checagem) com a mesma semântica nas duas
linguagens; o diff e a auditoria usam a renderização LIMPA."""
import copy, difflib, json, os, subprocess, tempfile

CMP = ("<", "<=", ">", ">=", "==", "!=")
ARIT1, ARIT2 = ("+", "-", "*"), ("//", "%")
COMBUSTIVEL = 400
CLASSES_EDICAO = ("cmp", "arit", "log", "nao", "const", "bool", "pm1", "var", "minmax", "troca")


# ------------------------------------------------------------------ tipos e escopo
def tipo_expr(e, tipos):
    k = e[0]
    if k in ("int", "bin", "msize", "mget") or (k == "call") or k == "idx":
        return "int"
    if k in ("bool", "cmp", "log", "not", "mhas"):
        return "bool"
    if k == "lista":
        return "lista"
    if k == "mnew":
        return "mapa"
    if k == "var":
        return tipos.get(e[1], "int")
    return "int"


def tipos_funcao(fn):
    tipos = {n: ("lista" if t.startswith("lista") else "int") for n, t in fn["params"]}

    def vis(b):
        for s in b:
            if s[0] == "set" and s[1] not in tipos:
                tipos[s[1]] = tipo_expr(s[2], tipos)
            elif s[0] == "for":
                tipos[s[1]] = "int"; vis(s[3])
            elif s[0] == "range":
                tipos[s[1]] = "int"; vis(s[4])
            elif s[0] == "if":
                vis(s[2]); vis(s[3])
            elif s[0] == "while":
                vis(s[2])
    vis(fn["corpo"])
    return tipos


def validar(fn):
    """toda variável atribuída tem a primeira atribuição no nível de topo (mesmo escopo em Python e JS)"""
    topo = {s[1] for s in fn["corpo"] if s[0] == "set"}
    params = {n for n, _ in fn["params"]}

    def vis(b, nivel):
        for s in b:
            if s[0] == "set" and s[1] not in params:
                assert s[1] in topo, "variável %s declarada fora do topo" % s[1]
            for sub in _blocos(s):
                vis(sub, nivel + 1)
    vis(fn["corpo"], 0)
    return True


def _blocos(s):
    return {"if": lambda: [s[2], s[3]], "for": lambda: [s[3]], "range": lambda: [s[4]], "while": lambda: [s[2]]}.get(s[0], lambda: [])()


# ------------------------------------------------------------------ renderização
def _r_expr(e, L, ins):
    k = e[0]
    R = lambda x: _r_expr(x, L, ins)  # noqa: E731
    if k == "var":
        return e[1]
    if k == "int":
        return str(e[1])
    if k == "bool":
        return ("True" if e[1] else "False") if L == "py" else ("true" if e[1] else "false")
    if k == "bin":
        op, a, b = e[1], R(e[2]), R(e[3])
        if op in ("//", "%"):
            if ins:
                return "%s(%s, %s)" % ("_dv" if op == "//" else "_md", a, b)
            if L == "py":
                return "(%s %s %s)" % (a, op, b)
            return "Math.floor(%s / %s)" % (a, b) if op == "//" else "(((%s %% %s) + %s) %% %s)" % (a, b, b, b)
        if ins:
            return "_ck(%s %s %s)" % (a, op, b)
        return "(%s %s %s)" % (a, op, b)
    if k == "cmp":
        op = {"==": "===", "!=": "!=="}.get(e[1], e[1]) if L == "js" else e[1]
        return "(%s %s %s)" % (R(e[2]), op, R(e[3]))
    if k == "log":
        op = e[1] if L == "py" else {"and": "&&", "or": "||"}[e[1]]
        return "(%s %s %s)" % (R(e[2]), op, R(e[3]))
    if k == "not":
        return ("(not %s)" if L == "py" else "(!%s)") % R(e[1])
    if k == "call":
        fn, args = e[1], [R(a) for a in e[2]]
        if fn == "len":
            return ("len(%s)" if L == "py" else "%s.length") % args[0]
        if L == "py":
            return "%s(%s)" % (fn, ", ".join(args))
        return "Math.%s(%s)" % (fn, ", ".join(args))
    if k == "idx":
        if ins:
            return "_ix(%s, %s)" % (R(e[1]), R(e[2]))
        return "%s[%s]" % (R(e[1]), R(e[2]))
    if k == "lista":
        return "[]"
    if k == "mnew":
        return "{}" if L == "py" else "new Map()"
    if k == "mget":
        m, kk, d = R(e[1]), R(e[2]), R(e[3])
        return "%s.get(%s, %s)" % (m, kk, d) if L == "py" else "(%s.has(%s) ? %s.get(%s) : %s)" % (m, kk, m, kk, d)
    if k == "mhas":
        return ("(%s in %s)" % (R(e[2]), R(e[1]))) if L == "py" else "%s.has(%s)" % (R(e[1]), R(e[2]))
    if k == "msize":
        return ("len(%s)" if L == "py" else "%s.size") % R(e[1])
    raise ValueError(e)


def _r_bloco(b, L, ins, ind, decl, out):
    p = "    " * ind if L == "py" else "  " * ind
    R = lambda x: _r_expr(x, L, ins)  # noqa: E731
    if L == "py" and not b:
        out.append(p + "pass")
    for s in b:
        k = s[0]
        if k == "set":
            if L == "js" and s[1] not in decl:
                decl.add(s[1]); out.append(p + "let %s = %s;" % (s[1], R(s[2])))
            else:
                out.append(p + ("%s = %s" if L == "py" else "%s = %s;") % (s[1], R(s[2])))
        elif k == "if":
            out.append(p + ("if %s:" if L == "py" else "if (%s) {") % R(s[1]))
            _r_bloco(s[2], L, ins, ind + 1, decl, out)
            if s[3]:
                out.append(p + ("else:" if L == "py" else "} else {"))
                _r_bloco(s[3], L, ins, ind + 1, decl, out)
            if L == "js":
                out.append(p + "}")
        elif k == "for":
            out.append(p + ("for %s in %s:" % (s[1], R(s[2])) if L == "py" else "for (const %s of %s) {" % (s[1], R(s[2]))))
            if ins:
                out.append(p + ("    _f()" if L == "py" else "  _f();"))
            _r_bloco(s[3], L, ins, ind + 1, decl, out)
            if L == "js":
                out.append(p + "}")
        elif k == "range":
            if L == "py":
                out.append(p + "for %s in range(%s, %s):" % (s[1], R(s[2]), R(s[3])))
            else:
                fim = "_fim%d" % ind  # a faixa é avaliada uma vez, como range() em Python
                out.append(p + "for (let %s = %s, %s = %s; %s < %s; %s++) {" % (s[1], R(s[2]), fim, R(s[3]), s[1], fim, s[1]))
            if ins:
                out.append(p + ("    _f()" if L == "py" else "  _f();"))
            _r_bloco(s[4], L, ins, ind + 1, decl, out)
            if L == "js":
                out.append(p + "}")
        elif k == "while":
            out.append(p + ("while %s:" if L == "py" else "while (%s) {") % R(s[1]))
            if ins:
                out.append(p + ("    _f()" if L == "py" else "  _f();"))
            _r_bloco(s[2], L, ins, ind + 1, decl, out)
            if L == "js":
                out.append(p + "}")
        elif k == "ret":
            out.append(p + ("return %s" if L == "py" else "return %s;") % R(s[1]))
        elif k == "break":
            out.append(p + ("break" if L == "py" else "break;"))
        elif k == "push":
            out.append(p + ("%s.append(%s)" if L == "py" else "%s.push(%s);") % (s[1], R(s[2])))
        elif k == "mset":
            out.append(p + ("%s[%s] = %s" if L == "py" else "%s.set(%s, %s);") % (R(s[1]), R(s[2]), R(s[3])))
        else:
            raise ValueError(s)


def render(fn, L, ins=False):
    out = []
    ps = ", ".join(n for n, _ in fn["params"])
    out.append(("def %s(%s):" if L == "py" else "function %s(%s) {") % (fn["nome"], ps))
    _r_bloco(fn["corpo"], L, ins, 1, set(), out)
    if L == "js":
        out.append("}")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ percurso e edições
def _filhos_expr(e):
    k = e[0]
    if k in ("bin", "cmp", "log"):
        return [2, 3]
    if k == "not":
        return [1]
    if k == "idx":
        return [1, 2]
    if k == "mget":
        return [1, 2, 3]
    if k == "mhas":
        return [1, 2]
    if k == "msize":
        return [1]
    return []


def obter(fn, caminho):
    x = fn["corpo"]
    for i in caminho:
        x = x[i]
    return x


def _percorrer(fn):
    """gera (caminho, nó, papel, visíveis) para cada expressão; papel: cond, faixa, indice, valor, retorno"""
    tipos = tipos_funcao(fn)
    topo = [n for n, _ in fn["params"]] + [s[1] for s in fn["corpo"] if s[0] == "set"]
    seen = []

    def vis_vars(laco):
        vs = []
        for n in topo + laco:
            if n not in vs:
                vs.append(n)
        return vs

    def ex(e, cam, papel, laco, raiz=False):
        vs = vis_vars(laco)
        seen.append((tuple(cam), e, papel, vs, raiz))
        for i in _filhos_expr(e):
            ex(e[i], cam + [i], "indice" if (e[0] == "idx" and i == 2) else ("cond" if e[0] in ("log", "not") and papel == "cond" else "valor"), laco)
        if e[0] == "call":
            for j, a in enumerate(e[2]):
                ex(a, cam + [2, j], "valor", laco)

    def bl(b, cam, laco):
        for i, s in enumerate(b):
            c = cam + [i]
            k = s[0]
            if k == "set":
                ex(s[2], c + [2], "valor", laco)
            elif k == "if":
                ex(s[1], c + [1], "cond", laco, True); bl(s[2], c + [2], laco); bl(s[3], c + [3], laco)
            elif k == "for":
                ex(s[2], c + [2], "valor", laco); bl(s[3], c + [3], laco + [s[1]])
            elif k == "range":
                ex(s[2], c + [2], "faixa", laco); ex(s[3], c + [3], "faixa", laco); bl(s[4], c + [4], laco + [s[1]])
            elif k == "while":
                ex(s[1], c + [1], "cond", laco, True); bl(s[2], c + [2], laco)
            elif k == "ret":
                ex(s[1], c + [1], "retorno", laco)
            elif k == "push":
                ex(s[2], c + [2], "valor", laco)
            elif k == "mset":
                ex(s[1], c + [1], "valor", laco); ex(s[2], c + [2], "valor", laco); ex(s[3], c + [3], "valor", laco)
    bl(fn["corpo"], [], [])
    return seen, tipos


def edicoes(fn):
    """edições de um passo, fechadas sob inversão: lista de {caminho, classe, novo (nó), rotulo}"""
    seen, tipos = _percorrer(fn)
    out = []

    def add(cam, cl, novo, rot):
        out.append({"caminho": list(cam), "classe": cl, "novo": novo, "rotulo": rot})

    for cam, e, papel, vs, raiz in seen:
        k = e[0]
        if k == "cmp":
            for op in CMP:
                if op != e[1]:
                    add(cam, "cmp", ["cmp", op, e[2], e[3]], op)
        if k == "bin":
            grupo = ARIT1 if e[1] in ARIT1 else ARIT2
            for op in grupo:
                if op != e[1]:
                    add(cam, "arit", ["bin", op, e[2], e[3]], op)
            if e[1] == "-":
                add(cam, "troca", ["bin", "-", e[3], e[2]], "troca")
        if k == "log":
            add(cam, "log", ["log", "or" if e[1] == "and" else "and", e[2], e[3]], "or" if e[1] == "and" else "and")
        if raiz:  # condição inteira de if/while
            add(cam, "nao", e[1] if k == "not" else ["not", e], "nao")
        if k == "int":
            for d in (1, -1):
                add(cam, "const", ["int", e[1] + d], "%+d" % d)
        if k == "bool":
            add(cam, "bool", ["bool", not e[1]], "bool")
        if papel in ("faixa", "indice") and tipo_expr(e, tipos) == "int" and k != "int":
            if k == "bin" and e[1] in ("+", "-") and e[3] == ["int", 1]:
                add(cam, "pm1", e[2], "sem1")
            else:
                add(cam, "pm1", ["bin", "+", e, ["int", 1]], "+1")
                add(cam, "pm1", ["bin", "-", e, ["int", 1]], "-1")
        if k == "var":
            t = tipos.get(e[1])
            for v in vs:
                if v != e[1] and tipos.get(v) == t:
                    add(cam, "var", ["var", v], "var")
        if k == "call" and e[1] in ("max", "min"):
            add(cam, "minmax", ["call", "min" if e[1] == "max" else "max", e[2]], "minmax")
    # remove duplicatas exatas (mesmo caminho e mesmo nó novo)
    vistos, uniq = set(), []
    for x in out:
        ch = json.dumps([x["caminho"], x["novo"]])
        if ch not in vistos and x["novo"] != obter(fn, x["caminho"]):
            vistos.add(ch); uniq.append(x)
    return uniq


def sobrepoe(c1, c2):
    n = min(len(c1), len(c2))
    return list(c1[:n]) == list(c2[:n])


def aplicar(fn, eds):
    """aplica edições em nós que não se sobrepõem (independentes)"""
    for i in range(len(eds)):
        for j in range(i + 1, len(eds)):
            assert not sobrepoe(eds[i]["caminho"], eds[j]["caminho"]), "edições sobrepostas"
    g = copy.deepcopy(fn)
    for e in eds:
        cam = e["caminho"]
        x = g["corpo"]
        for i in cam[:-1]:
            x = x[i]
        x[cam[-1]] = copy.deepcopy(e["novo"])
    return g


def diff(fn_a, fn_b, L, nome_arquivo):
    a, b = render(fn_a, L), render(fn_b, L)
    return "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), "a/" + nome_arquivo, "b/" + nome_arquivo))


# ------------------------------------------------------------------ execução instrumentada
_PY_PRE = '''
_c = [0]
def _f():
    _c[0] -= 1
    if _c[0] < 0:
        raise Exception("combustivel")
def _ix(a, i):
    if type(i) is not int or i < 0 or i >= len(a):
        raise IndexError()
    return a[i]
def _ck(v):
    if v > 1000000000000 or v < -1000000000000:
        raise OverflowError()
    return v
def _dv(a, b):
    if b == 0:
        raise ZeroDivisionError()
    return a // b
def _md(a, b):
    if b == 0:
        raise ZeroDivisionError()
    return a % b
'''


def _norm_py(v):
    if type(v) is bool:
        return v
    if type(v) is int:
        return v
    if type(v) is list and all(type(x) is int for x in v):
        return list(v)
    return "erro"


_CACHE_PY = {}
_BASE_PY = {}


def _base_py():
    if not _BASE_PY:
        ns = {"__builtins__": {"max": max, "min": min, "abs": abs, "len": len, "range": range, "Exception": Exception, "IndexError": IndexError,
                               "ZeroDivisionError": ZeroDivisionError, "OverflowError": OverflowError, "type": type, "int": int}}
        exec(compile(_PY_PRE, "<e14-pre>", "exec"), ns)
        _BASE_PY.update(ns)
    return _BASE_PY


def _py_compilar(fn):
    """compila só a função; o prelúdio (combustível, índice, divisão) é compartilhado"""
    src = render(fn, "py", ins=True)
    f = _CACHE_PY.get(src)
    if f is None:
        base = _base_py()
        ns = dict(base)
        exec(compile(src, "<e14>", "exec"), ns)
        f = (ns[fn["nome"]], base["_c"])
        if len(_CACHE_PY) > 800:
            _CACHE_PY.clear()
        _CACHE_PY[src] = f
    return f


def _copia(args):
    return [list(a) if isinstance(a, (list, tuple)) else a for a in args]


_JS_PRE = r'''
class _Comb extends Error {}
let _c = 0;
function _f() { _c -= 1; if (_c < 0) throw new _Comb("comb"); }
function _ix(a, i) { if (!Number.isInteger(i) || i < 0 || i >= a.length) throw new Error("ix"); return a[i]; }
function _ck(v) { if (!(v <= 1e12 && v >= -1e12)) throw new Error("ck"); return v; }
function _dv(a, b) { if (b === 0) throw new Error("dv"); return Math.floor(a / b); }
function _md(a, b) { if (b === 0) throw new Error("md"); return ((a % b) + b) % b; }
function _norm(v) {
  if (typeof v === "boolean") return v;
  if (Number.isInteger(v)) return v === 0 ? 0 : v;
  if (Array.isArray(v) && v.every(x => Number.isInteger(x))) return v.map(x => x === 0 ? 0 : x);
  return "erro";
}
'''


def executar(fns, L, entradas, combustivel=COMBUSTIVEL):
    """saídas normalizadas de cada função em cada entrada (lista de argumentos); 'erro' para exceção/combustível"""
    if L == "py":
        res = []
        for fn in fns:
            f, c = _py_compilar(fn)
            linha = []
            for args in entradas:
                c[0] = combustivel
                try:
                    linha.append(_norm_py(f(*_copia(args))))
                except OverflowError:
                    linha.append("limite")
                except Exception as ex:  # noqa: BLE001
                    linha.append("limite" if str(ex) == "combustivel" else "erro")
            res.append(linha)
        return res
    partes = []
    for i, fn in enumerate(fns):
        partes.append("(function(){\n%s\nreturn %s; })()" % (render(fn, "js", ins=True), fn["nome"]))
    prog = (_JS_PRE + "const FS = [\n" + ",\n".join(partes) + "];\nconst X = " + json.dumps([list(_copia(a)) for a in entradas]) + ";\n"
            + "const out = FS.map(f => X.map(a => { _c = %d; try { return _norm(f(...a.map(v => Array.isArray(v) ? v.slice() : v))); } catch (e) { return (e instanceof _Comb || e.message === \"ck\") ? \"limite\" : \"erro\"; } }));\n" % combustivel
            + "process.stdout.write(JSON.stringify(out));\n")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(prog); cam = f.name
    try:
        p = subprocess.run(["node", "--stack-size=4000", cam], capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            raise RuntimeError("node falhou: " + p.stderr[:800])
        return json.loads(p.stdout)
    finally:
        os.unlink(cam)


# ------------------------------------------------------------------ tokens (para a rede)
def tokens(fn):
    """tokens linguagem-neutros com nomes anonimizados por ordem de aparição; posição de início de cada caminho de expressão"""
    nomes = {}

    def nm(n):
        if n not in nomes:
            nomes[n] = "v%d" % len(nomes)
        return nomes[n]
    for n, _ in fn["params"]:
        nm(n)
    toks, pos = [], {}

    def ex(e, cam):
        pos[tuple(cam)] = len(toks)
        k = e[0]
        if k == "var":
            toks.append(nm(e[1])); return
        if k == "int":
            toks.append("i%d" % max(-5, min(20, e[1]))); return
        if k == "bool":
            toks.append("T" if e[1] else "F"); return
        if k in ("bin", "cmp", "log"):
            toks.append("("); ex(e[2], cam + [2]); toks.append(e[1]); ex(e[3], cam + [3]); toks.append(")"); return
        if k == "not":
            toks.append("not"); ex(e[1], cam + [1]); return
        if k == "call":
            toks.append(e[1]); toks.append("(")
            for j, a in enumerate(e[2]):
                ex(a, cam + [2, j])
            toks.append(")"); return
        if k == "idx":
            ex(e[1], cam + [1]); toks.append("["); ex(e[2], cam + [2]); toks.append("]"); return
        if k in ("lista", "mnew"):
            toks.append(k); return
        if k == "mget":
            toks.append("mget"); ex(e[1], cam + [1]); ex(e[2], cam + [2]); ex(e[3], cam + [3]); return
        if k == "mhas":
            toks.append("mhas"); ex(e[1], cam + [1]); ex(e[2], cam + [2]); return
        if k == "msize":
            toks.append("msize"); ex(e[1], cam + [1]); return

    def bl(b, cam):
        toks.append("{")
        for i, s in enumerate(b):
            c = cam + [i]
            k = s[0]
            toks.append(k)
            if k == "set":
                toks.append(nm(s[1])); ex(s[2], c + [2])
            elif k == "if":
                ex(s[1], c + [1]); bl(s[2], c + [2]); bl(s[3], c + [3])
            elif k == "for":
                toks.append(nm(s[1])); ex(s[2], c + [2]); bl(s[3], c + [3])
            elif k == "range":
                toks.append(nm(s[1])); ex(s[2], c + [2]); ex(s[3], c + [3]); bl(s[4], c + [4])
            elif k == "while":
                ex(s[1], c + [1]); bl(s[2], c + [2])
            elif k == "ret":
                ex(s[1], c + [1])
            elif k == "push":
                toks.append(nm(s[1])); ex(s[2], c + [2])
            elif k == "mset":
                ex(s[1], c + [1]); ex(s[2], c + [2]); ex(s[3], c + [3])
            toks.append(";")
        toks.append("}")
    toks.append("fn")
    for n, t in fn["params"]:
        toks.append(nm(n)); toks.append(t)
    bl(fn["corpo"], [])
    return toks, pos, nomes

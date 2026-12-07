"""E15 §4.2/§6.1: HumanEval e MBPP — carga, divisão, sandbox (`python -I`, tempo por teste, limite de memória), diferencial contra a
solução canônica e o extrator permissivo do contrato-ouro (confirmado pela canônica)."""
import ast, gzip, hashlib, json, os, random, re, subprocess, sys, tempfile

BENCH = os.path.expanduser("~/.lia/benchmarks")


def carregar_humaneval():
    return [json.loads(l) for l in gzip.open(os.path.join(BENCH, "humaneval/HumanEval.jsonl.gz"), "rt")]


def carregar_mbpp():
    return [json.loads(l) for l in open(os.path.join(BENCH, "mbpp/mbpp.jsonl"))]


def particao_humaneval(task_id):
    return "dev_ood" if int(hashlib.sha256(("e15|he|" + task_id).encode()).hexdigest(), 16) % 2 == 0 else "teste_he"


def particao_mbpp(tid):
    if 601 <= tid <= 974:
        return "treino"
    if 511 <= tid <= 600:
        return "validacao"
    if 11 <= tid <= 510:
        return "teste_mbpp"
    return None


# ------------------------------------------------------------------ sandbox
_SANDBOX = r'''
import io, json, math, resource, signal, sys
resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 * 1024, 1536 * 1024 * 1024))
dados = json.load(open(sys.argv[1]))
class _T(Exception):
    pass
def _alarme(*a):
    raise _T()
signal.signal(signal.SIGALRM, _alarme)
def __e15_eq(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
        except Exception:
            return False
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) == type(b) and len(a) == len(b) and all(__e15_eq(x, y) for x, y in zip(a, b))
    return type(a) == type(b) and a == b if not (isinstance(a, bool) or isinstance(b, bool)) else a is b
out = []
real = sys.stdout
for prog in dados["progs"]:
    linha = []
    ns = {"__e15_eq": __e15_eq, "__name__": "__e15__"}
    sys.stdout = io.StringIO()
    try:
        signal.setitimer(signal.ITIMER_REAL, dados["timeout"] * 2)
        exec(dados.get("setup", ""), ns)
        exec(prog, ns)
        signal.setitimer(signal.ITIMER_REAL, 0)
        ok_prog = None
    except BaseException as ex:
        signal.setitimer(signal.ITIMER_REAL, 0)
        ok_prog = "compilacao: " + type(ex).__name__ + ": " + str(ex)[:120]
    for t in dados["testes"]:
        if ok_prog:
            linha.append([False, ok_prog])
            continue
        try:
            signal.setitimer(signal.ITIMER_REAL, dados["timeout"])
            if dados.get("coletar"):
                v = eval(t, dict(ns))
                signal.setitimer(signal.ITIMER_REAL, 0)
                rp = repr(v)
                import ast as _a
                _a.literal_eval(rp)
                linha.append([True, rp])
            else:
                exec(t, dict(ns))
                signal.setitimer(signal.ITIMER_REAL, 0)
                linha.append([True, ""])
        except _T:
            linha.append([False, "tempo esgotado"])
        except BaseException as ex:
            signal.setitimer(signal.ITIMER_REAL, 0)
            linha.append([False, (type(ex).__name__ + ": " + str(ex))[:160].split("\n")[0]])
    sys.stdout = real
    out.append(linha)
real.write(json.dumps(out))
'''


def executar(progs, testes, setup="", timeout=2.0, coletar=False):
    """roda cada programa contra cada teste (instruções Python); devolve [[(ok, msg)]] por programa.
    coletar=True: os testes são expressões e msg é o repr literal do valor"""
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, "sb.py"); j = os.path.join(d, "in.json")
        open(s, "w").write(_SANDBOX)
        json.dump({"progs": progs, "testes": testes, "setup": setup, "timeout": timeout, "coletar": coletar}, open(j, "w"))
        lim = 30 + len(progs) * (len(testes) + 2) * timeout * 1.2
        try:
            p = subprocess.run([sys.executable, "-I", s, j], capture_output=True, text=True, timeout=lim, cwd=d)
            return [[(bool(a), b) for a, b in l] for l in json.loads(p.stdout)]
        except Exception:  # noqa: BLE001
            if len(progs) > 1:
                return [executar([p_], testes, setup, timeout, coletar)[0] for p_ in progs]
            return [[(False, "sandbox falhou")] * len(testes)]


# ------------------------------------------------------------------ chamadas, literais e diferencial
def _literal(src):
    try:
        return True, ast.literal_eval(src)
    except Exception:  # noqa: BLE001
        return False, None


def chamada(texto, entry, ini=0):
    """acha `entry(` a partir de ini e devolve (inicio, fim, args_src) com parênteses balanceados"""
    k = texto.find(entry + "(", ini)
    while k >= 0 and k > 0 and (texto[k - 1].isalnum() or texto[k - 1] == "_"):
        k = texto.find(entry + "(", k + 1)
    if k < 0:
        return None
    i = k + len(entry); prof = 0; q = None
    for j in range(i, min(len(texto), i + 2000)):
        c = texto[j]
        if q:
            if c == q and texto[j - 1] != "\\":
                q = None
            continue
        if c in "'\"":
            q = c
        elif c in "([{":
            prof += 1
        elif c in ")]}":
            prof -= 1
            if prof == 0:
                return k, j + 1, texto[i + 1:j]
    return None


def args_tupla(args_src):
    ok, v = _literal("(" + args_src + ",)") if args_src.strip() else (True, ())
    return (ok, tuple(v) if ok else None)


def mutar_valor(v, r):
    if isinstance(v, bool):
        return [not v]
    if isinstance(v, int):
        return [v + 1, v - 1, v * 2, -v, 0, v + r.randint(2, 9)]
    if isinstance(v, float):
        return [v * 2, v + 0.5, -v, 0.0]
    if isinstance(v, str):
        return [v[::-1], v[1:], v + v[:1], v.upper(), v.lower(), ""] if v else ["a", "ab"]
    if isinstance(v, (list, tuple)):
        T = type(v)
        vs = [T(reversed(v)), T(v[:-1]), T(list(v) + list(v[:1])), T()]
        try:
            vs.append(T(sorted(v)))
        except Exception:  # noqa: BLE001
            pass
        if v and all(isinstance(x, int) and not isinstance(x, bool) for x in v):
            vs.append(T(x + 1 for x in v))
            vs.append(T(list(v) + [r.randint(-5, 20)]))
        return vs
    return []


def variantes(lista_args, r, n=40):
    """entradas derivadas das entradas visíveis, mudando um argumento por vez"""
    vistos, out = set(), []
    base = list(lista_args)
    r.shuffle(base)
    for args in base:
        for i in range(len(args)):
            for nv in mutar_valor(args[i], r):
                a = list(args); a[i] = nv; t = tuple(a)
                k = repr(t)
                if k not in vistos:
                    vistos.add(k); out.append(t)
    r.shuffle(out)
    return out[:n * 2]


def teste_igual(entry, args, esperado_repr):
    return "assert __e15_eq(%s(*%r), %s)" % (entry, tuple(args), esperado_repr)


def saidas_canonicas(codigo, entry, lista_args, setup=""):
    """{repr(args): repr(saída)} da solução canônica, só para entradas que terminam sem erro com saída literal"""
    if not lista_args:
        return {}
    r = executar([codigo], ["%s(*%r)" % (entry, tuple(a)) for a in lista_args], setup, coletar=True)[0]
    return {repr(tuple(a)): rp for a, (ok, rp) in zip(lista_args, r) if ok}


# ------------------------------------------------------------------ contrato-ouro do HumanEval (extrator permissivo + confirmação)
_SEP = re.compile(r"^\s*(==>|==|=>|->|➞|→|should\s+return|should\s+be|returns?|is|gives?|=|:)\s*", re.I)


def _saida_apos(texto, j):
    """literal logo após o fim da chamada (mesma linha, depois de um separador) ou na próxima linha não vazia (doctest)"""
    resto = texto[j:]
    linha = resto.split("\n", 1)[0]
    m = _SEP.match(linha)
    cands = []
    if m and linha[m.end():].strip():
        cands.append(linha[m.end():])
    elif not linha.strip():
        prox = [l for l in resto.split("\n")[1:3]]
        if prox:
            cands.append(prox[0])
    for c in cands:
        c = c.strip().rstrip(".,;")
        for k in range(len(c), 0, -1):
            ok, v = _literal(c[:k].strip().rstrip(".,;"))
            if ok:
                return c[:k].strip().rstrip(".,;")
    return None


def candidatos_exemplos(doc, entry):
    """pares (args_src, saida_src) encontrados no texto (permissivo)"""
    out, i = [], 0
    while True:
        c = chamada(doc, entry, i)
        if not c:
            break
        k, j, args = c
        s = _saida_apos(doc, j)
        if s is not None:
            out.append((args.strip(), s))
        i = j
    return out


def docstring_he(p):
    pr = p["prompt"]
    k = pr.rfind("def " + p["entry_point"] + "(")
    return pr[k:] if k >= 0 else pr


def normalizar_par(args_src, out_src):
    ok1, a = args_tupla(args_src)
    ok2, o = _literal(out_src)
    if not (ok1 and ok2):
        return None
    return repr(a) + " => " + repr(o)


def contrato_ouro_he(p):
    """exemplos do docstring confirmados pela solução canônica: [(args_tupla_repr, saida_repr)]"""
    doc = docstring_he(p); entry = p["entry_point"]
    cands = candidatos_exemplos(doc, entry)
    if not cands:
        return []
    codigo = p["prompt"] + p["canonical_solution"]
    testes, pares = [], []
    for a, o in cands:
        ok1, at = args_tupla(a); ok2, ov = _literal(o)
        if ok1 and ok2:
            pares.append((at, repr(ov))); testes.append(teste_igual(entry, at, repr(ov)))
    if not testes:
        return []
    r = executar([codigo], testes)[0]
    vistos, ouro = set(), []
    for (at, ov), (ok, _) in zip(pares, r):
        k = repr(at) + " => " + ov
        if ok and k not in vistos:
            vistos.add(k); ouro.append((repr(at), ov))
    return ouro

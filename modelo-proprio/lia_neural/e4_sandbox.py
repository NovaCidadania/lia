"""E4: execução ISOLADA do código gerado pelo modelo (código livre: nunca roda no processo principal).
1. Lista branca de nós da AST (sem import, sem atributos privados, sem exec/eval/open, só chamadas a funções/métodos permitidos).
2. Subprocesso `python3 -I -S` com teto de memória (RLIMIT_AS), de CPU e limite determinístico de linhas executadas por chamada;
   builtins reduzidos. Saída = repr do resultado ou "erro:Tipo", no mesmo formato do oráculo (e4_tarefas.executar)."""
import ast, json, os, subprocess, sys

PERMITIDOS = {"Module", "FunctionDef", "arguments", "arg", "Return", "If", "For", "While", "Break", "Continue", "Pass", "Assign", "AugAssign", "Expr",
              "Raise", "Call", "Name", "Constant", "BinOp", "UnaryOp", "BoolOp", "Compare", "Subscript", "Slice", "List", "Tuple", "Dict", "ListComp",
              "comprehension", "IfExp", "Attribute", "Load", "Store", "Add", "Sub", "Mult", "FloorDiv", "Mod", "Div", "Pow", "USub", "UAdd", "Not",
              "And", "Or", "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn", "Is", "IsNot", "keyword"}
FUNCOES = {"len", "range", "min", "max", "abs", "sum", "int", "str", "list", "sorted", "enumerate", "bool", "ValueError", "dict", "tuple", "zip",
           "any", "all", "round", "reversed", "set"}
METODOS = {"get", "append", "startswith", "endswith", "count", "upper", "lower", "isupper", "islower", "isdigit", "isalpha", "split", "strip",
           "items", "keys", "values", "join", "index", "replace"}


def inseguro(src):
    """None se o código passa na lista branca; senão o motivo"""
    try:
        arv = ast.parse(src)
    except SyntaxError as e:
        return "sintaxe: %s" % e.msg
    for n in ast.walk(arv):
        t = type(n).__name__
        if t not in PERMITIDOS:
            return "construção não permitida: %s" % t
        if isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr not in METODOS):
            return "atributo não permitido: %s" % n.attr
        if isinstance(n, ast.Name) and n.id.startswith("__"):
            return "nome não permitido: %s" % n.id
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id not in FUNCOES and not _local(arv, n.func.id):
            return "chamada não permitida: %s" % n.func.id
    return None


def _local(arv, nome):
    return any(isinstance(n, ast.FunctionDef) and n.name == nome for n in ast.walk(arv))


RUNNER = r'''
import json, sys, resource, copy, builtins
resource.setrlimit(resource.RLIMIT_AS, (400 << 20, 400 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
pedido = json.loads(sys.stdin.read())
B = {k: getattr(builtins, k) for k in pedido["builtins"]}
class Passos(Exception):
    pass
def chamar(f, args):
    n = [0]
    def tr(fr, ev, arg):
        if ev == "line":
            n[0] += 1
            if n[0] > 20000:
                raise Passos()
            for v in fr.f_locals.values():
                if (type(v) is int and v.bit_length() > 4096) or (type(v) in (str, list) and len(v) > 20000):
                    raise Passos()
        return tr
    sys.settrace(tr)
    try:
        return repr(f(*copy.deepcopy(args)))
    except Passos:
        return "erro:Tempo"
    except BaseException as e:
        return "erro:%s" % type(e).__name__
    finally:
        sys.settrace(None)
out = []
for src in pedido["codigos"]:
    ns = {"__builtins__": B}
    try:
        exec(compile(src, "<proposta>", "exec"), ns)
        f = ns[pedido["nome"]]
    except BaseException as e:
        out.append({"carga": type(e).__name__}); continue
    out.append({"saidas": [chamar(f, a) for a in pedido["casos"]]})
print(json.dumps(out))
'''


def executar(codigos, nome, casos, timeout=30):
    """roda cada código (já aprovado por `inseguro`) nos casos; -> lista (por código) de listas de saídas, ou None se o código não carregou.
    Se o lote falha (estouro, tempo), roda um a um para isolar o culpado."""
    if not codigos:
        return []
    ped = json.dumps({"codigos": codigos, "nome": nome, "casos": casos, "builtins": sorted(FUNCOES)})
    try:
        p = subprocess.run([sys.executable, "-I", "-S", "-c", RUNNER], input=ped, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/bin:/bin"}, cwd="/")
        if p.returncode == 0:
            return [r.get("saidas") for r in json.loads(p.stdout)]
    except (subprocess.TimeoutExpired, ValueError):
        pass
    if len(codigos) == 1:
        return [["erro:Sandbox"] * len(casos)]
    return [executar([c], nome, casos, timeout)[0] for c in codigos]

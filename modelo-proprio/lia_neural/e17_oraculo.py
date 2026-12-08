"""E17: oráculo independente. Executa o CÓDIGO PYTHON traduzido (não o interpretador da DSL) em subprocesso `python -I` com limites
de memória/CPU/tempo e grupo de processos próprio (e16_runtime.rodar). Devolve repr de cada saída ou um erro."""
import ast, json, os, shutil, sys, tempfile

from . import e16_runtime as R

_RUNNER = r'''
import json, signal, sys
dados = json.load(open(sys.argv[1]))
class _T(Exception):
    pass
def _al(*a):
    raise _T()
signal.signal(signal.SIGALRM, _al)
out = []
for item in dados:
    ns = {}
    res = []
    try:
        exec(item["codigo"], ns)
        f = ns["f"]
    except BaseException as ex:
        out.append([["ERRO", "carga: " + type(ex).__name__]] * len(item["chamadas"])); continue
    for args in item["chamadas"]:
        try:
            signal.setitimer(signal.ITIMER_REAL, 1.0)
            v = f(*json.loads(json.dumps(args)))
            signal.setitimer(signal.ITIMER_REAL, 0)
            res.append(["OK", repr(v)])
        except _T:
            res.append(["ERRO", "tempo"])
        except BaseException as ex:
            signal.setitimer(signal.ITIMER_REAL, 0)
            res.append(["ERRO", type(ex).__name__])
    out.append(res)
sys.stdout.write("@@E17@@" + json.dumps(out))
'''


def executar_lote(itens, timeout=300):
    """itens: [{"codigo": src, "chamadas": [args, ...]}] -> [[("OK", repr) | ("ERRO", motivo)]]"""
    os.makedirs(R.RAIZ_WS, exist_ok=True)
    d = tempfile.mkdtemp(dir=R.RAIZ_WS, prefix="e17or-")
    try:
        rp, dj = os.path.join(d, "runner.py"), os.path.join(d, "in.json")
        open(rp, "w").write(_RUNNER)
        json.dump(itens, open(dj, "w"))
        r = R.rodar([sys.executable, "-I", rp, dj], d, timeout=timeout, mem_mb=1024, cpu_s=timeout)
        k = r["saida"].find("@@E17@@")
        if k < 0:
            raise RuntimeError("oráculo falhou: rc=%s %s" % (r["rc"], r["erro"][-300:]))
        return [[tuple(x) for x in l] for l in json.loads(r["saida"][k + 7:])]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def igual(repr_a, repr_b):
    """igualdade de valores (dicionários sem ordem), via literal_eval dos repr"""
    try:
        return ast.literal_eval(repr_a) == ast.literal_eval(repr_b) and type(ast.literal_eval(repr_a)) is type(ast.literal_eval(repr_b))
    except Exception:  # noqa: BLE001
        return repr_a == repr_b

"""E11: execução isolada de candidatos E de critérios executáveis (docs/avaliacao/E11.md §3).

Igual em espírito ao e4_sandbox (subprocesso `python3 -I -S`, RLIMIT_AS/CPU, limite de linhas por chamada, builtins reduzidos), mas cada
caso devolve a saída do candidato e o valor de cada critério `criterio(f, a, r)` (f = o candidato, a = argumentos, r = resultado).
Critério que levanta exceção, estoura passos ou não devolve exatamente True conta como violado. Todo código executado aqui é gerado pelo
próprio gerador/runtime (edições tipadas sobre a referência); mesmo assim passa pela lista branca do e4_sandbox."""
import json, subprocess, sys

from . import e4_sandbox as SB

RUNNER = r'''
import json, sys, resource, copy, builtins
resource.setrlimit(resource.RLIMIT_AS, (400 << 20, 400 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
pedido = json.loads(sys.stdin.read())
B = {k: getattr(builtins, k) for k in pedido["builtins"]}
class Passos(Exception):
    pass
def rastreado(g, args):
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
        return True, g(*copy.deepcopy(args))
    except Passos:
        return False, "erro:Tempo"
    except BaseException as e:
        return False, "erro:%s" % type(e).__name__
    finally:
        sys.settrace(None)
crits = []
for c in pedido["criterios"]:
    ns = {"__builtins__": B}
    exec(compile(c, "<criterio>", "exec"), ns)
    crits.append(ns["criterio"])
out = []
for src in pedido["codigos"]:
    ns = {"__builtins__": B}
    try:
        exec(compile(src, "<candidato>", "exec"), ns)
        f = ns[pedido["nome"]]
    except BaseException as e:
        out.append({"carga": type(e).__name__}); continue
    def fs(*a):
        ok, r = rastreado(f, a)
        if not ok:
            raise ValueError(r)
        return r
    saidas, viol = [], []
    for a in pedido["casos"]:
        ok, r = rastreado(f, a)
        saidas.append(repr(r) if ok else r)
        v = 0
        for j, c in enumerate(crits):
            if not ok:
                v |= 1 << j; continue
            okc, rc = rastreado(c, [fs, copy.deepcopy(a), copy.deepcopy(r)])
            if not (okc and rc is True):
                v |= 1 << j
        viol.append(v)
    out.append({"saidas": saidas, "violacoes": viol})
print(json.dumps(out))
'''


def executar(codigos, nome, casos, criterios=(), timeout=120, lote=60):
    """-> por código: {"saidas": [repr|erro:X], "violacoes": [bitmask de critérios violados por caso]} ou None (não carregou/inseguro)."""
    out = []
    for i in range(0, len(codigos), lote):
        out += _executar(codigos[i:i + lote], nome, casos, list(criterios), timeout)
    return out


def _executar(codigos, nome, casos, criterios, timeout):
    if not codigos:
        return []
    seguros = [c for c in codigos if SB.inseguro(c) is None]
    for c in criterios:
        motivo = SB.inseguro(c.replace("f(", "criterio("))
        if motivo is not None:
            raise ValueError("critério fora da lista branca: %s" % motivo)
    ped = json.dumps({"codigos": seguros, "nome": nome, "casos": casos, "criterios": criterios, "builtins": sorted(SB.FUNCOES)})
    res = None
    try:
        p = subprocess.run([sys.executable, "-I", "-S", "-c", RUNNER], input=ped, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/bin:/bin"}, cwd="/")
        if p.returncode == 0:
            res = json.loads(p.stdout)
    except (subprocess.TimeoutExpired, ValueError):
        res = None
    if res is None:
        if len(seguros) <= 1:
            res = [{"saidas": ["erro:Sandbox"] * len(casos), "violacoes": [(1 << len(criterios)) - 1] * len(casos)}] * len(seguros)
        else:
            res = [_executar([c], nome, casos, criterios, timeout)[0] for c in seguros]
    m = dict(zip(seguros, res))
    return [m.get(c) if c in m and m[c] and "saidas" in m[c] else None for c in codigos]

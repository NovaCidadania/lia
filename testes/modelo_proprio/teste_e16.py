#!/usr/bin/env python3
"""Testes do E16: runtime de patch (workspace confinado, op tipada -> diff -> git apply, etapas separadas, limites de processo sem
órfãos, trilha com o diff antes da aplicação, orçamento, o modelo não conclui), conversão saída->op, partições sem o teste fechado do
E15, linhas de base e bootstrap pareado.
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e16.py"""
import json, os, subprocess, sys, tempfile, time, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e16_runtime as R, e16_tarefas as T, e16_cli as C  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


R.RAIZ_WS = tempfile.mkdtemp(prefix="teste-e16-")

# ------------------------------------------------------------------ workspace confinado
ws = R.Workspace({"solucao.py": "def f(x):\n    return x - 1\n", "sub/a.txt": "a\n"}, "t")
for rel in ("../fora.py", "/etc/passwd", "sub/../../x", ".git/config", "", "a\\b"):
    try:
        ws.caminho(rel); checar(False, "caminho %r recusado" % rel)
    except R.ForaDoWorkspace:
        checar(True, "caminho %r recusado" % rel)
os.symlink("/etc", os.path.join(ws.raiz, "lnk"))
try:
    ws.caminho("lnk/passwd"); checar(False, "link para fora recusado")
except R.ForaDoWorkspace:
    checar(True, "link para fora recusado")
checar(ws.arvore() == ["solucao.py", "sub/a.txt"], "árvore lista só arquivos do workspace (sem .git, sem seguir link)", ws.arvore())

# ------------------------------------------------------------------ op -> diff -> aplicar
op = {"arquivo": "solucao.py", "ini": 2, "fim": 2, "antigo": "    return x - 1\n", "novo": "    return x + 1\n"}
d, m = R.diff_de(ws, op)
checar(m is None and "-    return x - 1" in d and "+    return x + 1" in d and d.startswith("--- a/solucao.py"), "op tipada vira unified diff", d)
checar(R.diff_de(ws, dict(op, antigo="    return y\n"))[1] == "contexto_nao_confere", "contexto divergente: sem patch aproximado")
checar(R.diff_de(ws, dict(op, arquivo="../x.py"))[1] == "fora_do_workspace", "op fora do workspace recusada")
checar(R.diff_de(ws, dict(op, novo=op["antigo"]))[1] == "patch_vazio", "patch vazio recusado")
checar(R.diff_de(ws, dict(op, ini=5, fim=5))[1] == "intervalo_invalido", "intervalo inválido recusado")
checar(R.diff_de(ws, {"arquivo": "solucao.py", "ini": 1})[1] == "op_malformada", "op malformada recusada")
ok, _ = R.aplicar(ws, d)
checar(ok and ws.ler("solucao.py") == "def f(x):\n    return x + 1\n", "git apply aplica o diff")
ok2, _ = R.aplicar(ws, d)
checar(not ok2, "o mesmo diff não aplica duas vezes (git apply --check)")
ws.reverter()
checar(ws.ler("solucao.py") == "def f(x):\n    return x - 1\n", "reverter volta à base")

# ------------------------------------------------------------------ compilar / testar / limites
open(os.path.join(ws.raiz, "solucao.py"), "w").write("def f(x)\n  return 1\n")
checar(not R.compilar(ws, "solucao.py")[0], "erro de sintaxe detectado na compilação")
ws.reverter()
res, _ = R.testar(ws, "solucao.py", ["assert f(3) == 2", "assert f(3) == 4"])
checar([o for o, _ in res] == [True, False], "testes por instrução", res)
open(os.path.join(ws.raiz, "solucao.py"), "w").write("def f(x):\n    while True: pass\n")
t0 = time.time(); res, _ = R.testar(ws, "solucao.py", ["assert f(1) == 0"])
checar(res[0] == (False, "tempo esgotado") and time.time() - t0 < 15, "laço infinito: alarme por teste", res)
open(os.path.join(ws.raiz, "solucao.py"), "w").write("x = bytearray(3 << 30)\n")
res, _ = R.testar(ws, "solucao.py", ["assert True"])
checar(not res[0][0] and "MemoryError" in res[0][1], "limite de memória do teste", res)
ws.reverter()
marca = "e16orfao%d" % os.getpid()
r = R.rodar(["/bin/sh", "-c", "sleep 300 & sleep 300 # %s" % marca], ws.raiz, timeout=1, mem_mb=0)
time.sleep(0.3)
vivos = subprocess.run(["pgrep", "-f", "sleep 300 # %s" % marca], capture_output=True, text=True).stdout.split()
checar(r["tempo_esgotado"] and not vivos, "tempo esgotado mata o grupo inteiro (sem órfãos)", vivos)
r = R.rodar([sys.executable, "-c", "import sys; sys.stdout.write('x' * (3 << 20))"], ws.raiz, timeout=20)
checar(len(r["saida"]) == R.LIMITE_SAIDA, "saída lida limitada", len(r["saida"]))
ws.remover()
checar(not os.path.exists(ws.raiz), "workspace removido")

# ------------------------------------------------------------------ episódio
tarefa = {"id": "t1", "trilha": "B", "arquivos": {"solucao.py": T.stub("dobro")}, "alvo": "solucao.py", "regiao": [1, 2], "entry": "dobro",
          "pedido": "dobro", "visiveis": ["assert dobro(2) == 4"], "independentes": ["assert dobro(5) == 10", "assert dobro(-1) == -2"],
          "setup": "", "base_independentes": None}
certo = T.op_stub(tarefa, "def dobro(x):\n    return 2 * x\n")
so_vis = T.op_stub(tarefa, "def dobro(x):\n    return 4\n")
quebrado = T.op_stub(tarefa, "def dobro(x)\n    return 2 * x\n")
errado = T.op_stub(tarefa, "def dobro(x):\n    return x\n")
tr = R.Trilha()
m = R.episodio(tarefa, lambda t, w, fb: [quebrado, so_vis], trilha=tr)
checar(m["visiveis_ok"] and not m["verificada"] and m.get("visiveis_ok_independente_falha"), "passa nos visíveis e falha nos independentes: não verificada", m)
checar(m["execucoes"] == 2 and m["compilou"] == 1, "compilação falha conta execução; compila e testa", m)
evs = [e["ev"] for e in tr.eventos]
checar(evs.index("proposta") < evs.index("aplicar"), "diff registrado na trilha antes de aplicar", evs)
checar(any(e["ev"] == "proposta" and e["diff"] for e in tr.eventos), "trilha guarda o diff")
fbs = []
m = R.episodio(tarefa, lambda t, w, fb: (fbs.append(dict(fb)), [quebrado, errado, certo])[1])
checar(m["verificada"] and m["execucoes"] == 3, "feedback realimenta e a correta é verificada", m)
checar(fbs[1]["erro"].startswith("não compila") and fbs[2]["erro"].startswith("AssertionError"), "feedback vem da execução real", fbs)
m = R.episodio(tarefa, lambda t, w, fb: [T.op_stub(tarefa, "def dobro(x):\n    return %d\n" % i) for i in range(30)], orcamento=4)
checar(m["execucoes"] == 4 and not m["visiveis_ok"], "orçamento de execuções respeitado", m)
m = R.episodio(tarefa, lambda t, w, fb: [{"terminei": True}])
checar(not m["verificada"] and m["execucoes"] == 0, "o modelo dizer que terminou não conclui nada", m)
m = R.episodio(tarefa, lambda t, w, fb: [dict(certo, antigo="x\n")])
checar(not m["verificada"] and m["motivos_rejeicao"].get("contexto_nao_confere") == 1, "op com contexto errado não aplica", m)

# ------------------------------------------------------------------ saída -> op
from lia_neural import e16_modelo as M  # noqa: E402
ta = {"trilha": "A", "arquivos": {"solucao.py": "def f(x):\n    return x - 1\n"}}
o = M.saida_para_op(ta, "@@ 2\n    return x + 1\n")
checar(o == {"arquivo": "solucao.py", "ini": 2, "fim": 2, "antigo": "    return x - 1\n", "novo": "    return x + 1\n"}, "saída A -> op de linha", o)
checar(R.validar_op(M.saida_para_op(ta, "lixo")) is not None, "saída A sem cabeçalho -> op inválida")
checar(R.validar_op(M.saida_para_op(ta, "@@ 9\nx")) is None and M.saida_para_op(ta, "@@ 9\nx")["antigo"] == "", "linha fora do arquivo -> não confere")
checar(M.saida_para_op(tarefa, "def dobro(x):\n    return 2*x")["ini"] == 1, "saída B substitui o stub")
ctx = M.texto_contexto(dict(tarefa, trilha="B"), {"tentativa": certo, "erro": "AssertionError: x", "falhas": 1, "n": 1})
checar("AssertionError" in ctx and "1/1" in ctx and "dobro(5)" not in ctx, "contexto: traz o feedback; independentes nunca", ctx)
fb0 = M.feedback_base(dict(tarefa, trilha="B"))
checar(fb0 == {"tentativa": None, "erro": "NotImplementedError: ", "falhas": 1, "n": 1}, "estado inicial do treino = o que o runtime mostra (B)", fb0)
_r0, _ = (lambda w: (R.testar(w, "solucao.py", tarefa["visiveis"]), w.remover()))(R.Workspace(tarefa["arquivos"], "fb"))
checar(_r0[0][0][1] == fb0["erro"], "mensagem do stub igual à do runtime", _r0)

class _Falso:
    def __init__(s):
        s.vistos = []
        import types
        s.bpe = types.SimpleNamespace(n_vocab=10)
    def gerar_lote(s, ids, temps, maxn, **k):
        s.vistos.append(list(ids)); return []
import lia_neural.e16_modelo as _M  # noqa: E402
_orig = _M.ids_entrada
_M.ids_entrada = lambda txt, bpe: [hash(txt) % 1000]
fm = _Falso(); pf = M.propositor_modelo(fm, sem_feedback=True)
pf(tarefa, None, {"tentativa": None, "erro": "a", "falhas": 1, "n": 1}); pf(tarefa, None, {"tentativa": certo, "erro": "b", "falhas": 1, "n": 1})
checar(fm.vistos[0] == fm.vistos[1], "ablação sem_feedback: o modelo vê sempre o estado inicial")
fm = _Falso(); pf = M.propositor_modelo(fm)
pf(tarefa, None, {"tentativa": None, "erro": "a", "falhas": 1, "n": 1}); pf(tarefa, None, {"tentativa": certo, "erro": "b", "falhas": 1, "n": 1})
checar(fm.vistos[0] != fm.vistos[1], "completo: o modelo vê o resultado da última tentativa")
_M.ids_entrada = _orig

# ------------------------------------------------------------------ partições e proibições
checar(T.FAIXAS_B == {"treino": (601, 974), "validacao": (511, 600)}, "trilha B não usa MBPP 1–510 (teste fechado do E15)")
fonte = open(T.__file__).read() + open(C.__file__).read() + open(R.__file__).read() + open(M.__file__).read()
linhas_open = [l for l in fonte.split("\n") if "open(" in l or "_sha(" in l]
checar(not any("tarefas_teste" in l or "PROIBIDO" in l for l in linhas_open) and fonte.count("PROIBIDO") == 1, "nenhum código abre ou calcula hash do teste fechado do E15")
checar("carregar_humaneval" not in open(T.__file__).read(), "HumanEval não entra no E16")
p = os.path.join(R.RAIZ_WS, "x.json")
C._gravar_novo(p, {"a": 1})
try:
    C._gravar_novo(p, {"a": 2}); checar(False, "artefato existente não é sobrescrito")
except SystemExit:
    checar(json.load(open(p)) == {"a": 1}, "artefato existente não é sobrescrito")

# ------------------------------------------------------------------ linhas de base e bootstrap
treino = [{"pedido": "double a number", "entry": "dup", "referencia": "def dup(n):\n    return n * 2\n"},
          {"pedido": "reverse a string", "entry": "rev", "referencia": "def rev(s):\n    return s[::-1]\n"}]
t2 = dict(tarefa, id="t2", pedido="Write a function to double a number.")
pr = T.propositor_recuperacao(treino)(t2, None, None)
checar("def dobro(n)" in pr[0]["novo"] and R.episodio(t2, T.propositor_recuperacao(treino))["verificada"], "recuperação renomeia e resolve", pr[0])
d = "def f(x):\n    return x - 1\n"
from lia_neural import e15_lexer as X  # noqa: E402
ta2 = {"id": "a", "trilha": "A", "arquivos": {"solucao.py": d}, "alvo": "solucao.py", "visiveis": ["assert f(1) == 2"],
       "independentes": ["assert f(5) == 6"], "setup": "", "base_independentes": [False],
       "e15_candidatos": [{"chave": X.chave(c), **c} for c in X.edicoes(d, "py")]}
m = R.episodio(ta2, T.propositor_catalogo())
checar(m["verificada"], "catálogo (linha de base) resolve reparo de um token", m)
a_res = [{"id": str(i), "cluster": str(i // 2), "verificada": i % 2 == 0} for i in range(20)]
b_res = [{"id": str(i), "cluster": str(i // 2), "verificada": False} for i in range(20)]
bs = C.bootstrap_pareado(a_res, b_res, n=2000)
checar(bs["dif_pp"] == 50.0 and bs["ic95"][0] == 50.0 and bs["clusters"] == 10, "bootstrap pareado por cluster", bs)

import shutil  # noqa: E402
shutil.rmtree(R.RAIZ_WS, ignore_errors=True)
print("\n%d/%d ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

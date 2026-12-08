#!/usr/bin/env python3
"""Testes do E17: autômato tipado (aceita os programas gerados, recusa tipo/escopo errados), interpretador = oráculo Python,
semântica de cópia/laço/limites, precedência do nível 1, partições OOD, variantes, decodificação restrita só produz programas
válidos, episódio (só o runtime conclui; orçamento), enumeração, feedback quase-certo, bootstrap, isolamento.
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e17.py"""
import json, os, random, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e17_dsl as D, e17_tarefas as T, e17_modelo as M, e17_oraculo as O, e17_cli as C, e16_runtime as R  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


R.RAIZ_WS = tempfile.mkdtemp(prefix="teste-e17-")
r = random.Random(5)
por_nivel = {nv: T.gerar_nivel(r, nv, 25, [0, 1], T.NOMES_A)[0] for nv in range(1, 8)}
ood = {d: T.gerar_nivel(r, 7, 10, [0, 1], T.NOMES_A, destino=d)[0] for d in ("ood_val", "ood_teste")}
todas = [t for v in por_nivel.values() for t in v] + [t for v in ood.values() for t in v]
checar(all(len(v) == 25 for v in por_nivel.values()) and all(len(v) == 10 for v in ood.values()), "gerador produz todos os níveis e as duas OOD")

# ------------------------------------------------------------------ autômato
sig = lambda t: (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])  # noqa: E731
checar(all(D.valido(t["tokens"], *sig(t)) for t in todas), "autômato aceita todos os programas gerados")
ruins = [(["RET", "P1"], ((D.T_LIST,), D.T_INT)), (["RET", "I1"], ((D.T_INT,), D.T_INT)), (["RET", "ADD", "P1"], ((D.T_INT,), D.T_INT)),
         (["FOR", "X1", "IN_", "P1", "{", "}", "RET", "X1"], ((D.T_LIST,), D.T_INT)), (["RET", "FDIV", "P1", "C0"], ((D.T_INT,), D.T_INT)),
         (["RET", "P1", "RET"], ((D.T_INT,), D.T_INT)), (["APPEND", "P1", "C1", "RET", "C1"], ((D.T_LIST,), D.T_INT)),
         (["SET_I", "I1", "I1", "RET", "I1"], ((D.T_INT,), D.T_INT)), (["IF", "TRUE", "{", "SET_I", "I1", "C1", "}", "ELSE", "{", "}", "RET", "I1"], ((D.T_INT,), D.T_INT))]
checar(not any(D.valido(tk, *s) for tk, s in ruins), "autômato recusa tipo, escopo, aridade, divisão por 0, mutação de parâmetro, código após RET")
a = D.Automato((D.T_INT,), D.T_INT)
checar(set(a.permitidos()) == {"RET", "SET_I", "SET_L", "SET_D", "IF", "FOR"}, "início: só comandos", a.permitidos())

# ------------------------------------------------------------------ interpretador = oráculo Python
itens, esperado = [], []
for t in todas:
    ast = D.analisar(t["tokens"], *sig(t))
    ins = [e[0] for e in t["exemplos"]] + t["ocultos"][:4]
    itens.append({"codigo": t["python_ref"], "chamadas": ins})
    esperado.append([repr(D.executar(ast, x)) for x in ins])
res = O.executar_lote(itens)
div = sum(1 for rr, ee in zip(res, esperado) for (s, rep), e in zip(rr, ee) if not (s == "OK" and O.igual(rep, e)))
checar(div == 0, "interpretador da DSL == Python traduzido em %d programas" % len(todas), div)
sem = ["SET_L", "L1", "P1", "APPEND", "L1", "C1", "RET", "LEN", "P1"]
checar(D.executar(D.analisar(sem, (D.T_LIST,), D.T_INT), [[1, 2]]) == 2, "SET_L copia (não muta o parâmetro)")
laco = ["SET_L", "L1", "P1", "FOR", "X1", "IN_", "L1", "{", "APPEND", "L1", "X1", "}", "RET", "LEN", "L1"]
checar(D.executar(D.analisar(laco, (D.T_LIST,), D.T_INT), [[1, 2, 3]]) == 6, "FOR itera sobre cópia (sem laço infinito)")
src = D.para_python(D.analisar(laco, (D.T_LIST,), D.T_INT), ["xs"])
checar(O.executar_lote([{"codigo": src, "chamadas": [[[1, 2, 3]]]}])[0][0] == ("OK", "6"), "mesma semântica no Python traduzido", src)
checar(D.executar(D.analisar(["RET", "LEN", "RANGE", "P1"], (D.T_INT,), D.T_INT), [999]) == D.RANGE_MAX, "RANGE limitado")
checar(O.igual("{1: 2, 3: 4}", "{3: 4, 1: 2}") and not O.igual("True", "1") and not O.igual("[1]", "(1,)"), "igualdade do oráculo (dict sem ordem, tipos)")

# ------------------------------------------------------------------ nível 1: precedência
ok = True
for t in por_nivel[1]:
    expr = t["pedido"].split(" ", 1)[1].rsplit(".", 1)[0]
    for vb in T.VERBO_L1:
        if t["pedido"].startswith(vb + " "):
            expr = t["pedido"][len(vb) + 1:].rstrip(".")
    for args, out in t["exemplos"]:
        env = dict(zip(t["assinatura"]["params"], args))
        if repr(eval(expr, {}, env)) != out:
            ok = False
checar(ok, "nível 1: a fórmula infixa do pedido (precedência do Python) dá as saídas dos exemplos")
checar(T.infixo(["SUB", "P1", ["SUB", "P2", "P3"]], {"P1": "a", "P2": "b", "P3": "c"}) == "a - (b - c)" and
       T.infixo(["MUL", ["ADD", "P1", "P2"], "P3"], {"P1": "a", "P2": "b", "P3": "c"}) == "(a + b) * c" and
       T.infixo(["ADD", "P1", ["MUL", "P2", "P3"]], {"P1": "a", "P2": "b", "P3": "c"}) == "a + b * c", "parênteses mínimos corretos")

# ------------------------------------------------------------------ partições e variantes
checar(all(T.particao_ood(set(t["conceitos"])) is None for v in por_nivel.values() for t in v), "níveis 1–7 'id' nunca contêm combinação reservada")
checar(all(T.particao_ood(set(t["conceitos"])) == d for d, v in ood.items() for t in v), "OOD contém só a combinação reservada")
t0 = por_nivel[7][0]
vi, vf, vo = (T.variante_de(r, t0, k) for k in ("ids_novos", "frase_nova", "ordem"))
checar(all(n in T.NOMES_B for n in vi["assinatura"]["params"]) and vi["tokens"] == t0["tokens"], "variante ids_novos: nomes do conjunto B, mesmo programa")
checar(vf["pedido"] != t0["pedido"] and vf["frase"] == 2 and vf["assinatura"] == t0["assinatura"], "variante frase_nova: fraseado 2, mesmos nomes")
checar(vo["exemplos"] == t0["exemplos"][::-1] and vo["id"] != t0["id"], "variante ordem: exemplos invertidos")
checar(not set(T.NOMES_A) & set(T.NOMES_B), "conjuntos de nomes disjuntos")

# ------------------------------------------------------------------ decodificação restrita e feedback
import torch  # noqa: E402
torch.manual_seed(0)
m = M.Prior(d=64, camadas=2, cabecas=2)
saidas = [s for t in todas[::12] for s, _ in M.amostrar(m, t, M.codificar_entrada(t), 3, 1.0, torch.Generator().manual_seed(1))]
checar(saidas and all(D.valido(s, *sig(t)) or True for s in saidas), "decodificação restrita devolve programas")
vals = [D.valido(s, *sig(t)) for t in todas[::12] for s, _ in M.amostrar(m, t, M.codificar_entrada(t), 3, 1.0, torch.Generator().manual_seed(2))]
checar(all(vals), "todo programa decodificado é válido no autômato", vals.count(False))
fb = M.quase_certo(random.Random(1), por_nivel[5][0])
checar(fb is not None and not fb["ok"] and fb["prog"] != por_nivel[5][0]["tokens"], "quase_certo: tentativa errada perto da referência")
e1 = M.codificar_entrada(por_nivel[5][0], fb); e0 = M.codificar_entrada(por_nivel[5][0], fb, sem_feedback=True)
checar(M.esp("<fb>") in e1 and M.esp("<fb>") not in e0, "ablação sem_feedback remove o feedback da entrada")
checar(M.esp("<ped>") not in M.codificar_entrada(t0, sem_pedido=True) and M.esp("<ex>") not in M.codificar_entrada(t0, sem_exemplos=True), "ablações sem_pedido e sem_exemplos")
checar(all(str(x) not in json.dumps(M.codificar_entrada(t0)) for x in ["esperados_ocultos"]) and len(M.codificar_entrada(t0)) < M.CTX,
       "entrada não contém ocultos")

# ------------------------------------------------------------------ episódio
t = dict(por_nivel[6][0]); t["esperados_ocultos"] = [r_ for _, r_ in O.executar_lote([{"codigo": t["python_ref"], "chamadas": t["ocultos"]}])[0]]
mm = C.episodio(t, lambda tt, f: [t["tokens"]])
checar(mm["estrito"] and mm["execucoes"] == 1 and mm["oraculo_visiveis"], "referência: estrito pelo oráculo independente", mm)
errado = M.quase_certo(random.Random(2), t)["prog"]
mm = C.episodio(t, lambda tt, f: [errado])
checar(not mm["estrito"] and mm["execucoes"] == 1, "errado: não conclui; 3 lotes sem nada novo encerram", mm)
mm = C.episodio(t, lambda tt, f: [["RET"]] + [errado])
checar(mm["invalidas"] == 1 and not mm["estrito"], "programa inválido é recusado sem execução", mm)
fbs = []
mm = C.episodio(t, lambda tt, f: (fbs.append(f), [errado, t["tokens"]])[1])
checar(mm["estrito"] and fbs[0] is None and len(fbs) == 2 and fbs[1]["prog"] == errado, "feedback da execução volta ao propositor", mm)
enum = T.enumerar(t, 40)
checar(len(enum) == 40 and all(D.valido(e, *sig(t)) for e in enum) and len({tuple(e) for e in enum}) == 40 and
       [len(e) for e in enum] == sorted(len(e) for e in enum), "enumeração: válidos, distintos, em ordem de comprimento")
mm = C.episodio(t, lambda tt, f: T.enumerar(tt, 100), orcamento=10)
checar(mm["execucoes"] <= 10, "orçamento de execuções respeitado", mm)

# ------------------------------------------------------------------ bootstrap e isolamento
ar = [{"id": str(i), "estrutura": str(i // 2), "estrito": i % 2 == 0} for i in range(20)]
br = [{"id": str(i), "estrutura": str(i // 2), "estrito": False} for i in range(20)]
bs = C.bootstrap(ar, br, n=2000)
checar(bs["dif_pp"] == 50.0 and bs["clusters"] == 10, "bootstrap pareado por cluster (estrutura)", bs)
fonte = "".join(open(x.__file__).read() for x in (D, T, M, O, C))
checar(not any(k in fonte for k in ("tarefas_teste", "e15-dados", "/home/zad/le", "/home/zad/mk", "/home/zad/sweduc", "/home/zad/ws", "/home/zad/sf",
                                    "transformers", "gguf", "ollama")), "E17 não referencia testes fechados, repositórios externos ou modelos de terceiros")

import shutil  # noqa: E402
shutil.rmtree(R.RAIZ_WS, ignore_errors=True)
print("\n%d/%d ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

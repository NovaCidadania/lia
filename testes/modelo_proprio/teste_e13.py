#!/usr/bin/env python3
"""Testes do E13 (gerador Python/JavaScript, testes que reprovam D e passam na verdade, partições por família, runtime híbrido que só
o runtime conclui, rótulos por execução sem verdade, pares simétricos, codificação sem esperados não revelados, ablações, rede, portão).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e13.py"""
import collections, copy, os, random, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e13_tarefas as T, e13_ambiente as E, e13_cli as C, e13_modelo as MO  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


def grupos(part, n, semente=5):
    r = random.Random(semente)
    fams = T.particao_familias(part)
    out, i = [], 0
    while len(out) < n:
        ms, _ = T.gerar_grupo(r, part, r.choice(fams), "tst|%s|%d" % (part, i))
        i += 1
        if ms and all(E.viavel(w)[0] for w in ms):
            out.append(ms)
    return out


# ------------------------------------------------------------------ partições
fs = {p: set(T.particao_familias(p)) for p in T.PARTICOES}
checar(fs["treino"] == fs["dev_ind"] == fs["teste_ind"], "dev_ind e teste_ind usam as famílias do treino")
checar(not fs["validacao"] & fs["treino"], "famílias de validação fora do treino")
checar(not fs["dev_ood"] & (fs["treino"] | fs["validacao"]), "dev_ood fora de treino e validação")
checar(not fs["teste_ood"] & (fs["treino"] | fs["validacao"] | fs["dev_ood"]), "teste_ood fora de treino, validação e dev_ood")
checar(all(f.split("|")[0] in T.AGGS_CONHECIDOS for f in fs["treino"]), "treino só com agregações conhecidas")
checar(not any(f.startswith("menor|") or f.startswith("distancia|") for f in fs["treino"] | fs["validacao"]), "menor/distancia nunca no treino")

# ------------------------------------------------------------------ execução Python == JavaScript
r = random.Random(1)
X = T.entradas("eq", 60)
difs = 0
for fam in sorted(T.familias())[::7]:
    nm = {k: v[0] for k, v in T.NOMES.items()}
    ep, sp = T.esqueleto(fam, "py", nm, "foreach")
    ej, sj = T.esqueleto(fam, "js", nm, "indice")
    if len(sp) != len(sj):
        difs += 1; continue
    vals = tuple(s["gerador"](r) for s in sp)
    op = T.executar([T.render(ep, sp, vals, "py")], "f", "py", X)[0]
    oj = T.executar([T.render(ej, sj, vals, "js")], "f", "js", X)[0]
    difs += op != oj
checar(difs == 0, "mesma família e valores dão as mesmas saídas em Python e JavaScript (node)", difs)
checar("===" in T.render(*T.esqueleto("soma|par|id", "js", {k: v[0] for k, v in T.NOMES.items()}, "foreach"), (0, 0, "+"), "js"), "JS usa ===")

# ------------------------------------------------------------------ gerador
G = grupos("treino", 14) + grupos("dev_ood", 6)
ws = [w for g in G for w in g]
checar({w["linguagem"] for w in ws} == {"py", "js"}, "há mundos nas duas linguagens")
viol = C._auditar_lote(ws)
checar(sum(v for k, v in viol.items() if k != "mundos") == 0, "auditoria independente (python -I / node) sem violações", dict(viol))
checar(all(len(w["testes"]) == T.N_TESTES for w in ws), "6 testes por mundo")
for w in ws:
    txt = w["pedido"]["texto"]
    if any(op in txt for op in ("max(", "min(", "Math.", "<=", ">=", "===")):
        checar(False, "pedido não nomeia operador", txt); break
else:
    checar(True, "pedido não nomeia operador nem constante de código")
pares = [g for g in G if len(g) == 2]
checar(all(g[0]["esperados_testes"] != g[1]["esperados_testes"] for g in pares if g[0]["classe"] == "ambigua"), "mundos ambíguos diferem em algum esperado")
checar(all(T.visao_runtime(g[0])["pedido"] == T.visao_runtime(g[1])["pedido"] and g[0]["fonte_d"] == g[1]["fonte_d"] for g in pares), "par: mesmo pedido e D")
ref = [w["verdade_e_referencia"] for g in pares for w in g[:1]]
checar(True in ref or len(ref) < 3, "ordem dos mundos sorteada (referência nem sempre primeiro)", ref)

# ------------------------------------------------------------------ runtime
w = ws[0]
try:
    E.Mundo(w); checar(False, "runtime recusa tarefa com rótulos do avaliador")
except AssertionError:
    checar(True, "runtime recusa tarefa com rótulos do avaliador")
mu = E.Mundo(T.visao_runtime(w))
e0 = E.estado_inicial(mu)
checar(E.validar_estado(e0) and e0["decisao"] is None, "estado inicial selado e aberto")
falhou = [i for i in mu.cands if not mu.passa_conhecido(i, [])]
e1 = E.passo(mu, e0, ("executar", falhou[0]))
checar(e1["decisao"] is None and e1["aprovado"] is None, "executar candidato que falha não conclui")
try:
    E.passo(mu, e1, ("executar", falhou[0])); checar(False, "reexecutar é inválido")
except AssertionError:
    checar(True, "reexecutar é inválido")
fins = [E.episodio(E.Mundo(T.visao_runtime(x)), E.politica_aleatoria(3)) for x in ws]
checar(all(f["decisao"] in ("verificada", "pedir_contexto", "orcamento") for f in fins), "só o runtime conclui (verificada/pedir/orçamento)")
checar(all(len(f["historico"]) <= E.ORCAMENTO for f in fins), "orçamento de 8 ações respeitado")
ok = [E.medir(x, m, E.episodio(m, E.politica_exaustiva))["sucesso_estrito"] for x in ws for m in [E.Mundo(T.visao_runtime(x))]]
checar(all(ok), "teto exaustivo resolve todos os mundos gerados")
for nm, pol in (("ordem", E.politica_ordem), ("busca", E.politica_busca_verificada), ("freq", E.politica_frequencia({}))):
    fc = sum(E.medir(x, m, E.episodio(m, pol))["falso_concluido"] for x in ws for m in [E.Mundo(T.visao_runtime(x))])
    checar(fc == 0, "sem falso concluído: " + nm, fc)

# ------------------------------------------------------------------ rótulos por execução não dependem da verdade
mesmo = True
for x in ws[:10]:
    m1 = E.Mundo(T.visao_runtime(x))
    e = E.estado_inicial(m1)
    p1 = E.positivos(m1, e)
    x2 = copy.deepcopy(x); x2["verdade"] = list(x2["valores_d"]); x2["plano_ouro"] = {}; x2["ocultos"] = []
    m2 = E.Mundo(T.visao_runtime(x2))
    mesmo &= E.positivos(m2, E.estado_inicial(m2)) == p1
checar(mesmo, "positivos idênticos quando rótulos do avaliador mudam")
# esperado de teste NÃO revelado não muda positivos no estado inicial
x = ws[1]; m1 = E.Mundo(T.visao_runtime(x)); x2 = copy.deepcopy(T.visao_runtime(x)); x2["esperados_testes"] = [999] * len(x2["esperados_testes"])
m2 = E.Mundo(x2)
checar(E.positivos(m1, E.estado_inicial(m1)) == E.positivos(m2, E.estado_inicial(m2)), "positivos no início independem de esperados não revelados")

# ------------------------------------------------------------------ pares
amb = [g for g in pares if g[0]["classe"] == "ambigua"]
np_, dif_pos, iguais_sf = 0, 0, 0
for g in amb:
    mus = [E.Mundo(T.visao_runtime(x)) for x in g]
    p = E.estado_par(mus)
    if p is None:
        continue
    np_ += 1
    va, vb = E.visao(mus[0], p[0]), E.visao(mus[1], p[1])
    iguais_sf += E.mascarar_feedback(va) == E.mascarar_feedback(vb) and va != vb
    dif_pos += set(E.positivos(mus[0], p[0])) != set(E.positivos(mus[1], p[1]))
checar(np_ > 0 and iguais_sf == np_, "estado de par: visões diferem só no feedback", (np_, iguais_sf))
checar(dif_pos == np_, "estado de par: ação correta difere entre os mundos", (np_, dif_pos))

# ------------------------------------------------------------------ codificação
comp = [MO.compacto(E.Mundo(T.visao_runtime(x))) for x in ws]
vocab = MO.vocabulario(comp)
c0 = copy.deepcopy(comp[0])
mu0 = E.Mundo(T.visao_runtime(ws[0]))
st = MO.estado_compacto(mu0, E.passo(mu0, E.estado_inicial(mu0), ("revelar", 0)))
st["executados"] = [0, 1]
a = MO.codificar(MO.TarefaT(c0, vocab), st, "completo")
c1 = copy.deepcopy(c0)
for j in range(1, c1["nt"]):
    xs, k, y, o = c1["linhas"][c1["ne"] + j]; c1["linhas"][c1["ne"] + j] = (xs, k, 12345, o)
b = MO.codificar(MO.TarefaT(c1, vocab), st, "completo")
checar(all((a[k] == b[k]).all() if hasattr(a[k], "all") else a[k] == b[k] for k in a), "esperados de testes não revelados não entram na codificação")
c2 = copy.deepcopy(c0); xs, k, y, o = c2["linhas"][c2["ne"]]; c2["linhas"][c2["ne"]] = (xs, k, 12345, o)
a2 = MO.codificar(MO.TarefaT(c2, vocab), st, "completo"); b2 = MO.codificar(MO.TarefaT(c2, vocab), st, "sem_feedback"); a3 = MO.codificar(MO.TarefaT(c0, vocab), st, "sem_feedback")
checar(not (a2["lin"] == a["lin"]).all(), "esperado revelado entra na codificação completa")
checar(all((a3[k] == b2[k]).all() if hasattr(a3[k], "all") else a3[k] == b2[k] for k in a3), "sem_feedback: esperado revelado não entra")
sp = MO.codificar(MO.TarefaT(c0, vocab), st, "sem_pedido")
checar(not sp["mlin"][:c0["ne"]].any() and float(sp["glob"][-10:-2].abs().sum()) == 0.0, "sem_pedido remove exemplos e propriedades")
se = MO.codificar(MO.TarefaT(c0, vocab), st, "sem_estado")
checar(len(set(se["tok"].tolist())) == 1 and int((se["cs"] >= 0).sum()) == 0, "sem_estado remove código e sítios")

# ------------------------------------------------------------------ rede, treino curto, política nunca conclui
est = []
C._P["freq"] = E.politica_frequencia({}); C._P["pilotos"] = []
for x in ws[:16]:
    _, ss = C._estados_mundo((x, "inicial", True)); est += ss
checar(all(s["positivos"] for s in est), "todo estado de treino tem positivo")
filt, rem = C.filtrar_atalhos(est, 1)
cnt = collections.defaultdict(collections.Counter)
for s in filt:
    cnt[s["chave"]][s["canonica"]] += 1
checar(all(c.most_common(1)[0][1] <= max(1, sum(c.values()) - c.most_common(1)[0][1]) for c in cnt.values()), "filtro: ação canônica mais comum ≤ 50 % por chave", rem)
with tempfile.TemporaryDirectory() as d:
    info = MO.treinar(comp[:16], est, comp[:4], [s for s in est if s["t"] in {c["id"] for c in comp[:4]}], d, 1, "completo", passos=6, avaliar_cada=3,
                      limite_s=120, log=lambda s: None)
    checar(info["passos"] == 6 and os.path.exists(os.path.join(d, "politica.pt")), "treino curto grava checkpoint")
    pol = MO.carregar(d)
    acs = set()
    for x in ws[:6]:
        m = E.Mundo(T.visao_runtime(x)); e = E.estado_inicial(m)
        while e["decisao"] is None:
            a_ = pol(m, e); acs.add(a_[0]); e = E.passo(m, e, a_)
    checar(acs <= {"executar", "revelar"}, "política só escolhe executar/revelar (nunca conclui)", acs)

# ------------------------------------------------------------------ portão e CLI
src = open(os.path.join(RAIZ, "modelo-proprio", "lia_neural", "e13_cli.py")).read()
resto = src.replace('"teste_ind": 400, "teste_ood": 400', "")
checar("tarefas_teste" not in src and "teste_ind" not in resto and "teste_ood" not in resto, "CLI só nomeia partições de teste no tamanho de geração (nunca as lê)")
checar(C.DEV == ("dev_ind", "dev_ood") and "teste" not in "".join(C.DEV), "avaliação final só em dev")


def ep(fam, ok, ini="limpo", part="dev_ind", fc=False, i=0):
    return {"tarefa": "%s-%d" % (fam, i), "familia": fam, "sucesso_estrito": ok, "inicio": ini, "particao": part, "falso_concluido": fc, "execucoes_politica": 1}


fams = ["f%d" % i for i in range(12)]
base = [ep(f, i % 3 == 0, ini, part, i=i) for i, f in enumerate(fams * 4) for ini in ("limpo", "recuperacao") for part in ("dev_ind", "dev_ood")][:192]
bom = [dict(m, sucesso_estrito=True) for m in base]
par = lambda f, okk, i: {"grupo": "%s%d" % (f, i), "familia": f, "ambos_corretos": okk, "direcao_correta": okk, "acaso": 0.05}  # noqa: E731
pb = [par(f, True, i) for i, f in enumerate(fams * 3)]
pr = [par(f, i % 4 == 0, i) for i, f in enumerate(fams * 3)]
res = {"episodios": {nm: base for nm in C.SIMPLES + ("exaustivo",)}, "pares": {}}
for k in (1, 2):
    res["episodios"].update({"P-completo-s%d" % k: bom, "P-sem_feedback-s%d" % k: base, "P-sem_pedido-s%d" % k: base})
    res["pares"].update({"P-completo-s%d" % k: pb, "P-sem_feedback-s%d" % k: pr})
checar(C.portao(res, 1)["passa"], "portão passa quando P domina tudo")
res2 = copy.deepcopy(res); res2["episodios"]["P-completo-s1"] = [dict(bom[0], falso_concluido=True)] + bom[1:]
checar(not C.portao(res2, 1)["passa"], "um falso concluído reprova o portão")
res3 = copy.deepcopy(res); res3["pares"]["P-sem_feedback-s1"] = pb
checar(not C.portao(res3, 1)["criterios"]["E4"], "E4 falha quando sem_feedback empata nos pares")

print("\n%d/%d testes ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

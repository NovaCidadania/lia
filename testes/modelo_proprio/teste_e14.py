#!/usr/bin/env python3
"""Testes do E14 (IR/AST Python+JavaScript, edições fechadas sob inversão, gerador com determinação auditada, runtime que só conclui
pelo contrato, rótulos por execução, codificação sem programas não executados, parsers, patches com git apply, isolamento, portão).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e14.py"""
import collections, copy, itertools, json, os, random, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e14_ir as IR, e14_familias as F, e14_tarefas as T, e14_ambiente as E, e14_pedido as PD, e14_cli as C, e14_modelo as MO  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


# ------------------------------------------------------------------ partições
P = F.PARTICAO_ESTRUTURAS
checar(not set(P["treino"]) & set(P["validacao"]), "estruturas de validação fora do treino")
checar(not set(P["dev_ood"]) & (set(P["treino"]) | set(P["validacao"])), "estruturas dev_ood fora de treino e validação")
checar(not set(P["teste_ood"]) & (set(P["treino"]) | set(P["validacao"]) | set(P["dev_ood"])), "estruturas teste_ood reservadas")
checar(len(set(F.ESTRUTURAS)) == 22, "22 estruturas")
tpl = lambda cj: set(PD.INTRO[cj]) | set(PD.RUIDO[cj]) | set(PD.EXEMPLO[cj]) | {x for d in PD.PROP_TXT.values() for x in d[cj]}  # noqa: E731
checar(not tpl("treino") & tpl("dev") and not tpl("treino") & tpl("teste") and not tpl("dev") & tpl("teste"), "conjuntos de templates disjuntos")

# ------------------------------------------------------------------ IR: Python == JavaScript, inclusive mutantes
r = random.Random(7)
difs = n = 0
for nome, g in F.ESTRUTURAS.items():
    fn, _ = g(r)
    IR.validar(fn)
    X = F.entradas("eq" + nome, fn["params"], nome, 30)
    eds = IR.edicoes(fn)
    muts = [fn] + [IR.aplicar(fn, [e]) for e in eds][::2] + [IR.aplicar(fn, [a, b]) for a, b in itertools.combinations(eds, 2)
                                                          if not IR.sobrepoe(a["caminho"], b["caminho"])][::37]
    difs += sum(a != b for a, b in zip(IR.executar(muts, "py", X), IR.executar(muts, "js", X)))
    n += len(muts)
checar(difs == 0, "mesma semântica em Python e JavaScript em %d programas (originais e mutantes)" % n, difs)
fn, _ = F.ESTRUTURAS["soma_filtrada"](random.Random(1))
eds = IR.edicoes(fn)
fech = 0
for e in eds:
    m = IR.aplicar(fn, [e])
    fech += any(IR.render(IR.aplicar(m, [b]), "py") == IR.render(fn, "py") for b in IR.edicoes(m) if b["caminho"] == e["caminho"])
checar(fech == len(eds), "edições fechadas sob inversão (cada mutação tem a inversa em N)", (fech, len(eds)))
checar("===" in IR.render(F.ESTRUTURAS["maior_sequencia"](random.Random(2))[0], "js"), "JS usa ===")
lj = IR.render(F.ESTRUTURAS["pares_soma"](random.Random(3))[0], "js")
checar("_fim" in lj, "faixa do for em JS avaliada uma vez (como range em Python)")
inf = {"nome": "f", "params": [["xs", "lista"]], "corpo": [["set", "i", ["int", 0]], ["while", ["cmp", "<", ["var", "i"], ["int", 5]], [["set", "i", ["var", "i"]]]], ["ret", ["var", "i"]]]}
checar(IR.executar([inf], "py", [[[1]]]) == [["limite"]] and IR.executar([inf], "js", [[[1]]]) == [["limite"]], "laço infinito termina por combustível nas duas linguagens (\"limite\")")

# ------------------------------------------------------------------ gerador
ts = []
for part, k in (("treino", 14), ("validacao", 4), ("dev_ood", 8)):
    i = 0
    while sum(t["particao"] == part for t in ts) < k:
        rr = random.Random("tst%s%d" % (part, i)); est = rr.choice(P[part]); i += 1
        t, _ = T.gerar(rr, part, est, "tst|%s|%d" % (part, i))
        if t:
            ts.append(t)
checar({t["linguagem"] for t in ts} == {"py", "js"}, "tarefas nas duas linguagens")
v = C._auditar_lote(ts)
checar(sum(c for k, c in v.items() if k != "tarefas") == 0, "auditoria independente (python -I / node / git apply / compilação) sem violações", dict(v))
det = 0
for t in ts[:6]:
    mu = E.Mundo(T.visao_runtime(t))
    for k in mu.passam:
        fn = IR.aplicar(t["fn_d"], [mu.eds[i] for i in mu.S[k]])
        det += IR.executar([fn], t["linguagem"], [a for a, _ in t["ocultos"]])[0] != [y for _, y in t["ocultos"]]
checar(det == 0, "determinação: todo programa de N(D) que passa no contrato acerta os ocultos")
checar(all(any(o != y for o, (_, y) in zip(E.Mundo(T.visao_runtime(t)).tab[0][0], t["contrato"]["exemplos"])) for t in ts), "D falha em algum exemplo")
checar(all(PD.contrato_igual(PD.parser_templates(t["pedido_texto"], t["fn_d"]["nome"], [x for x, _ in t["params"]]), t["contrato"])
           for t in ts if t["particao"] == "treino"), "parser de templates exato nas formulações de treino")
checar(all(m["conjunto"] in ("treino", "dev") for t in ts if t["particao"] == "dev_ood" for m in t["frases"]) and
       all(m["conjunto"] == "treino" for t in ts if t["particao"] != "dev_ood" for m in t["frases"]), "formulações reservadas só no dev_ood")

# ------------------------------------------------------------------ runtime
t = ts[0]
try:
    E.Mundo(t); checar(False, "runtime recusa rótulos do avaliador")
except AssertionError:
    checar(True, "runtime recusa rótulos do avaliador")
mu = E.Mundo(T.visao_runtime(t))
e0 = E.estado_inicial(mu)
checar(e0["decisao"] is None and e0["execucoes"] == 0, "início aberto, D executado sem custo")
fins = [E.episodio(E.Mundo(T.visao_runtime(x)), E.politica_aleatoria(5)) for x in ts]
checar(all(f["decisao"] in ("verificada", "orcamento") and f["execucoes"] <= E.ORC_EXEC and f["movimentos"] <= E.ORC_MOV for f in fins),
       "só o runtime conclui; orçamento de 12 execuções / 24 movimentos")
ok_esp = [E.medir(x, m, E.episodio(m, E.especialista))["sucesso_estrito"] for x in ts for m in [E.Mundo(T.visao_runtime(x))]]
checar(all(ok_esp), "especialista por execução resolve todas as tarefas geradas")
d_ok = True
for x in ts[:6]:
    m = E.Mundo(T.visao_runtime(x)); s = E.estado_inicial(m)
    d0 = m.dist(())
    for a in E.positivos(m, s):
        d_ok &= m.dist(m.mover((), a)) == d0 - 1
checar(d_ok, "positivos reduzem a distância até um conjunto que passa no contrato")
fc = 0
for nm, pol in (("regras", E.politica_regras), ("ordem", E.politica_ordem), ("freq", E.politica_frequencia({"const|+1": 3}))):
    fc += sum(E.medir(x, m, E.episodio(m, pol))["falso_concluido"] for x in ts for m in [E.Mundo(T.visao_runtime(x))])
checar(fc == 0, "linhas de base sem falso concluído (contrato explícito)")
rec = [E.inicio_recuperacao(E.Mundo(T.visao_runtime(x)), E.politica_frequencia({})) for x in ts]
checar(any(rec) and all(r_ is None or (r_["S"] and r_["decisao"] is None) for r_ in rec), "inícios de recuperação: edição errada já aplicada")

# ------------------------------------------------------------------ rótulos e codificação
x = ts[1]
mu1 = E.Mundo(T.visao_runtime(x))
x2 = copy.deepcopy(x); x2["fn_verdade"] = x2["fn_d"]; x2["plano"] = []; x2["ocultos"] = []
mu2 = E.Mundo(T.visao_runtime(x2))
checar(E.positivos(mu1, E.estado_inicial(mu1)) == E.positivos(mu2, E.estado_inicial(mu2)), "rótulos não dependem dos rótulos do avaliador")
s0 = E.estado_inicial(mu1)
dy1 = MO.dinamica(mu1, s0)
mu3 = E.Mundo(T.visao_runtime(x), tabela=copy.deepcopy(mu1.tab))
for k in range(1, len(mu3.tab)):
    mu3.tab[k] = [["erro"] * mu3.ne, [False] * len(mu3.props)]
mu3.__init__(T.visao_runtime(x), tabela=mu3.tab)
checar(MO.dinamica(mu3, s0) == dy1, "codificação não usa resultados de programas não executados")
st = MO.estatica(mu1)
voc = MO.vocabulario([st])
tt = MO.TarefaT(st, voc)
a = 0
s1 = E.passo(mu1, s0, a)
c_full = MO.codificar(tt, MO.dinamica(mu1, s1), "completo")
c_sf = MO.codificar(tt, MO.dinamica(mu1, s1), "sem_feedback")
c_sf3 = MO.codificar(tt, MO.dinamica(mu3, E.passo(mu3, E.estado_inicial(mu3), a)), "sem_feedback")
checar(all((c_sf[k] == c_sf3[k]).all() if hasattr(c_sf[k], "all") else c_sf[k] == c_sf3[k] for k in c_sf), "sem_feedback: resultados de execução não entram")
checar(not all((c_full[k] == c_sf3[k]).all() if hasattr(c_full[k], "all") else c_full[k] == c_sf3[k] for k in c_full), "completo: resultados entram")
sp = MO.codificar(tt, MO.dinamica(mu1, s1), "sem_pedido")
checar(not sp["mlin"].any(), "sem_pedido remove as linhas do contrato da entrada da rede")
se = MO.codificar(tt, MO.dinamica(mu1, s1), "sem_estado")
checar(len(set(se["tok"].tolist())) == 1 and se["se"], "sem_estado remove o código e o contexto do nó")

# ------------------------------------------------------------------ treino curto e política
C._P["freq"] = {}
st_, et_ = [], []
for y in ts[:8]:
    s_, e_ = C._estados_tarefa(y); st_.append(s_); et_ += e_
checar(et_ and all(e["pos"] for e in et_), "estados de treino com positivos")
with tempfile.TemporaryDirectory() as d:
    for modo in ("rank", "traj"):
        info = MO.treinar(st_, et_, st_[:2], et_[:20], os.path.join(d, modo), 1, "completo", modo, passos=4, avaliar_cada=2, limite_s=120, log=lambda s: None)
        pol = MO.carregar(os.path.join(d, modo))
        m = E.Mundo(T.visao_runtime(ts[0]))
        f = E.episodio(m, pol)
        checar(f["decisao"] in ("verificada", "orcamento") and pol.modo == modo, "política %s roda e nunca conclui por conta própria" % modo)

# ------------------------------------------------------------------ parsers
frs = MO.exemplos_parser(ts)
checar(all(len(f["papeis"]) == len(f["vals"]) for f in frs) and all("nenhum" not in f["papeis"] for f in frs if f["classe"] == "exemplo"),
       "papéis exatos de cada valor nas frases de exemplo")
checar(T.visao_sem_contrato(ts[0])["contrato"] is None, "visão do parser sem o contrato rotulado")
c = PD.parser_sobreposicao("Corrija a função f.\nf([1, 2], 3) deve retornar 4.\nO resultado nunca é negativo.", "f", ["xs", "k"])
checar(c["props"] == ["nunca_negativo"] and c["exemplos"] == [([[1, 2], 3], 4)], "heurística: argumentos dentro de f(...), saída fora, propriedade por sobreposição", c)

# ------------------------------------------------------------------ patches
y = ts[2]
ok, mot, dif = C.validar_patch(y["fonte_d"], y["fonte_verdade"], y["linguagem"], y["fn_d"]["nome"])
checar(ok and dif.startswith("---"), "patch D → verdade aplica com git apply e compila", mot)
ruim = y["fonte_verdade"].replace("return", "retorn", 1)
ok2, mot2, _ = C.validar_patch(y["fonte_d"], ruim, y["linguagem"], y["fn_d"]["nome"])
checar(not ok2 and "compilacao" in mot2, "patch que não compila é rejeitado", mot2)

# ------------------------------------------------------------------ isolamento e portão
src = open(os.path.join(RAIZ, "modelo-proprio", "lia_neural", "e14_cli.py")).read()
resto = src.replace('"teste_ind": 300, "teste_ood": 300', "").replace('("teste_ind", "teste_ood", "dev_ind", "dev_ood", "validacao", "treino")', "")
checar("tarefas_teste" not in src and "teste_ind" not in resto and "teste_ood" not in resto, "CLI só nomeia teste_* na geração (nunca lê)")
srm = open(os.path.join(RAIZ, "modelo-proprio", "lia_neural", "e14_modelo.py")).read()
rl = srm[srm.index("def treinar_rl"):srm.index("# ------------------------------------------------------------------ parser neural")]
checar('"ocultos"' not in rl and 't["validacao"]' not in rl and "medir(" not in rl, "recompensa do RL não usa ocultos nem a validação das tarefas")


def ep(sf, ok, ini="limpo", part="dev_ood", sis="X", i=0, fc=False):
    return {"tarefa": "t%d" % i, "subfamilia": sf, "sucesso_estrito": ok, "inicio": ini, "particao": part, "sistema": sis, "falso_concluido": fc, "execucoes": 1}


eps = []
for i in range(80):
    sf = "s%d" % (i % 12)
    for ini in ("limpo", "recuperacao"):
        eps.append(ep(sf, True, ini, i=i, sis="cand"))
        eps.append(ep(sf, i % 3 == 0, ini, i=i, sis="sf"))
        for s_ in C.SIMPLES:
            eps.append(ep(sf, i % 4 == 0, ini, i=i, sis=s_))
        eps.append(ep(sf, True, ini, i=i, sis="exaustivo"))
interp = [{"tarefa": "t%d" % i, "subfamilia": "s%d" % (i % 12), "parser": p, "contrato_exato": (p == "neural" or i % 2 == 0)} for i in range(80)
          for p in ("templates", "sobreposicao", "neural")]
res = {"episodios": eps, "interpretacao": interp, "latencia": {}}
cc, _ = C.portao(res, "cand", "sf", "neural")
checar(all(cc.values()), "portão aprova quando o candidato domina", cc)
res2 = copy.deepcopy(res); res2["episodios"][0]["falso_concluido"] = True
checar(not C.portao(res2, "cand", "sf", "neural")[0]["G3"], "um falso concluído reprova G3")
res3 = copy.deepcopy(res)
for m in res3["episodios"]:
    if m["sistema"] == "sf":
        m["sucesso_estrito"] = True
checar(not C.portao(res3, "cand", "sf", "neural")[0]["G2"], "G2 reprova quando sem_feedback empata")

print("\n%d/%d testes ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

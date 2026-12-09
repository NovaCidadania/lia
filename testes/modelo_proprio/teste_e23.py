"""Testes do E23 (partições e formas, gramática tipada sem referência e sem regra por família, F3 com teto, vista F3 sobre a busca
do E22, cobertura por lista, intervalos, bloqueio do teste e do congelamento). Usa tarefas de TREINO do E18 e amostras descartadas."""
import copy, inspect, json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e19_ranking as Rk, e20_tarefas as E, e21_buracos as H, e22_busca as B
from lia_neural import e23_tarefas as F, e23_gramatica as G, e23_fluxo as FX, e23_cli as C

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


PM = {("acum", False): 1, ("mapa", False): 1, ("conta", False): 1, ("acum", True): 2, ("mapa", True): 2, ("conta", True): 2}

# ---- partições e formas
nomes_dev = [F.nome(f, fo) for (f, fo), _ in F.FAM_DEV_OOD]
n_acum = sum(n for ((c, _), _), n in F.FAM_DEV_OOD if c == "acum")
n_crit = sum(n for (f, fo), n in F.FAM_DEV_OOD if F.CRITICAS["acum+guarda+pre_var"](F.nome(f, fo)))
checar(n_acum >= 30 and n_crit >= 30, "dev_ood: corpo acum e acum+guarda+pre_var com ≥ 30 tarefas", (n_acum, n_crit))
checar(all(set(fo) <= {"guarda_composta", "aninhada"} and len(f[1]) >= 1 for (f, fo), _ in F.FAM_DEV_OOD),
       "dev_ood: formas do E22 combinadas com modificadores (o E22 só as previa com 0–1 modificador e nunca as gerou)")
checar(all(set(fo) <= {"guarda_acum", "upd_chamada"} for _, fo in F.FAM_TESTE_OOD) and
       not ({x for _, fo in F.FAM_TESTE_OOD for x in fo} & {x for (_, fo), _ in F.FAM_DEV_OOD for x in fo}),
       "teste_ood: dimensões disjuntas das do dev")
r = random.Random(11)
achou, novidade_dev = {}, 0
for (f, fo) in [x for x, _ in F.FAM_DEV_OOD] + F.FAM_TESTE_OOD:
    for _ in range(400):
        t, m = F.criar(r, f, fo, 0, set(), PM)
        if t:
            tr = F.tracos(t["tokens"])
            achou[F.nome(f, fo)] = F.forma_ok(t["tokens"], fo, PM)
            if fo[0] in ("guarda_composta", "aninhada"):
                novidade_dev += tr["guarda_acum"] or tr["upd_chamada"]
            break
checar(len(achou) == len(F.FAM_DEV_OOD) + len(F.FAM_TESTE_OOD) and all(achou.values()), "gerador: toda família produz a sua forma", achou)
checar(novidade_dev == 0, "tarefas do dev não têm as formas do teste")
t0 = None
for _ in range(400):
    t0, m = F.criar(r, ("acum", ("pos_call",)), ("aninhada",), 0, set(), PM)
    if t0:
        break
checar(F.tracos(t0["tokens"])["prof_corpo"] == 2 and F.forma_ok(t0["tokens"], ("aninhada",), PM) and
       not F.forma_ok(t0["tokens"], ("aninhada",), {**PM, ("acum", False): 2}), "aninhada = um nível acima do máximo anterior")
try:
    F.gerar(r, "acum", (), ("guarda_composta",)); checar(False, "forma de guarda sem guarda recusada")
except ValueError:
    checar(True, "forma de guarda sem guarda recusada")

# ---- gramática: escopo pelo autômato, produções genéricas, limites
sk = E.ESBOCOS[("acum", ("pre_var",))]
sig = ((D.T_LIST, D.T_INT), D.T_INT)
ctx = [["P2"], ["C0"], ["P1"], ["ADD", "I2", "X1"], ["I2"]]
tipo, vs = G.escopo(sig, sk, ctx, 3)
checar(tipo == D.T_INT and vs[D.T_INT] == ["I1", "I2", "P2", "X1"], "escopo do update: pré-laço, acumulador, parâmetro e X1", vs)
tipo4, vs4 = G.escopo(sig, sk, ctx, 4)
checar("X1" not in vs4[D.T_INT] and "I2" in vs4[D.T_INT], "escopo do retorno: sem a variável do laço", vs4)
pr = [tuple(e) for _, e in G.producoes(tipo, vs, ["C0", "C1", "C5"], ["C5"], [["SUB", "I1", "X1"], ["ADD", "I1", "SUB", "I1", "X1"]])]
checar(("MIN", "I2", "SUB", "I1", "X1") in pr and ("ADD", "I2", "SUB", "I1", "X1") in pr and ("ABS", "SUB", "I1", "X1") in pr,
       "produções: acumulador aplicado à base, troca de variável e envoltório")
checar(all(len(e) <= G.MAXLEN and G.prof(H._arv(list(e))) <= D.LIM.prof_expr and not D.degenerado([["RET", H._arv(list(e))]]) for e in pr),
       "produções dentro dos limites e sem formas degeneradas")
checar(len(pr) == len(set(pr)), "produções sem duplicatas")
checar(list(inspect.signature(G.producoes).parameters) == ["tipo", "vs", "ks", "kpos", "base", "M"],
       "produções não recebem tarefa, família nem papel")
pb = [tuple(e) for _, e in G.producoes(D.T_BOOL, vs, ["C0", "C1"], [], [["GT", "I1", "X1"], ["LT", "X1", "C1"]])]
checar(("AND", "GT", "I1", "X1", "LT", "X1", "C1") in pb and ("GT", "I2", "X1") in pb, "produções bool: conectivo e troca de variável")
nv = [["SUB", "I1", "X1"], ["ADD", "X1", "C1"]]
checar(G.ordenar([("a", x) for x in nv], "gen", [0.0, 1.0]) == nv[::-1] and G.ordenar([("a", nv[1]), ("b", nv[0])], "rodizio", [0.0, 1.0]) == [nv[1], nv[0]],
       "ordenação por logprob e rodízio por classe")

# ---- F3 (sem referência), teto, vista
treino = [json.loads(l) for l in open(os.path.join(C.DADOS18, "treino.jsonl"))]
ts = [t for t in treino if E.esboco_de_tokens(t["tokens"]) is not None]
t = ts[5]
gen = Rk._modelo(C.CKPT18[1])
ch = E.esboco_de_tokens(t["tokens"])
fl = FX.Fluxo(gen, t, W=16)
f = fl.de3(ch)
checar(all(len(x) <= FX.K_F3 for x in f["f3"]) and all(x[:min(G.N_BASE, len(y))] == y[:G.N_BASE] for x, y in zip(f["f3"], f["cands"])),
       "F3: teto e prefixo = 128 primeiros de F2")
checar(all(B.valido(fl, H.montar(f["sk"], f["gul"][:i] + [e] + f["gul"][i + 1:])) for i, x in enumerate(f["f3"]) for e in x[:50]),
       "F3: candidatos montam programa válido com o contexto")
t2 = copy.deepcopy(t); t2["tokens"] = ["RET", "C0"]; t2["python_ref"] = ""
fl2 = FX.Fluxo(gen, t2, W=16)
checar(fl2.de3(ch)["f3"] == f["f3"], "F3 idêntico sem a referência")
v = C.Vista(fl, "f3")
checar(v.de(ch)["cands"] == f["f3"] and fl.de(ch)["cands"] is f["cands"] and v.t is t, "vista: F3 no lugar de cands, sem alterar F2")
cb = FX.cobertura(fl, "f3")
checar((not cb["cob_exata"]) or cb["cob_eq"], "cobertura: exata implica equivalente")
pont = B.Pontuadores(v)
from lia_neural import e20_pecas as P
import torch as _t
e20p = P.Pecas(); e20p.load_state_dict(_t.load(os.path.join(C.E20, "pecas-s1", "modelo.pt"), weights_only=True)); e20p.eval()
ordem, base = B.ordem_esbocos(t, ("pecas", e20p), random.Random(0))
res = B.estatica(v, B.Executor(t), pont, ordem, base, "gen", gen, S=1, semente="x")
checar(res["b300"]["execucoes"] <= 300 and [res["b%d" % o]["sucesso"] for o in B.ORCAMENTOS] == sorted(res["b%d" % o]["sucesso"] for o in B.ORCAMENTOS),
       "busca sobre a vista F3: orçamento e monotonia")

# ---- análise e bloqueios
checar(C.wilson(0, 30)[0] == 0.0 and C.wilson(15, 30)[0] < 50 < C.wilson(15, 30)[1], "intervalo de Wilson")
regs = [{"sistemas": {"S-s1": {"b300": {"sucesso": False, "aceitou": False}}, "A0-s1": {"b300": {"sucesso": False, "aceitou": False}}},
         "cob": {"cob_eq": False}, "cob3": {"cob_eq": True}}]
checar(C._falhas(regs, "S-s1")["presente_nao_achado"] == 1 and C._falhas(regs, "A0-s1")["ausente"] == 1,
       "decomposição usa a cobertura da lista de cada sistema")
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E23_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e23_cli", "dados_teste"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "dados_teste recusado sem congelamento")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e23_cli", "avaliar", "--particao", "teste_ood"], cwd=cwd, env=env,
                       capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "avaliar teste recusado sem teste gerado")
    json.dump({"C1": {"passa": True}, "C2": {"passa": False}, "escolhas": {"sistema": "S"}, "primeiro_reprovado": "C2"},
              open(os.path.join(d, "analise_dev.json"), "w"))
    x = subprocess.run([sys.executable, "-m", "lia_neural.e23_cli", "congelar"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr) and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado se C2 falha")
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

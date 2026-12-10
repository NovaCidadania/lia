"""Testes do E24 (partições e formas do treino novo, dev e holdout; L(G24) e composições sem referência e sem regra por família;
F4 com teto; feixe de programa com esboço imposto; RR e SC dentro do orçamento; continuação do treino; encontrabilidade;
bloqueios do holdout e do congelamento). Usa tarefas de TREINO do E18 e amostras descartadas."""
import copy, inspect, json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e19_ranking as Rk, e20_tarefas as E, e21_buracos as H, e22_busca as B, e20_busca as S20
from lia_neural import e24_tarefas as F, e24_gramatica as G, e24_fluxo as FX, e24_busca as B4, e24_treino as TR, e24_cli as C

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


PM = {("acum", False): 1, ("mapa", False): 1, ("conta", False): 1, ("acum", True): 2, ("mapa", True): 2, ("conta", True): 2}

# ---- partições e formas
n_acum = sum(n for (f, fo), n in F.FAM_DEV_OOD if F.CRITICAS["acum"](F.nome(f, fo)))
n_crit = sum(n for (f, fo), n in F.FAM_DEV_OOD if F.CRITICAS["acum+guarda+pre_var"](F.nome(f, fo)))
checar(n_acum >= 30 and n_crit >= 30 and len({f[0] for (f, _), _ in F.FAM_DEV_OOD}) == 3, "dev_ood: acum e acum+guarda+pre_var com ≥ 30; três corpos", (n_acum, n_crit))
treino_sig = {(f[0], tuple(f[1]), fo) for f, fo in F.FAM_TREINO}
checar(all(len(fo) == 1 and len(f[1]) <= 1 for f, fo in F.FAM_TREINO), "treino novo: uma estrutura por vez, ≤ 1 modificador")
checar(all((f[0], tuple(f[1]), fo) not in treino_sig for (f, fo), _ in F.FAM_DEV_OOD) and
       all(len(fo) == 2 or len(f[1]) >= 2 for (f, fo), _ in F.FAM_DEV_OOD), "dev_ood: só composições (duas formas ou forma + 2 modificadores)")
hold = {x for _, fo in F.FAM_TESTE_OOD for x in fo}
checar(hold == set(F.HOLDOUT) and not hold & {x for (_, fo), _ in F.FAM_DEV_OOD for x in fo} and not hold & {x for _, fo in F.FAM_TREINO for x in fo},
       "holdout: dimensões disjuntas do treino e do dev")
r = random.Random(11)
achou = {}
for (f, fo) in F.FAM_TREINO + [x for x, _ in F.FAM_DEV_OOD] + F.FAM_TESTE_OOD:
    for _ in range(600):
        t, m = F.criar(r, f, fo, 0, set(), PM, 1)
        if t:
            tr = F.tracos(t["tokens"])
            achou[F.nome(f, fo)] = F.forma_ok(t["tokens"], fo, PM, 1) and \
                (fo[0] in F.HOLDOUT or not tr["pos_if_composta"]) and (fo[0] == "ret_aninhado" or not (tr["ret_arit"] and (tr["prof_ret"] or 0) > 1))
            break
checar(len(achou) == len(F.FAM_TREINO) + len(F.FAM_DEV_OOD) + len(F.FAM_TESTE_OOD) and all(achou.values()),
       "gerador: toda família produz a sua forma e só as do holdout têm as formas do holdout", achou)
for _ in range(600):
    t1, m = F.criar(r, ("acum", ()), ("ret_aninhado",), 0, set(), PM, 1)
    if t1:
        break
tr1 = F.tracos(t1["tokens"])
checar(tr1["prof_ret"] == 2 and tr1["ret_arit"] and not F.forma_ok(t1["tokens"], ("ret_aninhado",), PM, 2), "ret_aninhado = um nível acima do retorno aritmético anterior")
try:
    F.gerar(r, "acum", (), ("pos_if_composta",)); checar(False, "pos_if_composta sem pos_if recusada")
except ValueError:
    checar(True, "pos_if_composta sem pos_if recusada")
checar(F.assinatura(t1["tokens"]) != F.assinatura(F.criar(random.Random(3), ("acum", ()), (), 0, set(), PM, 1)[0]["tokens"]),
       "assinatura estrutural separa ret_aninhado do acum simples")

# ---- L(G24): pertinência, classes novas, limites
sig = ((D.T_LIST, D.T_INT), D.T_INT)
sk = E.ESBOCOS[("acum", ("guarda", "pre_var"))]
ctx = [["P2"], ["C0"], ["P1"], ["LT", "X1", "P2"], ["ADD", "I2", "X1"], ["I2"]]
tt = {"pedido": "", "exemplos": [], "assinatura": {"params": ["a", "b"], "tipos": ["list", "int"], "ret": "int"}}
from lia_neural import e18_contrato as K
_orig = K.contrato_de
K.contrato_de = lambda t, modo: {"texto_ligado": "C4 C8 C10"}
checar(G.pertence(tt, sig, sk, ctx, 3, "AND LT P2 SUB X1 C4 GE ADD X1 I1 I1".split()), "G24: conjunção de comparações compostas dos dois lados")
checar(G.pertence(tt, sig, sk, ctx, 4, "ADD I2 MUL I1 ADD C10 X1".split()), "G24: espinha de profundidade 3 com pré-laço, acumulador e laço")
checar(not G.pertence(tt, sig, sk, ctx, 4, "ADD I2 MUL ADD I1 X1 ADD C10 X1".split()), "G24: nó com dois filhos compostos fora da linguagem")
checar(not G.pertence(tt, sig, sk, ctx, 5, "ADD I2 X1".split()), "G24: escopo pelo autômato (X1 fora do laço)")
checar(not G.pertence(tt, sig, sk, ctx, 4, "ADD I2 MUL I1 ADD C7 X1".split()), "G24: constante fora do contrato fora da linguagem")
K.contrato_de = _orig
vs = {D.T_INT: ["I1", "I2", "P2", "X1"], D.T_BOOL: [], D.T_LIST: ["P1"], D.T_DICT: []}
ci = [tuple(e) for e in G.composicoes(D.T_INT, vs, ["C0", "C1"], [], [["MUL", "I1", ["ADD", "C1", "X1"]]], [])]
checar(("ADD", "I2", "MUL", "I1", "ADD", "C1", "X1") in ci, "composição: espinha sobre produção de profundidade 2")
cb = [tuple(e) for e in G.composicoes(D.T_BOOL, vs, ["C0", "C1"], [], [["LT", "X1", "P2"], ["GE", ["ADD", "X1", "I1"], "I1"]], [])]
checar(("AND", "LT", "X1", "P2", "GE", "ADD", "X1", "I1", "I1") in cb and ("OR", "GE", "ADD", "X1", "I1", "I1", "LT", "X1", "P2") in cb,
       "composição: conjunção de comparações")
checar(all(len(e) <= G.MAXLEN and G.prof(H._arv(list(e))) <= D.LIM.prof_expr for e in ci + cb) and len(ci) == len(set(ci)),
       "composições dentro dos limites e sem duplicatas")
checar(list(inspect.signature(G.composicoes).parameters) == ["tipo", "vs", "ks", "kpos", "prod_ord", "f2", "m2", "mc"],
       "composições não recebem tarefa, família nem papel")

# ---- F4 (sem referência), teto, vista; buscas
treino = [json.loads(l) for l in open(os.path.join(C.DADOS18, "treino.jsonl"))]
ts = [t for t in treino if E.esboco_de_tokens(t["tokens"]) is not None]
t = ts[5]
gen = Rk._modelo(C.CKPT18[1])
ch = E.esboco_de_tokens(t["tokens"])
fl = FX.Fluxo(gen, t, W=16)
f = fl.de4(ch)
checar(all(len(x) <= G.MAX_F4 for x in f["f4"]) and all(x[:min(G.N_BASE, len(y))] == y[:G.N_BASE] for x, y in zip(f["f4"], f["cands"])),
       "F4: teto e prefixo = 128 primeiros de F2")
checar(all(B.valido(fl, H.montar(f["sk"], f["gul"][:i] + [e] + f["gul"][i + 1:])) for i, x in enumerate(f["f4"]) for e in x[:50]),
       "F4: candidatos montam programa válido com o contexto")
t2 = copy.deepcopy(t); t2["tokens"] = ["RET", "C0"]; t2["python_ref"] = ""
fl2 = FX.Fluxo(gen, t2, W=16)
checar(fl2.de4(ch)["f4"] == f["f4"], "F4 idêntico sem a referência")
v = FX.Vista(fl, "f4")
checar(v.de(ch)["cands"] == f["f4"] and fl.de(ch)["cands"] is f["cands"], "vista: F4 no lugar de cands, sem alterar F2")
ids = fl.ids
fx = B4.feixe_programa(gen, t, ids, E.ESBOCOS[ch], W=8)
checar(len(fx) > 0 and all(E.esboco_de_tokens(s) == ch and D.valido(s, *S20.sig_de(t)) for s, _ in fx) and
       [lp for _, lp in fx] == sorted([lp for _, lp in fx], reverse=True), "feixe de programa: esboço imposto, válido, em ordem de logp")
fx2 = B4.feixe_programa(gen, t2, ids, E.ESBOCOS[ch], W=8)
checar([s for s, _ in fx2] == [s for s, _ in fx], "feixe de programa idêntico sem a referência")
from lia_neural import e20_pecas as P
pc = P.Pecas(); pc.load_state_dict(torch.load(os.path.join(C.E21, "divp-s1", "modelo.pt"), weights_only=True)); pc.eval()
ordem, base = B.ordem_esbocos(t, ("pecas", pc), random.Random(0))
pont = B.Pontuadores(v)
v2 = FX.Vista(fl2, "f4"); pont2 = B.Pontuadores(v2)
for nome, fn in (("BG", lambda fl_, v_, p_, t_: B4.bg(fl_, B.Executor(t_), ordem, base, gen, S=1, W=16, semente="x")),
                 ("RR", lambda fl_, v_, p_, t_: B4.rr(v_, B.Executor(t_), p_, ordem, base, gen, S=1, N=100, semente="x")),
                 ("SC", lambda fl_, v_, p_, t_: B4.sc(v_, B.Executor(t_), p_, ordem, base, gen, S=1, k=8, semente="x"))):
    res = fn(fl, v, pont, t)
    checar(res["b300"]["execucoes"] <= 300 and [res["b%d" % o]["sucesso"] for o in B.ORCAMENTOS] == sorted(res["b%d" % o]["sucesso"] for o in B.ORCAMENTOS),
           "%s: orçamento e monotonia" % nome)
    res2 = fn(fl2, v2, pont2, t2)
    checar([(res["b%d" % o]["aceitou"], res["b%d" % o]["execucoes"]) for o in B.ORCAMENTOS] ==
           [(res2["b%d" % o]["aceitou"], res2["b%d" % o]["execucoes"]) for o in B.ORCAMENTOS], "%s: mesma trajetória sem a referência" % nome)

# ---- continuação do treino (2 passos de fumaça, saída temporária)
from lia_neural import e18_modelo as M
with tempfile.TemporaryDirectory() as d:
    ex = M.exemplos_treino(ts[:40], 1)
    TR.AVAL_CADA = 10 ** 9
    meta = TR.continuar(d, C.CKPT18[1], ex, {"v": ex[:8]}, semente=1, minutos=0.05, threads=2, log=lambda s: None)
    m2 = M.carregar(os.path.join(d, "modelo.pt"))
    checar(meta["passos"] > 0 and meta["sha_inicial"] == C._sha(C.CKPT18[1]) and m2.config == gen.config,
           "continuação do treino: parte do checkpoint do E18, mesma arquitetura, salva no fim")

# ---- análise e bloqueios
regs = [{"celula": "x", "sistemas": {"S4-s1": {"b300": {"sucesso": True, "aceitou": True}}, "A0-s1": {"b300": {"sucesso": False, "aceitou": False}}},
         "cob": {"cob_eq": False}, "cob4": {"cob_eq": True}},
        {"celula": "x", "sistemas": {"S4-s1": {"b300": {"sucesso": False, "aceitou": False}}, "A0-s1": {"b300": {"sucesso": False, "aceitou": False}}},
         "cob": {"cob_eq": False}, "cob4": {"cob_eq": True}}]
e = C.encontrabilidade(regs, "S4-s1")
checar(e["achadas"] == 1 and e["cobertas"] == 2 and e["frac"] == 0.5, "encontrabilidade = achadas entre as cobertas por F4")
checar(C._falhas(regs, "S4-s1")["presente_nao_achado"] == 1 and C._falhas(regs, "A0-s1")["ausente"] == 2, "decomposição usa a lista de cada sistema")
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E24_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e24_cli", "dados_teste"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "dados_teste recusado sem congelamento")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e24_cli", "avaliar", "--particao", "teste_ood"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "avaliar holdout recusado sem holdout gerado")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e24_cli", "dados_dev"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "dados_dev recusado sem os geradores do E24")
    json.dump({"C1": {"passa": True}, "C2": {"passa": True}, "C3": {"passa": False}, "escolhas": {"sistema": "S4"}, "primeiro_reprovado": "C3"},
              open(os.path.join(d, "analise_dev.json"), "w"))
    x = subprocess.run([sys.executable, "-m", "lia_neural.e24_cli", "congelar"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr) and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado se C3 falha")
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

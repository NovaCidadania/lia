"""Testes do E29 (rótulos de ranking por buraco, escore igual ao da busca com a máscara do autômato, perda listwise,
treino CE/Rank, partição das células-trio de mapa, gates do dev, limite rígido de memória por cgroup e recusas da CLI)."""
import json as _json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_modelo as M17, e18_modelo as M, e19_ranking as Rk, e20_tarefas as E, e22_busca as B, e24_cli as C24
from lia_neural import e25_fluxo as F25, e26_tarefas as F, e29_cli as C, e29_rotulos as L, e29_treino as Tr

ok = falhas = 0
HOME = os.path.expanduser("~/.lia/modelo-proprio")
GEN = os.path.join(HOME, "e27", "SFT27-s1", "modelo.pt")


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- partição das células
dev, hold = C.trio_dev(), C.trio_holdout()
checar(len(C.trio_mapa()) == 4 and dev not in hold and len(hold) == 3 and all(c[0] == "mapa" and F.ordem(c) == 3 for c in hold + [dev]),
       "4 células-trio de mapa: 1 no dev, 3 no holdout, disjuntas")
treino = set(C.trio_treino()) | set(C.par_mapa())
checar(not (treino & set(C.trio_mapa())) and all(F.ordem(c) == 2 for c in C.par_mapa()) and all(F.ordem(c) == 3 and c[0] != "mapa" for c in C.trio_treino()),
       "treino: trios de acum/conta e pares de mapa; nenhuma célula-trio de mapa")
checar(C.trio_dev() == dev, "sorteio da célula do dev é determinístico")
n_cel = {F.nome(c): C.N_TRIO_VAR[len(C.variantes(c))] * len(C.variantes(c)) for c in C.trio_treino()}
checar(all(v >= 150 for v in n_cel.values()), "≥ 150 tarefas por célula-trio de treino", n_cel)

# ---- prefixo do buraco (o mesmo de logp_gen)
sk = ["A", "<h0>", "B", "<h1>", "C", "<h2>"]
ctx = [["x"], ["y", "z"], ["w"]]
checar(L.prefixo(sk, ctx, 0) == ["A"] and L.prefixo(sk, ctx, 2) == ["A", "x", "B", "y", "z", "C"], "prefixo: esboço com os buracos anteriores preenchidos")

# ---- rótulos com classificação falsa
cls = {("r",): "pos", ("a",): "neg", ("b",): "amb", ("c",): "inv", ("d",): "pos", ("e",): "neg", ("f",): "desc", ("g",): "neg"}
orig = L.classificar
L.classificar = lambda t, sig, sk, ref, i, x: cls[tuple(x)]
try:
    ref = [["q"], ["r"]]
    x = L.rotular_lista({}, None, [], ref, 1, [["a"], ["b"], ["c"], ["d"], ["r"], ["e"], ["f"], ["g"]])
finally:
    L.classificar = orig
checar(x["pos"] == [["r"], ["d"]], "positivas: referência primeiro + equivalentes da lista", x["pos"])
checar(x["neg"][:2] == [["a"], ["b"]] and x["n_dificeis"] == 2 and x["neg"] == [["a"], ["b"], ["e"], ["g"]],
       "negativas: difíceis (acima da 1ª positiva) primeiro; inválidas e descartadas fora", x["neg"])
checar(x["primeira_pos"] == 3 and x["pos_ref"] == 4 and x["classes"]["desc"] == 1 and x["classes"]["amb"] == 1, "contagens e posições")
checar(L.dificil({"n_dificeis": 0, "pos_ref": None}) and not L.dificil({"n_dificeis": 0, "pos_ref": 0}), "difícil: negativa acima ou referência fora da lista")
L.classificar = lambda t, sig, sk, ref, i, x: "neg"
try:
    y = L.rotular_lista({}, None, [], [["r"]], 0, [["n%d" % k] for k in range(40)])
finally:
    L.classificar = orig
checar(len(y["neg"]) == L.K_NEG and y["pos"] == [["r"]] and y["primeira_pos"] is None, "teto de negativas; referência fora da lista ainda é positiva")
its = [("i", [], [], [], k % 5 == 0, None) for k in range(50)]
amo = L.amostrar_buracos(its, random.Random(1), 4)
checar(len(amo) == 4 and all(a[4] for a in amo[:2]), "lote de ranking: metade entre os difíceis")

# ---- escore = o da busca (logp_gen com máscara) e = CE do modelo sem máscara; rótulo real
ts = C24.ler(os.path.join(HOME, "e27", "dados", "cur_val.jsonl"))
t = [x for x in ts if x.get("ordem", 0) >= 2][3]
g = Rk._modelo(GEN)
rot = L.rotular(t, g)
checar("buracos" in rot and all(b["pos"][0] == r for b, r in zip(rot["buracos"], B.H.buracos(B.E.ESBOCOS[E.esboco_de_tokens(t["tokens"])], t["tokens"]))),
       "rótulo real: a peça da referência é a 1ª positiva de cada buraco")
itens, cortes = L.itens_rank([rot], M17.CTX)
m = M.carregar(GEN); m.eval()
fl = F25.Fluxo(g, t); ch = E.esboco_de_tokens(t["tokens"]); f = fl.de4(ch)
dmax = 0.0
for b in rot["buracos"]:
    cs = [c for c in b["pos"] + b["neg"] if L.permitida(L.sig_de(rot), b["pre"], c)]
    if not cs:
        continue
    lg = B.logp_gen(g, fl.ids, fl.sig, f["sk"], f["gul"], b["i"], cs)
    with torch.no_grad():
        s = Tr.escores(m, rot["ids"], b["pre"], cs, L.sig_de(rot))
    dmax = max(dmax, max(abs(a - float(v)) for a, v in zip(lg, s)))
checar(dmax < 1e-3, "escore com máscara = logp_gen da busca (mesmo prefixo guloso)", dmax)
ids, pre, pos, neg, _d, sig = itens[0]
with torch.no_grad():
    s0 = float(Tr.escores(m, ids, pre, [pos[0]])[0])
    x_, y_, peso, pf, pad = M17.lote([(ids, pre + pos[0])])
    lp = torch.log_softmax(m(x_, pf, pad), -1).gather(2, y_[..., None])[..., 0]
    a0 = len(ids) - 1 + len(pre)
    ref_ce = float(lp[0, a0:a0 + len(pos[0])].sum())
checar(abs(s0 - ref_ce) < 1e-4, "escore sem máscara = soma da log-verossimilhança da CE na peça", (s0, ref_ce))

# ---- perda listwise: cai ao otimizar um item; valor = −log massa das positivas
it = max(itens, key=lambda x: len(x[3]))
with torch.no_grad():
    s = Tr.escores(m, it[0], it[1], it[2] + it[3], it[5])
    esperado = float(-(torch.logsumexp(s[:len(it[2])], 0) - torch.logsumexp(s, 0)))
checar(abs(float(Tr.perda_rank(m, it)) - esperado) < 1e-4, "perda = −log(Σ exp positivas / Σ exp todas)")
mm = M.carregar(GEN); mm.train()
for p_ in mm.parameters():
    p_.requires_grad_(True)
opt = torch.optim.SGD(mm.parameters(), lr=0.05)
mm.eval()
l0 = float(Tr.perda_rank(mm, it))
for _ in range(5):
    opt.zero_grad(); Tr.perda_rank(mm, it).backward(); opt.step()
l1 = float(Tr.perda_rank(mm, it))
checar(l1 < l0, "gradiente da perda de ranking reduz a perda", (l0, l1))

# ---- continuar: CE e Rank com os mesmos lotes de CE
with tempfile.TemporaryDirectory() as d:
    from lia_neural import e18_contrato as K
    ex_tr = [(M.codificar(K.contrato_ouro(x), x), x["tokens"]) for x in ts[:64]]
    lotes = {}
    orig_perda = M17.perda

    def espia(nome):
        def f(mod, itens_):
            if mod.training:
                lotes.setdefault(nome, []).append(tuple(len(a) for a, _ in itens_))
            return orig_perda(mod, itens_)
        return f
    try:
        M17.perda = espia("ce")
        a = Tr.continuar(os.path.join(d, "ce"), GEN, ex_tr, {}, semente=5, passos=3, log=lambda s: None)
        M17.perda = espia("rk")
        b = Tr.continuar(os.path.join(d, "rk"), GEN, ex_tr, {}, semente=5, passos=3, log=lambda s: None, rank=itens, rank_val=itens[:3])
    finally:
        M17.perda = orig_perda
    ck = torch.load(os.path.join(d, "rk", "modelo.pt"), weights_only=False)
    checar(lotes["ce"] == lotes["rk"] and len(lotes["ce"]) == 3, "Rank-trio usa os mesmos lotes de CE na mesma ordem que CE-trio")
    checar(a["itens_rank"] == 0 and b["itens_rank"] == len(itens) and ck["rank"] and b["lambda"] == Tr.LAMBDA, "metadados registram ranking e λ")
    checar(b["historico"][0]["val"]["rank_val"] is not None, "validação de ranking registrada (só registro)")

# ---- gates do dev (registros sintéticos)


def reg(id_, cel, grupo, sucs, fas=None):
    fas = fas or {}
    r = {"id": id_, "celula": cel, "grupo": grupo, "sistemas": {}, "execucoes_reais": {}}
    for k, v in sucs.items():
        ac = v or fas.get(k, False)
        r["sistemas"][k] = {"b300": {"sucesso": v, "aceitou": ac}, "seg": 0.1}
    return r


def sis(rk, ce, base, fa_rk=False):
    d = {}
    for s in (1, 2, 3):
        d["SH4-RK29-s%d" % s] = rk; d["SH4-CE29-s%d" % s] = ce; d["SH4-BASE-s%d" % s] = base
    return d, ({"SH4-RK29-s%d" % s: fa_rk for s in (1, 2, 3)} if fa_rk else {})


ra = []
for k in range(40):
    s_, f_ = sis(k % 2 == 0, k % 4 == 0, k % 4 == 0)
    ra.append(reg("a%d" % k, "c%d" % (k % 4), "trio_novo", s_, f_))
rr = []
for k in range(30):
    s_, f_ = sis(True, True, True)
    rr.append(reg("r%d" % k, "f%d" % (k % 3), "in", s_, f_))
G = C.gates_dev(ra, rr)
checar(G["G2"]["passa"] and G["G3"]["passa"] and G["G4"]["passa"] and G["primeiro_reprovado"] is None, "gates passam quando RK29 > CE29 sem perdas", G["primeiro_reprovado"])
ra2 = [reg("a%d" % k, "c%d" % (k % 4), "trio_novo", *sis(k % 4 == 0, k % 4 == 0, k % 4 == 0)) for k in range(40)]
checar(C.gates_dev(ra2, rr)["primeiro_reprovado"] == "G2", "G2 reprova sem ganho sobre CE29")
rr2 = [reg("r%d" % k, "f%d" % (k % 3), "in", *sis(k % 3 != 0, True, True)) for k in range(30)]
checar(C.gates_dev(ra, rr2)["primeiro_reprovado"] == "G3", "G3 reprova com queda de retenção numa família")
ra3 = []
for k in range(40):
    s_, f_ = sis(k % 2 == 0, k % 4 == 0, k % 4 == 0, fa_rk=(k % 2 == 1))
    ra3.append(reg("a%d" % k, "c%d" % (k % 4), "trio_novo", s_, f_))
checar(C.gates_dev(ra3, rr)["primeiro_reprovado"] == "G4", "G4 reprova com falsos aceites acima do BASE")
rp = C.resumo_pos([{"pos": [0, 5], "cob_eq": True}, {"pos": [None, 2], "cob_eq": False}, {"pos": [1, 30], "cob_eq": True}])
checar(rp["top1"] == 1 and rp["top4"] == 3 and rp["fora_da_lista"] == 1 and rp["mediana_pior_posicao"] == 30, "diagnóstico de posição", rp)

# ---- limite rígido de memória (cgroup)
cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E29_LOG=os.path.join(d, "l.log"))
    filho = "import subprocess,sys; subprocess.run([sys.executable,'-c','a=bytearray(500*1024*1024); a[::4096]=bytes(len(a[::4096]))'])"
    x = subprocess.run([sys.executable, "-m", "lia_neural.e29_limite", "--limite-mb", "250", "--nome", "tf", "--", sys.executable, "-c", filho],
                       cwd=cwd, env=env, capture_output=True, text=True)
    checar(x.returncode == 3 and "MORTO_POR_MEMORIA" in x.stderr, "limite: pico num SUBPROCESSO é morto e marcado", x.stderr[-200:])
    pico = "a=bytearray(500*1024*1024); a[::4096]=bytes(len(a[::4096])); print('sobreviveu')"
    x = subprocess.run([sys.executable, "-m", "lia_neural.e29_limite", "--limite-mb", "250", "--nome", "tp", "--", sys.executable, "-c", pico],
                       cwd=cwd, env=env, capture_output=True, text=True)
    checar(x.returncode == 3 and "sobreviveu" not in x.stdout, "limite: pico curto no processo principal é morto", x.stderr[-200:])
    x = subprocess.run([sys.executable, "-m", "lia_neural.e29_limite", "--limite-mb", "250", "--nome", "tn", "--", sys.executable, "-c",
                        "a=bytearray(60*1024*1024); a[::4096]=bytes(len(a[::4096])); import time; time.sleep(2)"],
                       cwd=cwd, env=env, capture_output=True, text=True)
    pic = int(x.stderr.split("pico_grupo ")[1].split()[0]) if "pico_grupo" in x.stderr else 0
    checar(x.returncode == 0 and 55 <= pic < 250, "limite: job normal termina e o pico do grupo é medido", x.stderr[-200:])

# ---- recusas da CLI
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E29_BASE=d)

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e29_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return "recusado" in (x.stdout + x.stderr)
    checar(rodar("rotulos", "--semente", "1"), "rótulos recusados sem G0")
    checar(rodar("treinar", "--braco", "RK29", "--semente", "1"), "treino recusado sem G0")
    _json.dump({"passa": False}, open(os.path.join(d, "c0.json"), "w"))
    checar(rodar("treinar", "--braco", "CE29", "--semente", "1"), "treino recusado com G0 reprovado")
    os.remove(os.path.join(d, "c0.json"))
    _json.dump({"passa": True}, open(os.path.join(d, "c0.json"), "w"))
    checar(rodar("dados_dev"), "dados_dev recusado sem os 6 treinos")
    checar(rodar("avaliar", "--particao", "dev_alvo"), "avaliar recusado sem dados/treinos")
    checar(rodar("avaliar", "--particao", "teste_alvo"), "avaliar holdout recusado sem holdout/congelamento")
    checar(rodar("dados_teste"), "dados_teste recusado sem congelamento")
    _json.dump({"primeiro_reprovado": "G2"}, open(os.path.join(d, "analise_dev.json"), "w"))
    checar(rodar("congelar") and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado com gate reprovado")

print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

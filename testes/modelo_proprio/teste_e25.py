"""Testes do E25 (partições disjuntas por forma; normalização segura por propriedade, incluindo erro e curto-circuito;
deduplicação sem referência; RFT: verificador independente dos visíveis, alvos por buraco e controle S pareado; exemplos com
contrato ouro; cobertura com posição; análise por lista do sistema; bloqueios da rodada 2, do dev, do congelamento e do
holdout). Usa tarefas do treino_novo do E24 (dado de treino)."""
import inspect, json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e17_tarefas as T17, e18_tarefas as T, e19_ranking as Rk, e20_tarefas as E, e21_buracos as H
from lia_neural import e25_tarefas as F, e25_norm as N, e25_rft as RF, e25_fluxo as FX, e25_cli as C, e24_cli as C24

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- partições
fo_pool = {x for _, fo in F.FAM_POOL for x in fo}
fo_dev = {x for (_, fo), _ in F.FAM_DEV_OOD for x in fo}
fo_teste = {x for _, fo in F.FAM_TESTE_OOD for x in fo}
checar(fo_dev == set(F.FORMAS_DEV) and fo_teste == set(F.FORMAS_TESTE), "formas do dev (E23) e do holdout (E24) como registradas")
checar(not (fo_pool & fo_dev) and not (fo_pool & fo_teste) and not (fo_dev & fo_teste), "pool, dev e holdout com formas disjuntas")
n_acum = sum(n for (f, _), n in F.FAM_DEV_OOD if f[0] == "acum")
checar(n_acum >= 60 and all(n >= 25 for _, n in F.FAM_DEV_OOD) and sum(n for _, n in F.FAM_DEV_OOD) == 135, "dev_ood: 135, acum ≥ 60, ≥ 25 por família")
PM = {("acum", False): 1, ("mapa", False): 1, ("conta", False): 1, ("acum", True): 2, ("mapa", True): 2, ("conta", True): 2}
r = random.Random(5)
gerou = {}
for (f, fo) in [x for x, _ in F.FAM_DEV_OOD]:
    for _ in range(800):
        t, m = F.criar(r, f, fo, 0, set(), PM, 1)
        if t:
            gerou[F.nome(f, fo)] = all(F.tracos(t["tokens"])[x] for x in fo)
            break
checar(len(gerou) == len(F.FAM_DEV_OOD) and all(gerou.values()), "dev_ood: cada família gera a forma pedida", gerou)

# ---- normalização: propriedade (mesma saída, inclusive ERRO, em entradas aleatórias)
r = random.Random(7)
env = {"P1": D.T_INT, "P2": D.T_INT, "P3": D.T_INT, "P4": D.T_LIST}
ops_i = ["ADD", "SUB", "MUL", "MIN", "MAX", "MOD", "ABS", "LEN", "SUM"]
ops_b = ["LT", "LE", "GT", "GE", "EQ", "NE", "AND", "OR", "NOT"] + ops_i


def ev(tk, args):
    try:
        return repr(D.executar([["RET", N.arvore(tk)]], args))
    except D.ErroExec:
        return "ERRO"


viol, mudou, n = 0, 0, 0
for k in range(1500):
    tipo = D.T_INT if k % 2 else D.T_BOOL
    try:
        e = T17._rexpr(r, tipo, env, ops_i if tipo == D.T_INT else ops_b, 3)
    except Exception:
        continue
    toks = N.serializar(e) if not isinstance(e, str) else [e]
    nf = N.serializar(N.normal(N.arvore(toks)))
    n += 1
    mudou += nf != toks
    for _ in range(20):
        args = [r.choice([r.randint(-50, 50), r.randint(-10 ** 7, 10 ** 7)]) for _ in range(3)] + [[r.randint(-9, 9) for _ in range(r.randint(0, 4))]]
        if ev(toks, args) != ev(nf, args):
            viol += 1
            break
checar(n > 1000 and viol == 0 and mudou > 100, "normalização preserva a saída (e o erro) em %d expressões aleatórias" % n, (viol, mudou))
a = ["AND", ["LT", "P1", "C3"], ["GT", ["MUL", "P1", "P1"], "C2"]]
checar(N.normal(a)[1] == ["LT", "P1", "C3"], "AND com MUL dentro não é comutado (curto-circuito × erro)")
checar(N.chave(["GT", "P1", "P2"]) == N.chave(["LT", "P2", "P1"]) and N.chave(["ADD", "ADD", "P1", "C2", "X1"]) == N.chave(["ADD", "X1", "ADD", "C2", "P1"]),
       "GT/LT e cadeias de ADD têm a mesma forma normal")
checar(N.chave(["MUL", "MUL", "P1", "P2", "X1"]) != N.chave(["MUL", "P1", "MUL", "P2", "X1"]), "MUL não é reassociado")
lst, nret = N.dedup([["GT", "P1", "P2"], ["P1"], ["LT", "P2", "P1"]])
checar(lst == [["GT", "P1", "P2"], ["P1"]] and nret == 1, "dedup mantém o primeiro de cada forma normal, na ordem dada")
checar('["tokens"]' not in inspect.getsource(N) and '["ocultos"]' not in inspect.getsource(N) and "t[" not in inspect.getsource(N), "normalização não lê referência nem testes")

# ---- RFT
tr = [t for t in C24.ler(os.path.join(C24.E23, "..", "e24", "dados", "treino_novo.jsonl"))[:400] if E.esboco_de_tokens(t["tokens"])][:3]
t = tr[0]
checar(RF.verificado(t, t["tokens"], "x"), "verificador aceita a referência")
src = inspect.getsource(RF.verificado)
checar("e25-rft|" in src and "passa_visiveis" in src and "equivalente" in src, "verificador = visíveis + equivalência em entradas novas com semente própria do RFT")
mut = None
ref_ast = list(t["tokens"])
for i, x in enumerate(ref_ast):
    if x in ("ADD", "SUB"):
        m2 = ref_ast[:i] + [{"ADD": "SUB", "SUB": "ADD"}[x]] + ref_ast[i + 1:]
        if D.valido(m2, *((tuple(t["assinatura"]["tipos"])), t["assinatura"]["ret"])) and not T.equivalente(m2, t["tokens"], (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"]), random.Random(1)):
            mut = m2; break
checar(mut is None or not RF.verificado(t, mut, "x"), "verificador rejeita programa não equivalente")
gen = Rk._modelo(C24.GEN24[1])
am = RF.amostrar(gen, t, k=8, semente=1)
sk = E.ESBOCOS[E.esboco_de_tokens(t["tokens"])]
checar(len(am["buracos"]) == len(H.buracos(sk, t["tokens"])) and am["distintos"] >= 1, "amostragem: um registro por buraco do esboço da referência")
falso = {"id": t["id"], "buracos": [{"aceitas": {}, "ref_amostrada": False} for _ in am["buracos"]], "programas": []}
ref = H.buracos(sk, t["tokens"])
falso["buracos"][0]["aceitas"] = {" ".join(ref[0]): 3}
alv = RF.alvos_r(t, falso)
checar(alv == [t["tokens"]], "alvo R: referência com o buraco trocado pela peça aceita (aqui a própria referência)")
ex = RF.exemplos([(t, alv[0])], 1)
checar(len(ex) == 1 and ex[0][1] == t["tokens"], "exemplos: contrato ouro da tarefa, alvo do braço")
y = RF.rendimento([falso])
checar(y["buracos_aceitos"] == 1 and y["buracos"] == len(ref), "rendimento por buraco")

# ---- cobertura com posição
fl = FX.Fluxo(gen, t)
cp = FX.cobertura_pos(fl, "f4")
f = fl.de4(E.esboco_de_tokens(t["tokens"]))
checar(len(cp["pos"]) == len(ref) and all(p is None or p < len(l) for p, l in zip(cp["pos"], f["f4"])) and "f4n" in f,
       "cobertura com posição em F4 e F4n montada")
checar(all(len(a) == len(b) - k for a, b, k in zip(f["f4n"], f["f4"], f["n_dedup"])), "F4n = F4 menos os retirados")

# ---- análise
regs = [{"celula": "x", "cob": {"cob_eq": False}, "cob4_E24": {"cob_eq": True}, "cob4_R": {"cob_eq": False},
         "sistemas": {"SH4-E24-s1": {"b300": {"sucesso": True, "aceitou": True}}, "SH4-R-s1": {"b300": {"sucesso": False, "aceitou": True}}}}]
checar(C._lista("SH4n-R-s1") == "cob4_R" and C._lista("A0-s1") == "cob" and C._lista("centro") == "cob4_E24", "cada sistema usa a cobertura da sua lista")
checar(C.encontrabilidade(regs, "SH4-E24-s1")["achadas"] == 1 and C.encontrabilidade(regs, "SH4-R-s1")["cobertas"] == 0 and
       C.falsos_aceites(regs, "SH4-R-s1") == 1, "encontrabilidade e falsos aceites por sistema")

# ---- bloqueios
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E25_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e25_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return "recusado" in (x.stdout + x.stderr)
    checar(rodar("dados_dev"), "dados_dev recusado sem os geradores finais")
    checar(rodar("treinar", "--braco", "R", "--rodada", "2", "--semente", "1"), "rodada 2 recusada sem o critério")
    checar(rodar("dados_teste"), "dados_teste recusado sem congelamento")
    checar(rodar("avaliar", "--particao", "teste_ood"), "avaliar holdout recusado sem holdout gerado")
    json.dump({"C1": {"passa": True}, "C2": {"passa": False}, "escolhas": {}, "primeiro_reprovado": "C2"}, open(os.path.join(d, "analise_dev.json"), "w"))
    checar(rodar("congelar") and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado se C2 falha")
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

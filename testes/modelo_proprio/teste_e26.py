"""Testes do E26 (matriz de células e partições por ordem de composição; células impossíveis; classificação a partir dos
tokens; teste discriminante da peça-alvo; estrutura abstrata; verificador independente do C1; treino por passos fixos;
braços R/S com a mesma exposição; análise: C2–C5, agregado nas sementes, roteador observável; bloqueios)."""
import inspect, json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e17_tarefas as T17, e18_tarefas as T, e18_modelo as M, e18_contrato as K
from lia_neural import e26_tarefas as F, e26_cli as C, e26_treino as Tr, e24_cli as C24

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- matriz e partições
todas, poss = F.celulas(True), F.celulas()
checar(len(todas) == 66 and len(poss) == 53, "66 células na matriz, 53 possíveis", (len(todas), len(poss)))
checar(len(F.CEL_TREINO) == 27 and len(F.CEL_DEV) == 20 and len(F.CEL_TESTE) == 6, "27 de treino, 20 de dev, 6 de holdout")
checar(all(F.ordem(c) <= 1 for c in F.CEL_TREINO) and all(F.ordem(c) == 2 for c in F.CEL_DEV) and all(F.ordem(c) == 3 for c in F.CEL_TESTE),
       "treino = ordem ≤ 1, dev = ordem 2, holdout = ordem 3")
checar(not (set(F.CEL_TREINO) & set(F.CEL_DEV)) and not (set(F.CEL_DEV) & set(F.CEL_TESTE)), "partições de células disjuntas")
niv = {("G", g) for c in F.CEL_TREINO for g in [c[1]] if g in F.G_ACUM} | {("U", c[2]) for c in F.CEL_TREINO if c[2] != "u"} | \
    {("P", 1) for c in F.CEL_TREINO if c[3]}
checar(niv == {("G", g) for g in F.G_ACUM} | {("U", "c"), ("U", "cc"), ("P", 1)}, "toda peça não trivial aparece sozinha no treino")
pares_dev = {(c[0], c[1] in F.G_ACUM, c[2] != "u", c[3] == 1) for c in F.CEL_DEV}
checar(all(sum(x[1:]) == 2 for x in pares_dev), "dev só combina pares de peças")
checar(F.de_nome(F.nome(("conta", "has", "u", 1))) == ("conta", "has", "u", 1), "nome <-> célula")

# ---- geração: cada célula possível gera a célula pedida; impossíveis não geram
r = random.Random(11)
gerou, abst = {}, {}
for cel in poss:
    for _ in range(1500):
        t, m = F.criar(r, cel, r.choice([0, 1]), set())
        if t:
            gerou[F.nome(cel)] = F.celula_de(t["tokens"]) == cel and t["celula_e26"] == F.nome(cel) and t["ordem"] == F.ordem(cel)
            break
checar(len(gerou) == len(poss) and all(gerou.values()), "cada célula possível gera tarefa classificada nela", [k for k in map(F.nome, poss) if not gerou.get(k)])
inv = 0
for cel in [c for c in todas if not F.possivel(c) and c[1] != "has"]:
    for _ in range(60):
        try:
            ast, sig = F.gerar(r, cel)
        except T17._Falha:
            continue
        inv += D.valido(T.canon(T17.serializar(ast)), *sig)
checar(inv == 0, "células impossíveis por profundidade não produzem programa válido", inv)

# ---- classificação e estrutura abstrata
ast = [["SET_D", "D1", "EMPTYD"], ["FOR", "X1", "P1", [["IF", ["NOT", ["HAS", "D1", "X1"]], [["DSET", "D1", "X1", ["ADD", ["DGET", "D1", "X1"], "C1"]]], []]]], ["RET", "D1"]]
sig = ((D.T_LIST,), D.T_DICT)
checar(F.celula_de(T.canon(T17.serializar(ast))) == ("conta", "has", "u", 0), "guarda 'não é chave' -> conta|has")
checar(F.abstrata(["SET_I", "I1", "C3", "ADD", "P2", "X1"]) == ("SET_I", "I", "C", "ADD", "P", "X"), "estrutura abstrata ignora nomes e constantes")

# ---- teste discriminante
inocua = [["SET_I", "I1", "C0"], ["FOR", "X1", "P1", [["IF", ["EQ", "X1", "X1"], [["SET_I", "I1", ["ADD", "I1", "X1"]]], []]]], ["RET", "I1"]]
sg = ((D.T_LIST,), D.T_INT)
vis = [[[1, 2, 3]], [[4, -1]], [[0]], [[5, 5, 5]]]
checar(F.discriminante(inocua, sg, vis) == (False, "inocua_guarda"), "guarda sempre verdadeira é rejeitada")
util = [["SET_I", "I1", "C0"], ["FOR", "X1", "P1", [["IF", ["GT", "X1", "C2"], [["SET_I", "I1", ["ADD", "I1", "X1"]]], []]]], ["RET", "I1"]]
checar(F.discriminante(util, sg, vis) == (True, None), "guarda que filtra é aceita")
cham = [["SET_I", "I1", "C0"], ["FOR", "X1", "P1", [["SET_I", "I1", ["ADD", "I1", ["ABS", ["ADD", "X1", "C1"]]]]]], ["RET", "I1"]]
checar(F.discriminante(cham, sg, [[[1, 2]], [[3]], [[0, 4]], [[2]]])[0] is False, "chamada inócua nos visíveis (ABS de positivo) é rejeitada")
checar(F.discriminante(cham, sg, [[[-5, 2]], [[3]], [[0, 4]], [[2]]])[0] is True, "chamada que muda a saída nos visíveis é aceita")

# ---- verificador independente (C1)
tc = None
for _ in range(2000):
    tc, _m = F.criar(r, ("acum", "cmp", "u", 0), 0, set())
    if tc:
        break
checar(C.verificar_indep(tc, tc["tokens"], "x"), "verificador independente aceita a referência")
sg2 = (tuple(tc["assinatura"]["tipos"]), tc["assinatura"]["ret"])
mut = None
for i, x in enumerate(tc["tokens"]):
    if x in ("LT", "LE", "GT", "GE"):
        m2 = tc["tokens"][:i] + [{"LT": "GE", "LE": "GT", "GT": "LE", "GE": "LT"}[x]] + tc["tokens"][i + 1:]
        if D.valido(m2, *sg2):
            mut = m2; break
checar(mut is None or not C.verificar_indep(tc, mut, "x"), "verificador independente rejeita guarda invertida")
src = inspect.getsource(C.verificar_indep)
checar("e26-indep|" in src and "N_INDEP" in src and C.N_INDEP == 3000, "verificador do C1: semente própria e 3 000 entradas")
checar('[(t, t["tokens"])] * len(alvos)' in inspect.getsource(C._pares), "braço S: referência repetida tantas vezes quanto os alvos de R")

# ---- treino por passos fixos
with tempfile.TemporaryDirectory() as d:
    ts = C24.ler(os.path.join(C24.DADOS18, "val_id.jsonl"))[:40]
    ex = [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ts]
    meta = Tr.continuar(os.path.join(d, "x"), C.GEN_BASE[1], ex, {"v": ex[:8]}, semente=1, passos=3, log=lambda s: None)
    checar(meta["passos"] == 3 and meta["motivo"] == "passos" and meta["sha_inicial"] == C24._sha(C.GEN_BASE[1]),
           "treino para no número fixo de passos e registra o ponto de partida")

# ---- análise (registros sintéticos, 3 sementes)


def reg(cel, suc, ac=None):
    ac = ac or {}
    return {"celula": cel, "sistemas": {k: {**{"b%d" % o: {"sucesso": v, "aceitou": v or ac.get(k, False)} for o in (10, 50, 100, 300)},
                                            "top1": ["acum", []] if "A0" in k else None, "seg": 1.0} for k, v in suc.items()}}


S3 = (1, 2, 3)
regs = []
for i in range(30):
    regs.append(reg("acum|g=cmp|u=c|p=0", {**{"A0-s%d" % s: False for s in S3}, **{"SH4-BASE-s%d" % s: False for s in S3},
                                          **{"SH4-S-s%d" % s: i % 3 == 0 for s in S3}, **{"SH4-R-s%d" % s: i % 2 == 0 for s in S3}},
                    {"SH4-R-s1": True}))
p = C.comparar_pool(regs, lambda r, s: C.suc(r, C._nome("R", s)) - C.suc(r, C._nome("S", s)))
checar(p["n"] == 30 and abs(p["dif_pp"] - 100 * (15 - 10) / 30) < 0.2, "R−S agregado nas sementes", p)
c5 = C.avaliar_c5(regs, lambda s: C._nome("R", s))
checar(abs(c5["fa_entre_aceitos"]["sistema"] - 15 / (45 + 15)) < 1e-3 and c5["fa_entre_aceitos"]["BASE"] is None,
       "falsos aceites entre aceitos, agregados nas sementes")
t = C.tabela(regs)["SH4-R-s1"]
checar(t["falsos_aceites"] == 15 and t["aceitos"] == 30 and t["fa_por_tarefa"]["frac"] == 0.5, "tabela: as duas métricas de falsos aceites")
c2 = C.avaliar_c2(regs, "R")
checar(c2["por_corpo"]["acum"]["media"] == 0.5 and c2["passa"], "C2: taxa por corpo (média nas sementes) e ganho sobre BASE")
rot = C.roteador(regs, "R")
checar(rot == {json.dumps(["acum", []]): "R"}, "roteador usa só o esboço top-1 observável")
C.aplicar_roteador(regs, {json.dumps(["acum", []]): "A0"}, "R")
checar(all(r["sistemas"]["ROT-s1"]["b300"]["sucesso"] is False for r in regs), "roteador aplicado escolhe o sistema da tabela")
checar('["tokens"]' not in inspect.getsource(C.roteador) and "celula" not in inspect.getsource(C.roteador), "roteador não lê referência nem rótulo da célula")

# ---- D1: famílias de retenção no formato (corpo, mods) do gerador in-dist
checar(len(F.FAM_RET) == 9 and all(isinstance(c, str) and isinstance(ms, tuple) for c, ms in F.FAM_RET),
       "FAM_RET = 9 famílias (corpo, mods)")
_r = random.Random(7)
_ok = 0
for _f in F.FAM_RET:
    for _ in range(400):
        _t, _m = F.criar_in(_r, _f, _r.choice([0, 1]), set())
        if _t:
            _ok += 1
            break
checar(_ok == 9, "gerador de retenção produz tarefa em cada família", _ok)

# ---- bloqueios
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E26_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e26_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return "recusado" in (x.stdout + x.stderr)
    checar(rodar("amostrar", "--semente", "1", "--conjunto", "curriculo"), "amostrar recusado sem C0")
    json.dump({"passa": True}, open(os.path.join(d, "c0.json"), "w"))
    checar(rodar("treinar", "--braco", "R", "--semente", "1"), "treino R recusado sem C1")
    checar(rodar("dados_dev"), "dados_dev recusado sem os braços treinados")
    checar(rodar("dados_teste"), "dados_teste recusado sem congelamento")
    checar(rodar("avaliar", "--particao", "teste_comb"), "avaliar holdout recusado sem holdout gerado")
    json.dump({"escolha": None, "escolhas": {}}, open(os.path.join(d, "analise_dev.json"), "w"))
    checar(rodar("congelar") and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado sem sistema aprovado")
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

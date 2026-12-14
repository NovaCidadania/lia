"""Testes do E28 (busca sobre programas completos com orçamento registrado: semelhança/sinal, orçamento que conta e
registra cada execução e continua após o 1º aceite, melhor-primeiro, ordem aleatória, critério do C1, gates do dev,
monitor de memória e recusas da CLI)."""
import json as _json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e22_busca as B, e28_busca as Z, e28_cli as C

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- semelhança e sinal
checar(Z.semelhanca(5, 5) == 1.0 and Z.semelhanca(None, 5) == 0.0 and Z.semelhanca(True, 1) == 0.0, "semelhança: igual 1, erro 0, tipo diferente 0")
checar(0 < Z.semelhanca(14, 17) < 1 and Z.semelhanca(14, 17) > Z.semelhanca(4, 17), "semelhança de int decresce com a distância")
checar(Z.semelhanca({1: 2, 3: 4}, {1: 2, 3: 4}) == 1.0 and abs(Z.semelhanca({1: 2}, {1: 2, 3: 4}) - 0.5) < 1e-9, "dict: média na união das chaves")
checar(abs(Z.semelhanca([1, 2], [1, 2, 3]) - 2 / 3) < 1e-9 and Z.semelhanca([], []) == 1.0, "list: média por posição no maior comprimento")
tr = [(5, 5, True), (3, 4, False), (None, 4, False), (4, 4, True)]
checar(Z.sinal("ex", tr) == 0.5, "sinal ex = fração dos exemplos que passam")
checar(0.5 < Z.sinal("dens", tr) < 0.75, "sinal dens entre ex e 1 quando há saída próxima", Z.sinal("dens", tr))


# ---- orçamento registrado
class ExFalso:
    """programa = tupla de índices; passa se igual ao alvo; acertos = número de posições certas (até 4)"""

    def __init__(self, alvos, n_ex=4):
        self.alvos, self.n_ex, self.chamadas = [tuple(a) for a in alvos], n_ex, 0

    def rodar(self, toks):
        self.chamadas += 1
        k = tuple(toks)
        if k in self.alvos:
            return True, self.n_ex, [(1, 1, True)] * self.n_ex
        best = max(sum(a == b for a, b in zip(k, al)) for al in self.alvos)
        ac = min(self.n_ex - 1, best)
        return False, ac, [(1, 1, True)] * ac + [(0, 1, False)] * (self.n_ex - ac)


ex = ExFalso([("a",), ("c",)])
orc = Z.OrcamentoReg(ex, 4)
orc.rotulo = "r"
exc = None
try:
    for p in (["a"], ["b"], ["a"], ["c"], ["d"], ["e"]):
        orc.executar(p)
except B.Esgotado as e:
    exc = e
checar(isinstance(exc, B.Esgotado) and orc.n == 4, "orçamento: repetido não conta; esgota em T execuções", orc.n)
checar(orc.aceito == (1, ["a"]) and [n for n, _ in orc.aceitos] == [1, 3], "aceitar não encerra; aceitos com posição", orc.aceitos)
checar(len(orc.seq) == 4 and orc.seq[0] == "r", "cada execução fica registrada na sequência")


# ---- melhor-primeiro sobre um fluxo falso (montar = tupla de escolhas; validade simulada)
class FlFalso:
    def __init__(self, t, listas, invalidos=()):
        self.t, self._l, self.inval = t, listas, set(invalidos)

    def de(self, ch):
        return self._l.get(ch)


class PontFalso:
    def __init__(self, fl):
        self.fl = fl

    def escores(self, tipo, obj, ch, i, lista="cands"):
        n = len(self.fl.de(ch)["cands"][i])
        return [-float(j) for j in range(n)]                        # ordem do gerador = ordem da lista


def com_fakes(fn):
    v0, m0, c0 = B.valido, Z.H.montar, B.correto
    B.valido = lambda fl, toks: tuple(toks) not in fl.inval
    Z.H.montar = lambda sk, es: list(es)
    B.correto = lambda t, toks: True
    try:
        return fn()
    finally:
        B.valido, Z.H.montar, B.correto = v0, m0, c0


cands = [["x%d" % j for j in range(40)], ["y%d" % j for j in range(40)], ["z%d" % j for j in range(40)]]
fl = FlFalso({"id": "t1", "exemplos": []}, {("acum", ()): {"sk": None, "cands": cands}})
ordem = [("acum", ())]; base = {("acum", ()): 0.0}
alvo = ("x12", "y0", "z9")
x, ac, seq = com_fakes(lambda: Z.melhor_primeiro(fl, ExFalso([alvo]), PontFalso(fl), ordem, base, ("gen", None), "ex"))
checar(x["b300"]["aceitou"] and x["b300"]["execucoes"] <= 300, "BF-ex acha alvo fundo (12 e 9) quando cada buraco certo sobe o sinal", x["b300"])
pos = x["b300"]["execucoes"]
checar(seq[0] == [0, [0, 0, 0]] and all(isinstance(s, list) for s in seq), "sequência começa pela raiz gulosa e grava (esboço, índices)", seq[:2])
x2, _, seq2 = com_fakes(lambda: Z.melhor_primeiro(fl, ExFalso([alvo]), PontFalso(fl), ordem, base, ("gen", None), "ex", T_=20))
checar(not x2["b300"]["aceitou"] and x2["execucoes_total"] == 20 and len(seq2) == 20, "BF respeita o orçamento", x2["execucoes_total"])
fl_inv = FlFalso({"id": "t2", "exemplos": []}, {("acum", ()): {"sk": None, "cands": cands}}, invalidos=[("x1", "y0", "z0")])
x3, _, seq3 = com_fakes(lambda: Z.melhor_primeiro(fl_inv, ExFalso([("x2", "y0", "z0")]), PontFalso(fl_inv), ordem, base, ("gen", None), "ex"))
checar(x3["b300"]["aceitou"] and [0, [1, 0, 0]] not in seq3, "inválido não é executado e passa adiante", seq3[:6])
x4, _, _ = com_fakes(lambda: Z.melhor_primeiro(fl, ExFalso([alvo]), PontFalso(fl), ordem, base, ("gen", None), "ex"))
checar(x4["b300"]["execucoes"] == pos, "BF é determinístico")

# ---- ordem aleatória: mesmo conjunto da estática, ordem fixa por semente
fl2 = FlFalso({"id": "t3", "exemplos": []}, {("acum", ()): {"sk": None, "cands": [["a0", "a1", "a2"], ["b0", "b1"]]}})
x5, _, s5 = com_fakes(lambda: Z.aleatoria(fl2, ExFalso([("zz",)]), PontFalso(fl2), ordem, base, None, semente="k"))
x6, _, s6 = com_fakes(lambda: Z.aleatoria(fl2, ExFalso([("zz",)]), PontFalso(fl2), ordem, base, None, semente="k"))
checar(len(s5) == 6 and sorted(map(str, s5)) == sorted(str([0, [i, j]]) for i in range(3) for j in range(2)), "RND percorre o conjunto do feixe", s5)
checar(s5 == s6, "RND: ordem fixa por tarefa e semente")


# ---- C1
def reg(id_, cel, sucs, rep=True):
    """sucs: {busca: [s1, s2, s3]} sucesso @300"""
    r = {"id": id_, "celula": cel, "particao_e27": "dev_alvo", "reproduz": {s: rep for s in (1, 2, 3)}, "sistemas": {}}
    for nome in C.BUSCAS:
        for s in (1, 2, 3):
            v = bool(sucs.get(nome, [0, 0, 0])[s - 1])
            r["sistemas"]["%s-SFT27-s%d" % (nome, s)] = {"b%d" % o: {"aceitou": v, "sucesso": v, "execucoes": 1} for o in B.ORCAMENTOS}
            r["sistemas"]["%s-SFT27-s%d" % (nome, s)].update({"seg": 0.1, "proposto_correto": {"b%d" % o: v for o in B.ORCAMENTOS}})
    return r


regs = [reg("a%d" % i, "c%d" % (i % 2), {"SH4": [1, 0, 0], "BFex": [1, 1, 1], "SH4m8": [1, 1, 0]}) for i in range(20)]
t1 = C.tabela_c1(regs)
checar(t1["escolhida"] == "BFex" and t1["passa"] and t1["escolha"] == "BFex", "C1 escolhe a candidata com mais sucessos e segue se ≥ +3 pp", t1["escolhida_menos_SH4"])
regs2 = [reg("b%d" % i, "c", {"SH4": [1, 1, 1], "BFex": [1, 1, 1]}) for i in range(20)]
t2 = C.tabela_c1(regs2)
checar(t2["escolha"] is None and not t2["passa"], "C1 para se a melhor candidata não supera a SH4 por +3 pp")
regs3 = [reg("c%d" % i, "c", {"SH4m8": [1, 0, 0], "SH4m16": [1, 0, 0]}) for i in range(10)]
checar(C.tabela_c1(regs3)["escolhida"] == "SH4m8", "C1: empate fica com a 1ª candidata da lista registrada")


# ---- gates do dev
def regd(id_, cel, grupo, sucs, fas=None):
    fas = fas or {}
    r = {"id": id_, "celula": cel, "grupo": grupo, "sistemas": {}}
    for nome, v in sucs.items():
        for s in (1, 2, 3):
            sv, fv = bool(v[s - 1]), bool(fas.get(nome, [0, 0, 0])[s - 1])
            r["sistemas"]["%s-s%d" % (nome, s)] = {"b300": {"aceitou": sv or fv, "sucesso": sv, "execucoes": 1}}
    return r


ra = [regd("d%d" % i, "c%d" % (i % 3), "trio", {"BFex-SFT27": [1, 1, 1] if i % 2 else [0, 0, 0], "SH4-SFT27": [0, 0, 0], "SH4-BASE": [0, 0, 0]}) for i in range(30)]
rr = [regd("r%d" % i, "f%d" % (i % 3), "in", {"BFex-SFT27": [1, 1, 1], "SH4-SFT27": [1, 1, 1], "SH4-BASE": [1, 1, 1]}) for i in range(18)]
g = C.gates_dev(ra, rr, "BFex")
checar(g["G1"]["passa"] and g["G2"]["passa"] and g["G3"]["passa"] and g["primeiro_reprovado"] is None, "gates do dev passam no caso bom", g["primeiro_reprovado"])
ra_f = [regd("e%d" % i, "c", "trio", {"BFex-SFT27": [1, 1, 1], "SH4-SFT27": [1, 1, 1], "SH4-BASE": [0, 0, 0]}, {"BFex-SFT27": [0, 0, 0]}) for i in range(10)] + \
       [regd("f%d" % i, "c", "trio", {"BFex-SFT27": [0, 0, 0], "SH4-SFT27": [0, 0, 0], "SH4-BASE": [0, 0, 0]}, {"BFex-SFT27": [1, 1, 1]}) for i in range(10)]
g2 = C.gates_dev(ra_f, rr, "BFex")
checar(not g2["G1"]["passa"] and g2["primeiro_reprovado"] == "G1", "G1 reprova sem ganho sobre a SH4 e é o 1º reprovado")
checar(not g2["G3"]["passa_i"] and not g2["G3"]["passa_ii"], "G3 vê falsos aceites a mais nas duas métricas")

# ---- monitor de memória
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e28_monitor", "--limite-mb", "150", "--", sys.executable, "-c",
                        "import time; a = bytearray(400 * 1024 * 1024); a[::4096] = b'x' * len(a[::4096]); time.sleep(5)"],
                       cwd=cwd, env=env, capture_output=True, text=True)
    checar(x.returncode == 3 and "MORTO_POR_MEMORIA" in x.stderr, "monitor mata o job acima do limite", x.stderr[-200:])
    y = subprocess.run([sys.executable, "-m", "lia_neural.e28_monitor", "--", sys.executable, "-c", "print(1)"],
                       cwd=cwd, env=env, capture_output=True, text=True)
    checar(y.returncode == 0 and "MEDIDO" in y.stderr and "pico" in y.stderr, "monitor mede o pico e devolve o código do job")

# ---- recusas da CLI
with tempfile.TemporaryDirectory() as d:
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
    env = dict(os.environ, LIA_E28_BASE=d)

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e28_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return "recusado" in (x.stdout + x.stderr)
    checar(rodar("dados_dev"), "dados_dev recusado sem C1")
    checar(rodar("avaliar", "--particao", "dev_alvo"), "avaliar recusado sem C1")
    _json.dump({"escolha": None}, open(os.path.join(d, "c1.json"), "w"))
    checar(rodar("dados_dev"), "dados_dev recusado se o C1 não escolheu busca")
    os.remove(os.path.join(d, "c1.json"))
    _json.dump({"escolha": "BFex"}, open(os.path.join(d, "c1.json"), "w"))
    checar(rodar("avaliar", "--particao", "dev_alvo"), "avaliar dev recusado sem C0")
    checar(rodar("avaliar", "--particao", "teste_alvo"), "avaliar holdout recusado sem congelamento")
    checar(rodar("dados_teste"), "dados_teste recusado sem congelamento")
    _json.dump({"primeiro_reprovado": "G1", "busca_X": "BFex"}, open(os.path.join(d, "analise_dev.json"), "w"))
    checar(rodar("congelar") and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado com gate reprovado")

print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

"""Testes do E27 (checagem de ambiguidade entre aceitos V: orçamento contínuo, agrupamento por saídas sem rótulo, regras
V-abs/V-maj por nível, critério do C1)."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e17_tarefas as T17, e18_tarefas as T, e22_busca as B
from lia_neural import e26_tarefas as F, e27_amb as V

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- orçamento contínuo
class ExFalso:
    def __init__(self, passam):
        self.passam = passam

    def rodar(self, toks):
        p = tuple(toks) in self.passam
        return p, 4 if p else 0, None


passam = {("a",), ("c",), ("d",)}
orc = V.OrcamentoContinuo(ExFalso(passam), 10)
exc = None
try:
    for p in (["a"], ["b"], ["a"], ["c"], ["d"]):
        orc.executar(p)
except Exception as e:
    exc = e
checar(exc is None, "aceitar não encerra a busca (sem exceção Aceito)", exc)
checar(orc.aceito == (1, ["a"]) and orc.aceitos == [(1, ["a"]), (3, ["c"]), (4, ["d"])], "aceitos com posição; repetido não conta", orc.aceitos)
orc = V.OrcamentoContinuo(ExFalso({(str(i),) for i in range(20)}), 300)
n = 0
try:
    for i in range(20):
        orc.executar([str(i)]); n += 1
except B.Esgotado:
    pass
checar(len(orc.aceitos) == V.MAX_ACEITOS and n == V.MAX_ACEITOS, "para ao juntar MAX_ACEITOS aceitos")
orc = V.OrcamentoContinuo(ExFalso(set()), 3)
try:
    for i in range(5):
        orc.executar([str(i)])
except B.Esgotado:
    pass
checar(orc.n == 3, "respeita o orçamento T")

# ---- iterativa_continua restaura o módulo de busca mesmo com erro
o0, r0 = B.Orcamento, B._resultado
try:
    V.iterativa_continua(None)
except Exception:
    pass
checar(B.Orcamento is o0 and B._resultado is r0, "iterativa_continua restaura Orcamento/_resultado")

# ---- agrupamento e regras numa tarefa gerada (conta|has)
r = random.Random(5)
t = None
for _ in range(3000):
    t, _m = F.criar(r, ("conta", "dget", "u", 0), 0, set())
    if t:
        break
checar(t is not None, "tarefa conta|dget gerada")
sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
ref = list(t["tokens"])
ast = D.analisar(ref, *sig)
loop = next(s for s in ast if s[0] == "FOR")
cond = loop[3][0][1]
mut = T.canon(T17.serializar([F._subst_eq(s, cond, "TRUE") if s is loop else s for s in ast]))
checar(mut != ref, "mutante (guarda -> TRUE) difere da referência")
gs = V.grupos(t, [ref, list(ref), mut])
checar(gs == [[0, 1], [2]], "agrupa por saídas sem rótulo: iguais juntos, mutante à parte", gs)
xs1, _ = V.entradas_amb(t)
xs2 = T17.entradas(random.Random("e22-aval|" + t["id"]), sig[0], V.N_AMB)
checar(xs1 != xs2 and len(xs1) == V.N_AMB, "entradas sem rótulo com semente própria (≠ avaliação)")

ac = [(5, mut), (40, ref)]
checar(V.decidir(t, ac, None, 300)[0] == mut, "sem V: o 1º aceite")
checar(V.decidir(t, ac, "abs", 300)[0] is None, "V-abs: dois grupos -> abstenção")
checar(V.decidir(t, ac, "abs", 10)[0] == mut, "V-abs no nível 10: só o aceite com posição ≤ 10 conta")
ac3 = [(5, mut), (40, ref)]
checar(V.decidir(t, [(5, mut), (40, ref), (41, ref)], "maj", 300)[0] == ref, "V-maj: o maior grupo vence")
checar(V.decidir(t, ac3, "maj", 300)[0] == mut, "V-maj: empate fica com o grupo do 1º aceite")
checar(V.decidir(t, [], "abs", 300) == (None, 0, 0), "sem aceitos: nada aceito")
rv = V.resultado_v(t, ac3, "abs", 300)
checar(rv["b10"]["aceitou"] and not rv["b300"]["aceitou"] and rv["b300"]["abstencao"] and rv["b300"]["grupos"] == 2,
       "resultado_v por nível com abstenção", rv)
checar(V.resultado_v(t, [(7, ref)], None, 300)["b300"]["sucesso"] and not V.resultado_v(t, [(7, mut)], None, 300)["b300"]["sucesso"],
       "sucesso = equivalência com a referência (só na avaliação)")

# ---- critério do C1 (tabela com resultado_v substituído)
orig = V.resultado_v


def falso_rv(t_, aceitos, regra, execucoes):
    # aceitos codificados: [("ok"|"fa"|"amb_ok"|"amb_fa")]
    tag = aceitos[0]
    if regra is None:
        a, s = tag != "nada", tag in ("ok", "amb_ok")
    elif regra == "abs":
        a, s = tag in ("ok", "fa"), tag == "ok"
    else:
        a, s = tag != "nada", tag in ("ok", "amb_ok", "amb_fa")
    return {"b300": {"aceitou": a, "sucesso": a and s, "abstencao": tag != "nada" and not a, "exec_sem_rotulo": 0,
                     "grupos": 2 if tag.startswith("amb") else 1}}


V.resultado_v = falso_rv
try:
    regs = [{"id": "x", "sistemas": {"S1": {"aceitos": [tag], "execucoes": 300}}} for tag in ["ok"] * 90 + ["fa"] * 5 + ["amb_fa"] * 10 + ["amb_ok"] * 2]
    tb = V.tabela_c1(regs, {"x": None})
finally:
    V.resultado_v = orig
checar(tb["sem_v"]["total"]["falsos"] == 15 and tb["abs"]["total"]["falsos"] == 5 and tb["abs"]["total"]["acertos_perdidos"] == 2,
       "tabela do C1 conta falsos e acertos perdidos", tb["abs"]["total"])
checar(tb["abs"]["passa"] and tb["maj"]["passa"] and tb["escolha"] == "maj", "C1 escolhe a regra que passa com maior redução", (tb["abs"]["reducao_fa_rel"], tb["maj"]["reducao_fa_rel"]))

# ---- famílias, variantes e partições (e27_tarefas)
from lia_neural import e27_tarefas as G, e27_cli as C, e20_tarefas as E
checar(len(G.ALVO_A) == 2 and len(G.ALVO_B) == 5 and len(G.RESERVA) == 2, "7 células-alvo e 2 reservadas ao holdout")
checar(all(c in F.CEL_TESTE for c in G.RESERVA) and not (set(G.RESERVA) & set(G.ALVO)), "reservadas são trios do E26 fora do treino")
checar(len(G.CEL_OOD) == 15 and not (set(G.CEL_OOD) & set(G.ALVO)) and all(F.ordem(c) == 2 for c in G.CEL_OOD), "dev_ood: 15 pares do E26 que não são alvo")
checar(not (set(G.CEL_OOD) & set(G.CEL_BASE)) and not (set(G.RESERVA) & set(G.CEL_BASE)), "células do dev_ood e do holdout fora das células de treino")
checar(len(G.VAR_EXTRA) == 3 and all(F.ordem(c) == 1 for c in G.VAR_EXTRA), "3 células extras (composta/aninhada) de ordem 1", G.VAR_EXTRA)
checar(G.variantes(("acum", "-", "c", 1)) == ("simples",) and len(G.variantes(("conta", "dget", "u", 0))) == 4
       and len(G.variantes(("acum", "g", "c", 1))) == 3, "variantes por tipo de guarda")
r = random.Random(27)
ger = {}
for cel in G.ALVO + G.RESERVA:
    for var in G.variantes(cel):
        for _ in range(3000):
            tt, m = G.criar(r, cel, var, 0, set())
            if tt:
                ger[(cel, var)] = tt
                break
checar(len(ger) == sum(len(G.variantes(c)) for c in G.ALVO + G.RESERVA), "cada célula-alvo/reservada gera cada variante",
       [(F.nome(c), v) for c in G.ALVO + G.RESERVA for v in G.variantes(c) if (c, v) not in ger])
checar(all(G.celula_de(tt["tokens"]) == c and tt["variante"] == v and tt["familia_alvo"] == G.familia(c) for (c, v), tt in ger.items()),
       "classificação pelos tokens devolve a célula (guarda composta reduzida à parte que lê o acumulador)")
comp = [tt for (c, v), tt in ger.items() if v == "composta"]
checar(comp and all(any(x in tt["tokens"] for x in ("AND", "OR")) for tt in comp), "variante composta tem AND/OR")
checar(all(G.reduzir_composta(tt["tokens"])[1] for tt in comp) and not G.reduzir_composta(ger[(G.ALVO_A[0], "simples")]["tokens"])[1],
       "reduzir_composta só age em guarda composta")
fm = ger[(("conta", "dget", "u", 0), "forma")]
checar("DGET" in fm["tokens"], "variante forma de dget usa DGET")
tt = None
for _ in range(3000):
    tt, m = G.criar(r, G.ALVO_A[1], "simples", 0, set(), ret_aninhado=True)
    if tt:
        break
checar(tt is not None and C._ret_profundo(tt["tokens"]) and tt["ret_aninhado"], "ret_aninhado gera retorno profundo com o acumulador")
checar(not any(C._ret_profundo(x["tokens"]) for (c, v), x in ger.items() if c in G.ALVO_A), "sem ret_aninhado, FA-A não tem retorno profundo")
ast = D.analisar(comp[0]["tokens"], tuple(comp[0]["assinatura"]["tipos"]), comp[0]["assinatura"]["ret"])
cel0 = G.celula_de(comp[0]["tokens"])
checar(any(tp == "parte" for tp, _ in G._mutantes(ast, cel0)), "mutantes da guarda composta incluem remover cada parte")

# ---- CLI: exposição igual, nomes, bloqueios
ts = [{"id": str(i), "tokens": ["T%d" % i]} for i in range(10)]
pc = C.pares_curriculo(ts, 1, 25)
checar(len(pc) == 25 and sorted(t["id"] for t, _ in pc[:10]) == sorted(t["id"] for t in ts), "pares_curriculo: passadas completas, n exato")
checar(C.N_EX_CUR == 6930, "exposição de currículo = E26 S-s1 (6 930)")
checar(C.nome_sis("SFT27", 2, "abs") == "SH4-SFT27Vabs-s2" and C.nome_sis("BASE", 1, None) == "SH4-BASE-s1", "nomes dos sistemas com e sem V")
checar(C.GEN_BASE[3].endswith("e26/S-s3/modelo.pt"), "BASE = E26 S da semente")
import json as _json, subprocess, tempfile
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E27_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e27_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return "recusado" in (x.stdout + x.stderr)
    checar(rodar("treinar", "--braco", "SFT27", "--semente", "1"), "treino recusado sem C0")
    checar(rodar("dados_dev"), "dados_dev recusado sem C0/braços")
    _json.dump({"passa": True}, open(os.path.join(d, "c0.json"), "w"))
    checar(rodar("dados_dev"), "dados_dev recusado sem os braços treinados")
    checar(rodar("dados_teste"), "dados_teste recusado sem congelamento")
    checar(rodar("avaliar", "--particao", "teste_alvo"), "avaliar holdout recusado sem holdout gerado")
    checar(rodar("avaliar", "--particao", "dev_alvo"), "avaliar dev recusado sem partição gerada")
    _json.dump({"primeiro_reprovado": "C5", "regra_v": None}, open(os.path.join(d, "analise_dev.json"), "w"))
    checar(rodar("congelar") and not os.path.exists(os.path.join(d, "congelado.json")), "congelar recusado com gate reprovado")

print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

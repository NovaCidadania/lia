"""Testes do E30, fases 2 e 3: células de segundo laço, esboços de dois laços, divisão por combinação, cabeça laço2 e treino do
zero com a mesma ordem de lotes nos dois tamanhos."""
import os, random, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
from lia_neural import e17_dsl as D, e18_tarefas as T, e20_tarefas as E, e26_tarefas as C26, e30_tarefas as X

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- matriz
cs = X.celulas()
checar(all(c[3 - 1] in C26.UPDS for c in cs) and not any(c[4] == "anin" and c[1] != "-" for c in cs),
       "aninhado só sem guarda (FOR > FOR > IF passa de prof_bloco = 2)")
checar(len([c for c in cs if c[4] == "seq"]) == len(C26.celulas()), "sequência: todas as células possíveis do E26")
checar(len(X.celulas_validas()) == len(cs) - 3 and all(X.nome(c) not in X.SEM_RENDIMENTO for c in X.celulas_validas()),
       "3 células sem rendimento no piloto fora da matriz")
checar(all(X.de_nome(X.nome(c)) == c for c in cs), "nome <-> célula")
checar(D.LIM.prof_bloco == 2 and D.LIM.max_tokens == 90 and D.LIM.stmts_topo == 5, "a DSL não muda")

# ---- esboços: os antigos intactos, os novos acrescentados
antes = dict(E.ESBOCOS)
X.instalar_esbocos()
checar(all(E.ESBOCOS[k] == v for k, v in antes.items()) and len(E.ESBOCOS) == len(antes) + len(X.ESBOCOS2),
       "instalar_esbocos acrescenta sem mudar os 24 antigos")
X.instalar_esbocos()
checar(len(E.ESBOCOS) == len(antes) + len(X.ESBOCOS2), "instalar duas vezes é idempotente")
checar(all(E.pecas_de(*k) == E.pecas_de(k[0], tuple(m for m in k[1] if not m.startswith("laco_"))) for k in X.ESBOCOS2),
       "cabeças antigas pontuam igual (pecas_de ignora laco_*)")

# ---- geração: célula, esboço e teste discriminante
r = random.Random(12345)
amostra = {}
for c in X.celulas_validas():
    for _ in range(400):
        t, _m = X.criar(r, c, r.choice([0, 1]), set())
        if t:
            amostra[c] = t
            break
faltam = [X.nome(c) for c in X.celulas_validas() if c not in amostra]
checar(not faltam, "toda célula válida gera tarefa (semente de teste)", faltam)
ok_all = True
for c, t in amostra.items():
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    if X.celula_de(t["tokens"], sig) != c or E.esboco_de_tokens(t["tokens"]) != (c[0], X.mods(c)) or t["celula_e30"] != X.nome(c):
        ok_all = False
        print("  divergente", X.nome(c), t["tokens"])
checar(ok_all, "célula e esboço reconhecidos de volta a partir dos tokens")
checar(all(len(t["tokens"]) <= D.LIM.max_tokens and D.valido(t["tokens"], tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
           for t in amostra.values()), "programas válidos na DSL sem mudança")
um = [t for t in amostra.values()][0]
checar(X.celula_de(["SET_I", "I1", "C0", "FOR", "X1", "IN_", "P1", "{", "SET_I", "I1", "ADD", "I1", "X1", "}", "RET", "I1"],
                   (("list",), "int")) is None, "programa de um laço não é célula de segundo laço")

# ---- divisão
d = X.divisao()
todas = d["treino"] + d["dev"] + d["teste"]
checar(len(todas) == len(set(todas)) == len(X.celulas_validas()), "divisão: partição exata das células válidas")
checar(len(d["treino"]) >= len(X.celulas_validas()) / 2, "metade (arredondada para cima) ao treino")
checar(all(any(c2[4] == c[4] and c2[0] == c[0] for c2 in d["treino"]) for c in d["teste"] + d["dev"]),
       "todo estrato (laço, corpo) do holdout/dev tem células no treino")
checar(X.divisao() == d, "divisão determinística")
abs_tr = {C26.abstrata(t["tokens"]) for c, t in amostra.items() if c in d["treino"]}
checar(not any(C26.abstrata(t["tokens"]) in abs_tr for c, t in amostra.items() if c in d["teste"]),
       "nenhuma forma abstrata do holdout aparece no treino (amostra)")

# ---- cabeça laço2
from lia_neural import e30_laco as L
checar(L.rotulo(amostra[d["treino"][0]]) == d["treino"][0][4] and L.CLASSES == ["-", "seq", "anin"], "rótulo do laço2 vem do esboço")
m = L.Laco()
checar(set(m.saidas.keys()) == {"laco"}, "classificador laço2 tem só a cabeça nova")

# ---- treino do zero: mesma ordem de lotes nos dois tamanhos
import torch
from lia_neural import e18_modelo as M, e30_treino as Tr
ex = M.exemplos_treino(list(amostra.values())[:40], 1)
with tempfile.TemporaryDirectory() as tmp:
    a = Tr.do_zero(os.path.join(tmp, "a"), Tr.CONFIGS["P2M"], ex, {}, semente=7, passos=3, threads=1, log=lambda s: None)
    b = Tr.do_zero(os.path.join(tmp, "b"), dict(d=64, camadas=1, cabecas=2), ex, {}, semente=7, passos=3, threads=1, log=lambda s: None)
checar(a["sha_ordem_lotes"] == b["sha_ordem_lotes"], "mesma ordem de lotes com tamanhos diferentes")
checar(a["parametros"] == 2286210, "P2M = 2 286 210 parâmetros")
from lia_neural import e17_modelo as M17
checar(10_000_000 <= M17.Prior(**Tr.CONFIGS["P10M"]).n_parametros() <= 11_000_000, "P10M ≈ 10 M")

# ---- CLI da fase 2: recusas fora de ordem (diretórios vazios)
import subprocess
from lia_neural import e30_fase2 as F2
with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, LIA_E30_BASE=os.path.join(tmp, "e30"), LIA_E30_F2=os.path.join(tmp, "f2"), PYTHONPATH=".")
    mp = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")

    def cli(*args):
        p = subprocess.run([sys.executable, "-m", "lia_neural.e30_fase2", *args], cwd=mp, env=env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr
    rc, out = cli("dados2")
    checar(rc != 0 and "G1 não aprovado" in out, "dados2 recusa sem G1 aprovado", out[-200:])
    rc, out = cli("treinar", "--braco", "Z10M", "--semente", "1")
    checar(rc != 0 and "dados2 não gerados" in out, "treinar recusa sem dados2", out[-200:])
    rc, out = cli("avaliar", "--particao", "teste2")
    checar(rc != 0 and "falta congelamento" in out, "avaliar teste2 recusa sem congelamento", out[-200:])
    rc, out = cli("dados_teste2")
    checar(rc != 0 and "falta congelamento" in out, "dados_teste2 recusa sem congelamento", out[-200:])
    rc, out = cli("congelar2")
    checar(rc != 0 and "faltam" in out, "congelar2 recusa sem pesos/dados", out[-200:])
    rc, out = cli("analisar2")
    checar(rc != 0, "analisar2 recusa sem avaliações", out[-200:])
checar(F2.PASSOS_G3 == 15000 and F2.PASSOS_CE30 == 2000, "passos fixados antes de treinar (G3 15 000, CE30 2 000)")
checar(F2.GER_TESTE == ("BASE", "CE29", "CE30", "Z2M", "Z10M") and "Z10M" not in F2.GER_DEV, "geradores: dev só BASE e CE30")
checar(all(any(c.endswith(x) for c in F2.CODIGO) for x in ("e30_fase2.py", "e30_tarefas.py", "e30_laco.py", "e30_treino.py", "e30_cli.py")),
       "congelamento cobre o código das fases 1–3")


# ---- gates com registros sintéticos
def reg2(i, cel, sucs, fam=False):
    r = {"id": i, "celula": cel, "laco": "seq", "sistemas": {}}
    for g, v in sucs.items():
        for s in F2.SEMENTES:
            r["sistemas"]["SH4-%s-s%d" % (g, s)] = {"b300": {"sucesso": v, "aceitou": v}}
    return r
rt = [reg2(i, "c%d" % (i % 4), {"CE30": i % 10 < 4, "CE29": i % 10 < 1, "BASE": False, "Z2M": False, "Z10M": i % 10 < 2}) for i in range(160)]
ri = [reg2(i, "f%d" % (i % 9), {"CE30": True, "CE29": True, "BASE": True, "Z2M": True, "Z10M": True}) for i in range(54)]
G = F2.gates(rt, ri)
checar(G["G2"]["passa"] and abs(G["G2"]["CE30_sucesso"]["dif_pp"] - 40) < 1, "G2 passa com 40 % e +30 pp", G["G2"]["CE30_sucesso"])
checar(G["G3"]["passa"], "G3 passa com +20 pp", G["G3"]["Z10M_menos_Z2M"]["agregado"])
rt2 = [reg2(i, "c%d" % (i % 4), {"CE30": i % 10 < 2, "CE29": False, "BASE": False, "Z2M": i % 10 < 2, "Z10M": i % 10 < 2}) for i in range(160)]
G = F2.gates(rt2, ri)
checar(not G["G2"]["passa"] and not G["G3"]["passa"], "G2 reprova com 20 % (< 25 %); G3 reprova com 0 pp")
checar(all(v["sem_queda"] for v in G["G5"].values()), "G5 sem queda com retenção igual")

print("\n%d ok, %d falhas" % (ok, falhas))
sys.exit(1 if falhas else 0)

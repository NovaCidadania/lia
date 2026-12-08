"""Testes do E19 etapa 1 (pools, métricas, pontuadores). Usa só tarefas de TREINO do E18."""
import json, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
from lia_neural import e17_dsl as D, e19_ranking as Rk, e18_tarefas as T

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


tr = [json.loads(l) for l in open(os.path.expanduser("~/.lia/modelo-proprio/e18/dados-v1/treino.jsonl"))]
am = random.Random(7).sample(tr, 12)
for t in am[:6]:
    sig = Rk.sig_de(t)
    p1, _ = Rk.gerar_pool(t); p2, _ = Rk.gerar_pool(t)
    checar([c["tokens"] for c in p1] == [c["tokens"] for c in p2], "pool determinístico %s" % t["id"])
    checar(sum(c["origem"] == "ref" for c in p1) == 1 and any(c["tokens"] == t["tokens"] for c in p1), "referência presente uma vez")
    checar(all(D.valido(c["tokens"], *sig) for c in p1), "todos válidos por tipo")
    checar(len({tuple(c["tokens"]) for c in p1}) == len(p1), "sem duplicatas")
    negs = [c for c in p1 if c["origem"] != "ref"]
    checar(all(not T.equivalente(c["tokens"], t["tokens"], sig, random.Random(3), n=100) for c in negs[:10]), "negativos não equivalentes (amostra)")
# operadores estruturais aparecem quando o programa tem laço/if
t7 = next(t for t in tr if t["nivel"] == 7 and t.get("celula") == "acum+guarda")
p7, _ = Rk.gerar_pool(t7)
orig = {c["origem"].split(":")[-1] for c in p7}
checar({"mover", "rotacao"} & orig or {"if_entao", "if_senao", "sem_laco"} & orig, "pool de N7 tem edições estruturais", orig)
# rotação produz a árvore de precedência alternativa
e = ["ADD", ["MUL", "P1", "P2"], "C3"]
checar(["MUL", "P1", ["ADD", "P2", "C3"]] in Rk._rot_expr(e), "rotação (a*b)+c -> a*(b+c)")
# métricas
checar(Rk.posto([3, 2, 1], [True, False, False]) == 1 and Rk.posto([1, 2, 3], [True, False, False]) == 3, "posto simples")
checar(abs(Rk.posto([0, 0, 0, 0], [True, False, False, False]) - 2.5) < 1e-9, "posto com empate total = (n+1)/2")
checar(Rk.auc([2, 1, 3], [True, False, False]) == 0.5, "AUC")
checar(Rk.auc([2, 1, 3], [True, False, False], comp=[5, 5, 6]) == 1.0, "AUC mesmo comprimento")
pool = [{"vis_ok": False, "correto": False}, {"vis_ok": True, "correto": True}, {"vis_ok": True, "correto": False}]
checar(Rk.busca_simulada([3, 2, 1], pool, 10) == (2, True, True), "busca simulada aceita o 1º aprovado nos visíveis")
checar(Rk.busca_simulada([3, 1, 2], pool, 10) == (2, True, False), "busca simulada registra falso aceite")
checar(Rk.busca_simulada([3, 2, 1], pool, 1) == (1, False, False), "orçamento respeitado")
# prior: pontuação = logprob restrita (≤ 0) e determinística
import torch
torch.set_num_threads(2)
m = Rk._modelo("aleatorio", 1)
s1 = Rk.pontuar_prior(m, am[0], p1[:5]); s2 = Rk.pontuar_prior(m, am[0], p1[:5])
checar(s1 == s2 and all(x <= 0 for x, _ in s1), "pontuação do prior determinística e ≤ 0")
# a decodificação gulosa do E18 tem logprob igual à pontuação teacher-forced (mesma distribuição)
from lia_neural import e18_modelo as M, e18_contrato as K
mt = Rk._modelo(os.path.expanduser("~/.lia/modelo-proprio/e18/piloto/P-s1/modelo.pt"))
t = am[1]
g = M.amostrar(mt, t, M.codificar(K.contrato_ouro(t), t), 1, 0.0)[0]
sc = Rk.pontuar_prior(mt, t, [{"tokens": g[0]}])[0][0]
checar(abs(sc - g[1]) < 1e-3, "pontuação teacher-forced == logprob da decodificação restrita", (sc, g[1]))
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

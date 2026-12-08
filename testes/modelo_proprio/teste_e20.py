"""Testes do E20 (esboços, fluxo sem referência, C0, peças, busca, bloqueio do teste). Usa só tarefas de TREINO do E18."""
import json, os, random, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e20_tarefas as E, e20_busca as S, e20_pecas as P, e19_ranking as Rk, e17_tarefas as T17

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


B = os.path.expanduser("~/.lia/modelo-proprio/e18/dados-v1/")
tr = [json.loads(l) for l in open(B + "treino.jsonl")]
n7 = [t for t in tr if t["nivel"] == 7]
checar(len(E.ESBOCOS) == 24, "24 esboços")
checar(all(E.esboco_de_tokens(t["tokens"]) is not None for t in n7), "todo programa N7 do treino pertence à gramática de esboços")
checar(E.esboco_de_tokens(["RET", "P1"]) is None, "programa fora da gramática -> None")
# famílias de teste: geração respeita o esboço da família (amostra pequena, descartada)
r = random.Random(77)
for corpo, mods in E.FAMILIAS_TESTE:
    t = None
    for _ in range(400):
        t, m = E.criar_tarefa_combo(r, corpo, mods, 0, set())
        if t:
            break
    checar(t is not None and E.esboco_de_tokens(t["tokens"]) == (corpo, tuple(sorted(x for x in mods if x in E.MODS_ESTRUT))),
           "família %s gera no esboço certo" % E.nome_familia(corpo, mods))
    checar(t is not None and t["mutacao"]["relevantes_mortos_ocultos"] == t["mutacao"]["mutantes_relevantes"], "família %s: mutantes relevantes mortos" % E.nome_familia(corpo, mods))
# fluxo e C0 NÃO leem a referência
m = Rk._modelo(os.path.expanduser("~/.lia/modelo-proprio/e18/piloto/P-s1/modelo.pt"))
t = next(x for x in n7 if x["celula"] == "mapa+pos_call")
sem_ref = {k: v for k, v in t.items() if k not in ("tokens", "python_ref", "ocultos", "mutacao", "estrutura", "familia")}
f1 = S.fluxo(m, t); f2 = S.fluxo(m, sem_ref)
checar([c["tokens"] for c in f1] == [c["tokens"] for c in f2], "fluxo idêntico sem a referência (não a lê)")
sig = S.sig_de(t)
checar(all(D.valido(c["tokens"], *sig) for c in f1), "fluxo: todos válidos por tipo")
checar(all(E.esboco_de_tokens(c["tokens"]) == (c["esboco"][0], tuple(c["esboco"][1])) for c in f1), "fluxo: cada candidato segue o esboço imposto")
c0a = [x for x, _ in S.enumerar_c0(t, 60, 10)]; c0b = [x for x, _ in S.enumerar_c0(sem_ref, 60, 10)]
checar(c0a == c0b and len(c0a) == 60, "C0 determinístico e independente da referência", len(c0a))
checar(all(D.valido(x, *sig) for x in c0a), "C0: todos válidos")
folhas = S.folhas_contrato(t)
checar(all(tok in D.VARS or tok in folhas or tok in D.OPS or tok in D.STMTS or tok in ("{", "}", "ELSE", "IN_", "EMPTYL", "EMPTYD", "TRUE", "FALSE")
           for x in c0a for tok in x), "C0: constantes só do contrato (+C0, C1)")
# posições dos buracos
sk = E.ESBOCOS[("mapa", ())]
toks = ["SET_L", "L1", "EMPTYL", "FOR", "X1", "IN_", "SORTED", "P1", "{", "APPEND", "L1", "ADD", "X1", "C2", "}", "RET", "L1"]
checar(S.posicoes_buracos(sk, toks) == [6, 7, 11, 12, 13, 16], "posições dos buracos", S.posicoes_buracos(sk, toks))
# teacher forcing == logprob da decodificação (mesma distribuição)
from lia_neural import e18_modelo as M, e18_contrato as K
g = M.amostrar(m, t, M.codificar(K.contrato_ouro(t), t), 1, 0.0)[0]
lp = S.logprobs_tokens(m, t, [{"tokens": g[0]}])[0]
checar(abs(sum(lp) - g[1]) < 1e-3, "logprobs_tokens soma == logprob da decodificação")
# peças: rótulos com crédito verificado e score estrutural
y = P.rotulos_verificados(t)
checar(y == {"corpo": "mapa", "guarda": False, "pos_if": False, "pre_var": False}, "rótulos de peças", y)
lpz = {k: [0.0] * len(v) for k, v in P.CABECAS.items()}
checar(P.score_estrutural(lpz, ("acum", ("guarda",))) == 0.0, "score estrutural soma das cabeças")
# busca: orçamento e aceite
cands = [{"tokens": ["RET", "P1"]}] * 0
checar(S.busca([], [], t, 10) == {"execucoes": 0, "aceitou": False, "sucesso": False, "posto_aceito": None}, "busca vazia")
ref = {"tokens": t["tokens"]}
checar(S.busca([1.0], [ref], t, 10)["sucesso"], "busca aceita a referência e ela é correta")
# o teste fica bloqueado sem congelamento + G2
rc = subprocess.run([sys.executable, "-m", "lia_neural.e20_cli", "dados_teste"], cwd=os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"),
                    capture_output=True, text=True, env=dict(os.environ, HOME=os.environ.get("HOME")))
checar(rc.returncode != 0 and "recusado" in (rc.stdout + rc.stderr), "dados_teste recusado sem congelamento/G2", rc.stdout[-200:] + rc.stderr[-200:])
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

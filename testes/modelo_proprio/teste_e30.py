"""Testes do E30, fase 1 (G1: CE29 contra BASE no holdout reservado do E29): partição, congelamento, gate e recusas da CLI."""
import json as _json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
from lia_neural import e26_tarefas as F, e29_cli as C29, e30_cli as C

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- holdout = o registrado no E29
hold = C29.trio_holdout()
checar(len(hold) == 3 and C29.trio_dev() not in hold and all(c[0] == "mapa" and F.ordem(c) == 3 for c in hold),
       "holdout: as 3 células-trio de mapa fora do dev do E29")
checar(set(F.nome(c) for c in hold) == {"mapa|g=in|u=c|p=1", "mapa|g=len|u=c|p=1", "mapa|g=len|u=cc|p=1"}, "células do holdout", hold)
checar(sum(len(C29.variantes(c)) for c in hold) * C29.N_TESTE_TRIO_VAR == 126 and len(F.FAM_RET) * C29.N_TESTE_IN == 54,
       "tamanhos: teste_alvo 126, teste_in 54")
checar(C29.SEM_TESTE == 29003, "semente do holdout é a registrada no E29")

# ---- congelamento cobre pesos, dados e código
arqs = C.arquivos_congelados()
checar(all(C29.GEN_BASE[s] in arqs and C29.ger_path("CE29", s) in arqs for s in C.SEMENTES), "congela BASE e CE29 das 3 sementes")
checar(any(a.endswith("e30_cli.py") for a in arqs) and any(a.endswith("e29_cli.py") for a in arqs) and any(a.endswith("e22_busca.py") for a in arqs),
       "congela o código do E30 e o da busca/avaliação do E29")
checar(not any("RK29" in a for a in arqs), "RK29 fora do G1")
C._so_g1()
checar(C29.GERADORES == ("BASE", "CE29"), "avaliação do G1 só com BASE e CE29")


# ---- gate G1 (registros sintéticos)
def reg(id_, cel, var, ce, base, fam=None):
    r = {"id": id_, "celula": fam or cel, "variante": var, "sistemas": {}}
    for s in C.SEMENTES:
        r["sistemas"]["SH4-CE29-s%d" % s] = {"b300": {"sucesso": ce, "aceitou": ce}}
        r["sistemas"]["SH4-BASE-s%d" % s] = {"b300": {"sucesso": base, "aceitou": base}}
    return r


cels = ["c1", "c2", "c3"]
rc = [reg("t%d" % k, cels[k % 3], ["simples", "composta", "aninhada"][k // 3 % 3], k % 3 != 0, k % 6 == 0) for k in range(126)]
ri = [reg("i%d" % k, None, None, True, True, fam="f%d" % (k % 9)) for k in range(54)]
G = C.gate_g1(rc, ri)
checar(G["G1"]["passa"] and G["G5_teste_in"]["passa"], "G1 passa com CE29 bem acima do BASE", G["G1"]["CE29_menos_BASE"]["agregado"])
rc2 = [reg("t%d" % k, cels[k % 3], "simples", k % 10 == 0, k % 12 == 0) for k in range(126)]
checar(not C.gate_g1(rc2, ri)["G1"]["passa"], "G1 reprova com ganho < 10 pp")
ri2 = [reg("i%d" % k, None, None, k % 9 != 0 or k % 2 == 0, True, fam="f%d" % (k % 9)) for k in range(54)]
checar(not C.gate_g1(rc, ri2)["G5_teste_in"]["passa"], "G5 (teste_in) reprova com queda numa família")
d = C.dif_cv(rc, "CE29", "BASE")
checar(set(d["por_semente"]) == set(C.SEMENTES) and d["agregado"]["n"] == 126, "diferença agregada e por semente")
checar(C.estrato(rc[0]) == "c1|simples", "estrato = célula × variante")

# ---- recusas da CLI
cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E30_BASE=d)

    def rodar(*a):
        x = subprocess.run([sys.executable, "-m", "lia_neural.e30_cli"] + list(a), cwd=cwd, env=env, capture_output=True, text=True)
        return x.stdout + x.stderr
    checar("recusado" in rodar("dados_g1"), "dados_g1 recusado sem congelamento")
    checar("recusado" in rodar("avaliar", "--particao", "teste_alvo"), "avaliar recusado sem congelamento")
    checar("faltam" in rodar("analisar_g1"), "analisar_g1 recusado sem avaliações")
    os.makedirs(os.path.join(d, "aval"))
    for p, n in (("teste_alvo", 10), ("teste_in", 54)):
        _json.dump({"registros": [{"x": 1}] * n}, open(os.path.join(d, "aval", p + ".json"), "w"))
    checar("incompleta" in rodar("analisar_g1"), "analisar_g1 recusado com avaliação incompleta")
    _json.dump({"hashes": {arqs[0]: "0" * 64}}, open(os.path.join(d, "congelado_g1.json"), "w"))
    checar("mudou" in rodar("dados_g1"), "dados_g1 recusado se um arquivo congelado mudou")

print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

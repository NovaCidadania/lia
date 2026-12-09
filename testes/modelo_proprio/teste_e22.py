"""Testes do E22 (forma nova do teste, fluxo F2 sem referência, feixe por buraco, orçamento unificado, políticas estática e
iterativa, cobertura, bloqueio do teste, escolha da variante). Usa tarefas de TREINO do E18 e amostras descartadas."""
import copy, json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e18_tarefas as T, e19_ranking as Rk
from lia_neural import e20_tarefas as E, e20_pecas as P
from lia_neural import e21_buracos as H, e21_pontuar as Q, e21_tarefas as F21
from lia_neural import e22_tarefas as F, e22_fluxo as FX, e22_busca as B, e22_cli as C

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- partições e forma nova
checar(F.FAM_DEV_OOD == F21.FAM_TESTE and len(F.FAM_DEV_OOD) == 18, "dev_ood: as 18 famílias reservadas do E21 (desenvolvimento)")
checar(len(F.FAM_TESTE_OOD) == 5 and all(len(f[1]) <= 1 for f, _ in F.FAM_TESTE_OOD), "teste_ood: 5 famílias de 0–1 modificador com forma nova")
r = random.Random(7)
achou = {"guarda_composta": 0, "aninhada": 0}
for (f, forma) in F.FAM_TESTE_OOD:
    for _ in range(60):
        t, m = F.criar(r, f, forma, 0, set())
        if t:
            sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
            achou[forma] += F.forma_ok(t["tokens"], sig, forma)
            break
checar(achou == {"guarda_composta": 3, "aninhada": 2}, "gerador: guarda com AND/OR na raiz e corpo um nível mais fundo", achou)
try:
    F.gerar_combo(r, "conta", (), "aninhada"); checar(False, "conta aninhada recusada")
except ValueError:
    checar(True, "conta aninhada recusada (passa do limite de profundidade da DSL)")
treino = [json.loads(l) for l in open(os.path.join(C.DADOS18, "treino.jsonl"))]
div = [json.loads(l) for l in open(os.path.join(C.E21, "dados", "treino_div.jsonl"))]
ant = treino + div + [json.loads(l) for n in ("val_in", "val_ood") for l in open(os.path.join(C.E21, "dados", n + ".jsonl"))]
tem_conectivo = tem_fundo = 0
for t in ant:
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        continue
    for p, e in zip(Q.papeis(ch), H.buracos(E.ESBOCOS[ch], t["tokens"])):
        a = H._arv(e)
        if p == "guarda.cond" and isinstance(a, list) and a[0] in ("AND", "OR"):
            tem_conectivo += 1
        if (p == "acum.upd" and F.prof(a) >= 4) or (p == "mapa.item" and F.prof(a) >= 3):
            tem_fundo += 1
checar(tem_conectivo == 0 and tem_fundo == 0, "forma nova ausente de todo treino/val anterior (E18, treino_div, E21)",
       (tem_conectivo, tem_fundo))

# ---- fluxo F2 (não lê a referência) e feixe por buraco
gen = Rk._modelo(C.CKPT18[1])
ts = [t for t in treino if E.esboco_de_tokens(t["tokens"]) is not None]
t = ts[3]
fl = FX.Fluxo(gen, t, W=16)
ch = E.esboco_de_tokens(t["tokens"])
f = fl.de(ch)
t2 = copy.deepcopy(t); t2["tokens"] = ["RET", "C0"]; t2["ocultos"] = []
f2 = FX.Fluxo(gen, t2, W=16).de(ch)
checar(f["cands"] == f2["cands"] and f["f1"] == f2["f1"], "fluxo F2 idêntico sem a referência (não a lê)")
fx = FX.feixe_buraco(gen, fl.ids, fl.sig, f["sk"], f["gul"], 0, 16)
lps = [lp for _, lp in fx]
checar(lps == sorted(lps, reverse=True) and len(fx) <= 16, "feixe: expressões em ordem de logprob, ≤ W")
checar(all(len(c) <= FX.MAX_F2 for c in f["cands"]) and all(
    D.valido(H.montar(f["sk"], f["gul"][:i] + [e] + f["gul"][i + 1:]), *fl.sig) for i in range(len(f["cands"])) for e in f["cands"][i][:16]),
    "candidatos F2 válidos no contexto guloso e dentro do teto")
cob = FX.cobertura(fl, "cands")
ref = H.buracos(f["sk"], t["tokens"])
checar(cob["cob_exata"] == all(r_ in c for r_, c in zip(ref, f["cands"])) and (not cob["cob_exata"] or cob["cob_eq"]),
       "cobertura: exata ⇒ equivalente; exata = referência em todas as listas")

from lia_neural import e18_modelo as M, e18_contrato as K
ids = M.codificar(K.contrato_de(t, "parser"), t, None)
dif = 0.0
for i in range(len(f["cands"])):
    x1 = Q.logp_gen(gen, ids, fl.sig, f["sk"], f["gul"], i, f["cands"][i][:40])
    x2 = B.logp_gen(gen, ids, fl.sig, f["sk"], f["gul"], i, f["cands"][i][:40])
    dif = max(dif, max(abs(a_ - b_) for a_, b_ in zip(x1, x2)))
checar(dif < 1e-3, "logprob por buraco do E22 == logp_gen do E21 (A0 usa o mesmo pontuador)", dif)

# ---- orçamento unificado
ex = B.Executor(t)
orc = B.Orcamento(ex, 2)
p_ruim = H.montar(f["sk"], [f["gul"][0]] + f["gul"][1:])
try:
    orc.executar(["RET", "C0"]) if False else None
    orc.executar(p_ruim); orc.executar(p_ruim)
    n1 = orc.n
except B.Aceito:
    n1 = orc.n
checar(n1 == 1, "repetir um programa não conta de novo", n1)
orc = B.Orcamento(ex, 5)
try:
    orc.executar(t["tokens"]); checar(False, "aceite da referência")
except B.Aceito:
    checar(orc.aceito[0] == 1, "o 1º programa que passa nos visíveis é aceito (conta 1)")
orc = B.Orcamento(ex, 0)
try:
    orc.executar(p_ruim); checar(False, "esgotado")
except B.Esgotado:
    checar(True, "orçamento esgotado levanta Esgotado")

# ---- políticas
e20p = P.Pecas(); e20p.load_state_dict(torch.load(os.path.join(C.E20, "pecas-s1", "modelo.pt"), weights_only=True)); e20p.eval()
pont = B.Pontuadores(fl)
ordem, base = B.ordem_esbocos(t, ("pecas", e20p), random.Random(0))
res = B.estatica(fl, B.Executor(t), pont, ordem, base, "gen", gen, S=1, semente="x")
sucs = [res["b%d" % o]["sucesso"] for o in B.ORCAMENTOS]
checar(sucs == sorted(sucs), "estática: sucesso monótono no orçamento")
ex2 = B.Executor(t)
r0 = B.iterativa(fl, ex2, pont, ordem, base, ("gen", gen), 0.0, 4, 2, S=1, semente="y")
g0 = [max(range(len(x)), key=lambda j: (x[j], -j)) for x in [pont.escores("gen", gen, ordem[0], i) for i in range(len(fl.de(ordem[0])["cands"]))]]
prog0 = B._montar_ctx(fl.de(ordem[0]), g0)
checar(tuple(prog0) in ex2.cache, "iterativa: o 1º programa executado é o guloso do gerador")
checar(r0["b10"]["execucoes"] <= 10 and r0["b300"]["execucoes"] <= 300, "execuções dentro do orçamento em cada nível")
oc = copy.deepcopy(t); oc["ocultos"] = []
ra = B.estatica(FX.Fluxo(gen, oc, W=16), B.Executor(oc), B.Pontuadores(FX.Fluxo(gen, oc, W=16)), ordem, base, "gen", gen, S=1, semente="x")
checar([ra["b%d" % o]["execucoes"] for o in B.ORCAMENTOS] == [res["b%d" % o]["execucoes"] for o in B.ORCAMENTOS],
       "busca não consulta os ocultos")

# ---- escolha da variante (desempate) e bloqueios
regs = [{"sistemas": {"H-s1-l2-m4": {"b300": {"sucesso": 1}}, "H-s1-l4-m4": {"b300": {"sucesso": 1}},
                      "H-s2-l2-m4": {"b300": {"sucesso": 0}}, "H-s2-l4-m4": {"b300": {"sucesso": 0}}}}]
tot = C._escolher(regs, ["H-s"], lambda n: "-".join(n.split("-")[2:]))
checar(tot == {"l2-m4": 1, "l4-m4": 1}, "totais por variante somam as duas sementes")
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LIA_E22_BASE=d)
    cwd = os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e22_cli", "dados_teste"], cwd=cwd, env=env, capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "dados_teste recusado sem congelamento/C1")
    x = subprocess.run([sys.executable, "-m", "lia_neural.e22_cli", "avaliar", "--particao", "teste_ood"], cwd=cwd, env=env,
                       capture_output=True, text=True)
    checar("recusado" in (x.stdout + x.stderr), "avaliar teste recusado sem teste gerado")
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

"""Testes do E21 (partições de famílias, gêmeos, lacuna forçada, papéis, fluxo sem referência, gen por buraco, feixe, CONT,
EXPR-net, busca só com visíveis, bloqueio do teste). Usa só tarefas de TREINO do E18 e amostras descartadas."""
import json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"))
import torch
torch.set_num_threads(2)
from lia_neural import e17_dsl as D, e18_tarefas as T, e18_contrato as K, e18_modelo as M, e19_ranking as Rk
from lia_neural import e20_tarefas as E, e20_busca as S20
from lia_neural import e21_tarefas as F, e21_buracos as H, e21_pontuar as Q, e21_busca as B

ok = falhas = 0


def checar(c, msg, extra=""):
    global ok, falhas
    if c:
        ok += 1; print("ok", msg)
    else:
        falhas += 1; print("FALHA", msg, extra)


# ---- partições de famílias (H1)
checar(len(F.todas_familias()) == 36, "36 famílias")
checar(len(F.FAM_TREINO) == 15 and all(len(f[1]) <= 1 for f in F.FAM_TREINO), "treino_div: 15 famílias de 0–1 modificador")
for p in F.MODS:
    checar({c for c, ms in F.FAM_TREINO if p in ms} == set(E.CORPOS), "peça %s aparece com os 3 corpos no treino" % p)
checar(len(F.FAM_TESTE) == 18 and not set(F.FAM_TESTE) & F.EXPOSTAS_E20 and not set(F.FAM_TESTE) & set(F.FAM_TREINO),
       "teste: 18 famílias novas, fora do treino e das expostas")
checar(all(len(f[1]) >= 2 for f in F.FAM_TESTE), "teste: só combinações de 2+ modificadores (reservadas inteiras)")
checar(sum(1 for f in F.FAM_TESTE if any(f[0] == a and b in f[1] for a, b in (("conta", "guarda"), ("mapa", "pre_var")))) == 8,
       "G3: 8 famílias de teste com conta+guarda ou mapa+pre_var")

# ---- papéis de buraco
for ch, sk in E.ESBOCOS.items():
    if len(Q.papeis(ch)) != sum(1 for s in sk if s.startswith("<")):
        checar(False, "papéis %s" % (ch,)); break
else:
    checar(True, "papéis: um por buraco nos 24 esboços")
checar(Q.papeis(("conta", ("guarda", "pos_if", "pre_var"))) ==
       ["pre.init", "laco.lista", "guarda.cond", "conta.chave", "conta.valor", "posif.cond", "posif.ret", "ret"], "papéis de conta+guarda+pos_if+pre_var")

# ---- gêmeos e lacuna forçada (H2) em amostras descartadas
r = random.Random(5)
n = boas = 0
for _ in range(300):
    t, m = F.criar(r, ("acum", ("guarda",)), 0, set(), lacuna=True)
    if not t:
        continue
    g = F.gemeo(r, t)
    if not g:
        continue
    n += 1
    sig = B.sig_de(t)
    mesmo = g["pedido"] == t["pedido"] and g["assinatura"] == t["assinatura"] and g["tokens"] != t["tokens"]
    noeq = not T.equivalente(g["tokens"], t["tokens"], sig, random.Random(3), n=100)
    from lia_neural import e17_modelo as M17
    sep = (not M17.executar_fb(g["tokens"], t)["ok"]) and (not M17.executar_fb(t["tokens"], g)["ok"])
    boas += mesmo and noeq and sep
    if n >= 8:
        break
checar(n >= 5 and boas == n, "gêmeos: mesmo pedido/assinatura, resposta não equivalente, exemplos separam as duas (%d/%d)" % (boas, n))
tr = [json.loads(l) for l in open(os.path.expanduser("~/.lia/modelo-proprio/e18/dados-v1/treino.jsonl"))]
amostra = [t for t in random.Random(1).sample(tr, 200) if not t.get("lacuna") and E.esboco_de_tokens(t["tokens"])][:20]
fl_ = [(t, F.forcar_lacuna(random.Random(2), t)) for t in amostra]
fl_ = [(t, u) for t, u in fl_ if u]
checar(len(fl_) >= 10 and all(u["tokens"] == t["tokens"] and u["lacuna"] in ("op", "k") and "?" in u["pedido"] for t, u in fl_),
       "lacuna forçada: mesma referência, pedido com ?op/?k")

# ---- fluxo não lê a referência; candidatos válidos
g1 = Rk._modelo(os.path.expanduser("~/.lia/modelo-proprio/e18/piloto/P-s1/modelo.pt"))
n7 = [t for t in tr if t["nivel"] == 7]
t = next(x for x in n7 if x["celula"] == "acum+guarda" and not x.get("lacuna"))
sem_ref = {k: v for k, v in t.items() if k not in ("tokens", "python_ref", "ocultos", "mutacao", "estrutura", "familia")}
ch = E.esboco_de_tokens(t["tokens"])
fa, fb = B.Fluxo(g1, t), B.Fluxo(g1, sem_ref)
checar(fa.de(ch)["cands"] == fb.de(ch)["cands"] and fa.de(("mapa", ())) ["cands"] == fb.de(("mapa", ()))["cands"],
       "fluxo idêntico sem a referência (não a lê)")
f = fa.de(ch); sig = B.sig_de(t)
val = all(D.valido(H.montar(f["sk"], f["gul"][:i] + [c] + f["gul"][i + 1:]), *sig) for i, cs in enumerate(f["cands"]) for c in cs)
checar(val and all(len(c) <= H.MAX_CAND for c in f["cands"]), "candidatos válidos por tipo no contexto e dentro do teto")

# ---- gen por buraco == logprob restrita por token do E20 (teacher forcing)
toks = H.montar(f["sk"], f["gul"])
lp = S20.logprobs_tokens(g1, t, [{"tokens": toks}])[0]
pos = S20.posicoes_buracos(f["sk"], toks)
ids = M.codificar(K.contrato_de(t, "parser"), t, None)
soma, ini = [], 0
for i, e in enumerate(f["gul"]):
    soma.append(sum(lp[p] for p in pos[ini:ini + len(e)])); ini += len(e)
lg = [Q.logp_gen(g1, ids, sig, f["sk"], f["gul"], i, [e, e])[0] for i, e in enumerate(f["gul"])]
checar(all(abs(a - b) < 1e-3 for a, b in zip(soma, lg)), "logp_gen por buraco == logprob do E20 nos tokens do buraco", (soma, lg))

# ---- feixe exato para soma independente
rr = random.Random(4)
lst = [[(rr.random(), j) for j in range(6)] for _ in range(3)]
import itertools
bruto = sorted((sum(x[0] for x in c), tuple(x[1] for x in c)) for c in itertools.product(*lst))[::-1][:10]
fx = B._feixe(lst, 10, random.Random(0))
checar([c for _, c in fx] == [c for _, c in bruto], "feixe exato (top-10 por soma)")

# ---- traço: a referência acerta todos os visíveis com o contexto da referência
ref = H.buracos(f["sk"], t["tokens"])
checar(Q.acertos(Q.traco(t, sig, f["sk"], ref, 0, ref[0])) == len(t["exemplos"]), "traço da referência acerta os visíveis")

# ---- CONT: estado ida e volta
c = Q.Cont([("ret", ["I1"]), ("acum.upd", ["ADD", "I1", "X1"])], lam=2.0)
c2 = Q.Cont.de_estado(json.loads(json.dumps(c.estado())))
checar(abs(c.score("ret", ["I1"], None) - c2.score("ret", ["I1"], None)) < 1e-9, "CONT: estado ida e volta")

# ---- EXPR-net: blocos não mudam os escores
torch.manual_seed(0); net = Q.ExprNet(); net.eval()
cs = f["cands"][0][:40]; trs = fa.tracos(ch, 0)[:40]
a1 = Q.pontuar_net(net, t, ch, 0, cs, trs, bloco=512); a2 = Q.pontuar_net(net, t, ch, 0, cs, trs, bloco=7)
checar(max(abs(x - y) for x, y in zip(a1, a2)) < 1e-4, "EXPR-net: escores independem do bloco/ordenação por comprimento")

# ---- busca: decisão usa só os visíveis (sem ocultos o resultado de busca é o mesmo)
sis = B.Sistema("centro", ("aleatorio",), ("centro",))
B.limpar_cache(); r1 = B.buscar(B.Fluxo(g1, t), sis)
t_so = dict(t); t_so["ocultos"] = []
B.limpar_cache(); r2 = B.buscar(B.Fluxo(g1, t_so), sis)
checar(all(r1[k]["execucoes"] == r2[k]["execucoes"] and r1[k]["aceitou"] == r2[k]["aceitou"] for k in ("b10", "b50")),
       "busca não consulta os ocultos")
B.limpar_cache(); rf = B.buscar(B.Fluxo(g1, t), sis, esboco_fixo=ch)
checar(rf["visitados"] == 1 and rf["top1"] == [ch[0], list(ch[1])], "esqueleto fornecido visita só o esboço da referência")

# ---- o teste fica bloqueado sem congelamento + G2
with tempfile.TemporaryDirectory() as d:
    rc = subprocess.run([sys.executable, "-m", "lia_neural.e21_cli", "dados_teste"],
                        cwd=os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"),
                        capture_output=True, text=True, env=dict(os.environ, LIA_E21_BASE=d))
    checar(rc.returncode != 0 and "recusado" in (rc.stdout + rc.stderr), "dados_teste recusado sem congelamento/G2", rc.stdout[-200:] + rc.stderr[-300:])
    rc = subprocess.run([sys.executable, "-m", "lia_neural.e21_cli", "avaliar", "--particao", "teste"],
                        cwd=os.path.join(os.path.dirname(__file__), "..", "..", "modelo-proprio"),
                        capture_output=True, text=True, env=dict(os.environ, LIA_E21_BASE=d))
    checar(rc.returncode != 0 and "recusado" in (rc.stdout + rc.stderr), "avaliar teste recusado sem teste gerado", rc.stdout[-200:] + rc.stderr[-300:])
print("%d/%d ok" % (ok, ok + falhas))
sys.exit(1 if falhas else 0)

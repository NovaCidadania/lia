#!/usr/bin/env python3
"""Testes do E15: lexer/catálogo multilíngue, harness de repositório real (sweduc), tarefas de função com determinação, runtime que só
conclui pelo contrato visível, recuperação pareada, codificação sem vazamento e ablações, imitação/RL curtos, parsers, isolamento.
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e15.py"""
import copy, inspect, json, os, random, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e15_lexer as X, e15_ambiente as A, e15_funcoes as FN, e15_tarefas as T, e15_repos as R, e15_modelo as MO, e15_parser as P, e15_cli as C  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


# ------------------------------------------------------------------ lexer e catálogo
amostras = {
    "c": 'int f(int n) {\n  /* a < b */\n  const char *s = "x<y";\n  if (n <= 0 && ok) return TRUE;\n  return MAX(n, 2) * 3;\n}\n',
    "ts": "const x: Promise<Array<number>> = f()\n// a < b\nif (a.length > 0 || b === 'c<d') { return Math.min(a, 1) }\n",
    "php": "<?php\n# comentario a < b\nfunction f($a) { if ($a >= 10 and $b != 'x<y') { return true; } return $a - 1; }\n",
    "cs": "public static List<int> F(int a) { var s = @\"a<b\"; if (a < 3 || a == 4) return Mathf.Max(a, 0); return a * 2; }\n",
    "py": "def f(xs):\n    # a < b\n    s = 'x<y'\n    return max(xs) if len(xs) > 0 and True else -1\n",
}
inv_ok = gen_ok = True
for L, src in amostras.items():
    eds = X.edicoes(src, L)
    for e in eds:
        m = X.aplicar(src, e); inv = X.inversa(m, e)
        inv_ok &= X.aplicar(m, inv) == src and any(X.chave(x) == X.chave(inv) for x in X.edicoes(m, L))
    if L in ("ts", "cs"):
        gen_ok &= not any(e["original"] in ("<", ">") and src[e["pos"] - 7:e["pos"]].endswith(("Promise", "Array", "List")) for e in eds)
    dentro = [e for e in eds if "x<y" in src and src.find("x<y") <= e["pos"] < src.find("x<y") + 3]
    checar(not dentro and not any(e["linha"] == 2 and e["original"] == "<" for e in eds if L != "php"), "lexer %s ignora strings e comentários" % L)
checar(inv_ok, "toda edição tem a inversa no catálogo (5 linguagens)")
checar(gen_ok, "< > de genéricos (TS/C#) não viram candidatos")
checar({e["classe"] for e in X.edicoes(amostras["py"], "py")} >= {"rel", "log", "bool", "minmax", "num"}, "classes do catálogo em Python")
df = X.diff("a\nb < c\n", "a\nb <= c\n", "x.c")
checar(df.startswith("--- a/x.c") and "+b <= c" in df, "diff unificado real")

# ------------------------------------------------------------------ função isolada: geração com determinação
mb = FN.carregar_mbpp()
ft, mots = [], []
for m in [x for x in mb if FN.particao_mbpp(x["task_id"]) == "treino"][:12]:
    ts_, ms = T.gerar_funcao(m, "mbpp", "treino", random.Random(m["task_id"]))
    ft += ts_; mots += ms
checar(len(ft) >= 5, "tarefas de função geradas a partir do MBPP-treino", (len(ft), mots))
det = all(all(t["tabela"][k]["vis"]) <= (t["oculto"][k] is True) for t in ft for k in t["tabela"] if all(t["tabela"][k]["vis"]))
checar(det, "determinação: todo candidato que passa nos visíveis passa no oculto")
checar(all(not all(t["d_res"]["vis"]) for t in ft), "D falha em algum teste visível")
checar(all(X.aplicar(t["d"], next(c for c in t["candidatos"] if c["chave"] == t["correcao"])) == t["original"] for t in ft), "a correção reverte a mutação")
checar(all(len(t["candidatos"]) >= T.MIN_CANDIDATOS for t in ft), "sem tarefas triviais (≥ 4 candidatos)")
checar(all(FN.particao_mbpp(int(t["cluster"].split("|")[1])) == "treino" for t in ft), "partição por problema")
he = FN.carregar_humaneval()
checar(sum(FN.particao_humaneval(p["task_id"]) == "dev_ood" for p in he) in range(60, 105), "HumanEval dividido em metades dev/teste por hash")
r_sb = FN.executar(["def f(x):\n    while True: pass\n", "def f(x):\n    return x+1\n"], ["assert f(1) == 2"], timeout=0.5)
checar(r_sb[0][0][0] is False and r_sb[1][0][0] is True, "sandbox: laço infinito termina por tempo; programa certo passa")

# ------------------------------------------------------------------ runtime
t = ft[0]
try:
    A.Mundo(t); checar(False, "runtime recusa rótulos do avaliador")
except AssertionError:
    checar(True, "runtime recusa rótulos do avaliador")
mu = A.Mundo(T.visao_runtime(t))
fins = [A.episodio(A.Mundo(T.visao_runtime(x)), A.politica_aleatoria(3)) for x in ft]
checar(all(f["decisao"] in ("verificada", "orcamento") and f["execucoes"] <= A.ORCAMENTO for f in fins), "só o runtime conclui; orçamento de 10 execuções")
checar(all(A.medir(x, f)["falso_concluido"] is False for x, f in zip(ft, fins)), "sem falso concluído com o contrato correto")
for nm, pol in (("regras", A.politica_regras), ("busca", A.politica_busca), ("frequencia", A.politica_frequencia({"rel": 5}))):
    checar(all(A.episodio(A.Mundo(T.visao_runtime(x)), pol)["decisao"] for x in ft), "linha de base %s roda" % nm)
recs = [A.inicio_recuperacao(A.Mundo(T.visao_runtime(x))) for x in ft]
checar(all(r_ is None or (r_["execucoes"] == 1 and r_["decisao"] is None) for r_ in recs) and any(recs), "início de recuperação: 1 tentativa errada fixa já executada")
vazio = copy.deepcopy(T.visao_runtime(t)); vazio["d_res"] = {"compila": True, "vis": [], "msgs": []}
checar(A.episodio(A.Mundo(vazio), A.politica_busca)["decisao"] == "sem_contrato", "contrato vazio: o runtime não conclui")

# ------------------------------------------------------------------ codificação e ablações
tv = T.visao_runtime(ft[1]); mu1 = A.Mundo(tv); tc = MO.TarefaCod(tv)
lv = A.livres(mu1, A.estado_inicial(mu1))
errada = next(k for k in lv if not all(tv["tabela"][k]["vis"]))
s1 = A.passo(mu1, A.estado_inicial(mu1), errada)
tv2 = copy.deepcopy(tv)
for k in tv2["tabela"]:
    if k != errada:
        tv2["tabela"][k] = {"compila": False, "vis": [False] * len(tv2["tabela"][k]["vis"]), "msgs": ["x"] * len(tv2["tabela"][k]["vis"])}
mu2 = A.Mundo(tv2); s2 = A.passo(mu2, A.estado_inicial(mu2), errada)
lv1 = A.livres(mu1, s1)
a1, b1 = MO.codificar(tc, s1, lv1, "completo"); a2, b2 = MO.codificar(MO.TarefaCod(tv2), s2, lv1, "completo")
checar(bool((a1 == a2).all() and (b1 == b2).all()), "codificação não usa resultados de candidatos não executados")
_, f_sf = MO.codificar(tc, s1, lv1, "sem_feedback"); _, f_c = MO.codificar(tc, s1, lv1, "completo")
checar(bool(f_sf[:, -MO.F_FB:].abs().sum() == 0) and bool(f_c[:, -MO.F_FB:].abs().sum() > 0), "sem_feedback zera o feedback; completo usa")
ped_ids = {MO.tid(x) for x in tc.ped[1:]} - {MO.tid(x) for x in tc.proj + [w for k in tc.jan for w in tc.jan[k]]}
i_sp, _ = MO.codificar(tc, s1, lv1, "sem_pedido")
checar(not (set(i_sp.flatten().tolist()) & ped_ids) and MO.tid("<PED>") not in i_sp.flatten().tolist(), "sem_pedido remove o pedido")
i_se, _ = MO.codificar(tc, s1, lv1, "sem_estado")
checar(MO.tid("<ALVO>") not in i_se.flatten().tolist(), "sem_estado remove a janela de código")
i_sc, _ = MO.codificar(tc, s1, lv1, "sem_contexto_projeto")
checar(MO.tid("<PATH>") not in i_sc.flatten().tolist(), "sem_contexto_projeto remove linguagem e caminho")

# ------------------------------------------------------------------ treino curto
import torch  # noqa: E402
r = random.Random(1)
exs = [e for x in ft for e in MO.estados_tabela(x, r)]
checar(all(cor in [c["chave"] for c in tv_["candidatos"]] for tv_, _, cor in exs) and not any("correcao" in tv_ for tv_, _, _ in exs),
       "exemplos de imitação: rótulo separado da visão do runtime")
with tempfile.TemporaryDirectory() as d:
    val = lambda pol: round(sum(A.medir(x, A.episodio(A.Mundo(T.visao_runtime(x)), pol))["sucesso_estrito"] for x in ft) / len(ft), 4)  # noqa: E731
    meta = MO.treinar_imitacao(exs, val, os.path.join(d, "im"), 1, minutos=0.05, avaliar_cada=2, log=lambda s: None)
    pol, _ = MO.carregar(os.path.join(d, "im"))
    f = A.episodio(A.Mundo(T.visao_runtime(ft[0])), pol)
    checar(f["decisao"] in ("verificada", "orcamento"), "política de imitação roda; o runtime decide")
    meta = MO.treinar_rl([A.Mundo(T.visao_runtime(x)) for x in ft], val, os.path.join(d, "rl"), 1, "custo", minutos=0.05, avaliar_cada=2, log=lambda s: None)
    checar(meta["iteracoes"] >= 1 and os.path.exists(os.path.join(d, "rl", "politica.pt")), "RL roda (REINFORCE, recompensa de custo)")
src_rl = inspect.getsource(MO.treinar_rl) + inspect.getsource(MO.recompensa)
checar('"oculto"' not in src_rl and '"correcao"' not in src_rl and "medir(" not in src_rl, "recompensa do RL só usa o runtime (sem oculto/correção)")

# ------------------------------------------------------------------ parsers
rs = random.Random(5)
sint = [x for x in (P.docstring_sintetica(m, rs) for m in mb[600:640]) if x]
checar(all(len(x["spans"]) % 2 == 0 for x in sint) and all(x["ouro"] for x in sint), "docstrings sintéticas com spans ARG/OUT e ouro")
dt = [x for x in sint if ">>> " in x["doc"]]
checar(all(set(P.parser_doctest(x["doc"], x["entry"])) <= set(x["ouro"]) for x in dt), "doctest só devolve exemplos do ouro")
checar(P.parser_regras("f(1, 2) == 3\nf([1]) -> [1]\n", "f") == sorted(["(1, 2) => 3", "([1],) => [1]"]), "regras: == e ->")
toks = P.tokenizar(sint[0]["doc"]); tg = P.rotulos(toks, sint[0]["spans"])
checar(P.TAGS.index("B-ARG") in tg and P.TAGS.index("B-OUT") in tg, "rótulos BIO dos spans")

# ------------------------------------------------------------------ repositório real (sweduc, rápido) e isolamento
R.resetar("sweduc", 0)
base = R.executar("sweduc", 0, None, None, ["*"])
ok_base = [k for k, v in base["testes"].items() if v]
checar(base["compila"] and len(ok_base) >= 20, "sweduc: suíte Pest roda na worktree", (base["compila"], len(ok_base)))
achou = None
for i in range(40):
    rr = random.Random("tst%d" % i)
    t_, m_ = T.gerar_repo("sweduc", "x", rr.choice(R.REPOS["sweduc"]["fontes"]), rr, 0, ok_base)
    if t_:
        achou = t_; break
checar(achou is not None and not all(achou["d_res"]["vis"]), "sweduc: tarefa real com mutante morto e tabela")
if achou:
    k = achou["correcao"]
    checar(all(achou["tabela"][k]["vis"]) and achou["oculto"][k] is True, "sweduc: a correção passa nos visíveis e na suíte completa")
    okp, dfp = R.validar_patch("sweduc", achou["caminho"], X.aplicar(achou["d"], next(c for c in achou["candidatos"] if c["chave"] != k)))
    checar(okp and dfp.startswith("---"), "patch aplica com git apply --check numa worktree limpa")
checar(R.worktree_limpa("sweduc", 0), "worktree restaurada depois das execuções")
for repo in ("le", "sweduc", "mk"):
    o = R.REPOS[repo]["origem"]
    checar(not __import__("subprocess").run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=o, capture_output=True, text=True).stdout.strip(),
           "repositório original %s intocado" % repo)
try:
    C.ler("/nao/existe", "teste"); checar(False, "CLI recusa ler teste")
except AssertionError:
    checar(True, "CLI recusa ler partições de teste")
src_cli = open(os.path.join(RAIZ, "modelo-proprio", "lia_neural", "e15_cli.py")).read()
checar(src_cli.count("tarefas_teste.jsonl") == 1, "CLI só nomeia o arquivo de teste ao gravá-lo")

from lia_neural import e15_modelo as _MO
_a = {"id": "auto|x.c|10|==", "janela": [1, 30], "candidatos": [{"chave": "10:=="}, {"chave": "20:<"}]}
_b = {"id": "auto|x.c|10|==", "janela": [5, 34], "candidatos": [{"chave": "10:=="}, {"chave": "40:>"}]}
checar(_MO.chave_cache(_a) != _MO.chave_cache(_b), "cache da rede distingue tarefas auto-supervisionadas com mesmo id e janelas diferentes")

print("\n%d/%d testes ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

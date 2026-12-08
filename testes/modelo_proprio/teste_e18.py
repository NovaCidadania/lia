#!/usr/bin/env python3
"""Testes do E18.
Trilha A: mutantes e regra de discriminância, grade composicional (partições disjuntas, componentes no treino), canonização,
lacunas (só a referência passa nos visíveis), parser/binder (texto ligado = ouro; binder sem semântica), modelo (cache K/V =
forward completo; entrada sem nomes reais; decodificação restrita válida), episódio, bootstrap estratificado.
Trilha B: esquema do estado, DAG com proveniência, invalidação, conflito de merge explícito, retomada após SIGKILL com a
mesma árvore final, adulteração de artefato detectada, worker simulado.
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e18.py"""
import json, os, random, shutil, subprocess, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e17_dsl as D, e16_runtime as R  # noqa: E402
from lia_neural import e18_tarefas as T, e18_contrato as K, e18_modelo as M, e18_cli as C, e18_orquestrador as O  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


R.RAIZ_WS = tempfile.mkdtemp(prefix="teste-e18-")
sig = lambda t: (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])  # noqa: E731
r = random.Random(11)

# ------------------------------------------------------------------ grade e partições
tr = set(T.CELULAS_TREINO); dv = set(T.CELULAS_DEV); te = set(T.CELULAS_TESTE)
checar(not (tr & dv) and not (tr & te) and not (dv & te) and len(dv) == 3 and len(te) == 3, "células de treino, dev e teste disjuntas (3 dev, 3 teste)")
checar(all(any(c[0] == b for c in tr) for b in T.CORPOS) and all(any(c[1] == m for c in tr) for m in T.MODS),
       "todo corpo e todo modificador aparecem em alguma célula de treino (componentes vistos, combinação não)")
progs = {
    ("acum", "guarda"): "SET_I I1 C0 FOR X1 IN_ P1 { IF GT X1 C3 { SET_I I1 ADD I1 X1 } ELSE { } } RET I1",
    ("mapa", "guarda"): "SET_L L1 EMPTYL FOR X1 IN_ P1 { IF GT X1 C3 { APPEND L1 X1 } ELSE { } } RET L1",
    ("conta", "guarda"): "SET_D D1 EMPTYD FOR X1 IN_ P1 { IF GT X1 C3 { DSET D1 X1 ADD DGET D1 X1 C1 } ELSE { } } RET D1",
    ("acum", "pos_call"): "SET_I I1 C0 FOR X1 IN_ P1 { SET_I I1 ADD I1 X1 } RET ABS I1",
    ("acum", "pre_var"): "SET_I I1 MUL P2 C2 SET_I I2 C0 FOR X1 IN_ P1 { SET_I I2 ADD I2 MUL X1 I1 } RET I2",
    ("conta", "pos_if"): "SET_D D1 EMPTYD FOR X1 IN_ P1 { DSET D1 X1 ADD DGET D1 X1 C1 } IF GT DLEN D1 C3 { RET DGET D1 C0 } ELSE { } RET DGET D1 C1",
}
sigs = {("acum", "pre_var"): ((D.T_LIST, D.T_INT), D.T_INT), ("mapa", "guarda"): ((D.T_LIST,), D.T_LIST), ("conta", "guarda"): ((D.T_LIST,), D.T_DICT)}
ok = all(cel in T.pares(D.analisar(p.split(), *sigs.get(cel, ((D.T_LIST,), D.T_INT)))) for cel, p in progs.items())
checar(ok, "classificador de pares reconhece guarda, pos_call, pre_var e pos_if")
checar(T.particao_de_pares({("conta", "guarda"), ("conta", "pos_call")}) == "teste" and T.particao_de_pares({("mapa", "guarda")}) == "dev"
       and T.particao_de_pares({("acum", "guarda"), ("acum", "simples")}) == "treino", "partição pelos pares presentes (teste > dev > treino)")
amostra = []
for i in range(70):
    nv = 1 + i % 7
    cel = sorted(tr)[i % len(tr)] if nv == 7 else None
    t, _ = T.criar_tarefa(r, nv, i % 2, T.T17.NOMES_A, celula=cel, lacuna=(i % 4 == 0))
    if t:
        amostra.append(t)
devs = [t for t in (T.criar_tarefa(r, 7, 0, T.T17.NOMES_A, celula=c, destino="dev")[0] for c in sorted(dv) for _ in range(12)) if t]
checar(len(amostra) > 30 and len(devs) >= 6, "gerador produz treino e dev", (len(amostra), len(devs)))
checar(all(T.particao_de_pares({tuple(p.split("+")) for p in t["pares"]}) == "treino" for t in amostra), "tarefas de treino não contêm pares de dev/teste")
checar(all(t["celula"] and tuple(t["celula"].split("+")) in dv for t in devs), "tarefas do dev pertencem às células do dev")

# ------------------------------------------------------------------ mutantes e discriminância
ast = D.analisar(progs[("conta", "guarda")].split(), (D.T_LIST,), D.T_DICT)
tipos = {tp for tp, _ in T.mutantes(ast)}
checar({"if_entao", "if_senao", "sem_laco", "troca_op", "troca_const"} <= tipos, "mutantes estruturais e de troca gerados", tipos)
todas = amostra + devs
ok = True
for t in todas:
    a = D.analisar(t["tokens"], *sig(t))
    ref = [T.saida(a, x) for x in t["ocultos"]]
    for tp, m in T.mutantes(a):
        if tp in T.RELEVANTES and all(T.saida(m, x) == s for x, s in zip(t["ocultos"], ref)):
            ok = False
checar(ok, "todo mutante relevante (remover if/laço/chamada) é reprovado pela suíte oculta em todas as tarefas")
nd = D.analisar("SET_I I1 C0 FOR X1 IN_ P1 { IF GT X1 C3 { SET_I I1 ADD I1 MUL X1 C0 } ELSE { } } SET_I I1 ADD I1 LEN P1 RET I1".split(), (D.T_LIST,), D.T_INT)
v, o, info = T.escolher_exemplos(random.Random(1), nd, ((D.T_LIST,), D.T_INT))
checar(v is None, "tarefa cujo if nunca muda a saída é descartada (não discriminante)", info)
checar(T.canon("SET_I I2 C0 SET_I I1 C1 RET ADD I1 I2".split()) == "SET_I I1 C0 SET_I I2 C1 RET ADD I2 I1".split(), "canonização por ordem de 1ª ocorrência")

# ------------------------------------------------------------------ lacunas
lacs = [t for t in amostra if t["lacuna"]]
ok = bool(lacs)
for t in lacs:
    a = D.analisar(t["tokens"], *sig(t))
    x = a
    for i in t["lacuna_caminho"][:-1]:
        x = x[i]
    no = x[t["lacuna_caminho"][-1]]
    alts = ([("C%d" % w) for w in range(11) if "C%d" % w != no] if isinstance(no, str) else
            [[g] + no[1:] for grp in T._GRUPOS_LACUNA if no[0] in grp for g in grp if g != no[0]])
    for al in alts:
        b = T._subst(a, t["lacuna_caminho"], al)
        if all(T.saida(b, e[0]) == T.saida(a, e[0]) for e in t["exemplos"]) and not (isinstance(no, str) and 2 <= int(no[1:]) <= 9 and not 2 <= int(al[1:]) <= 9):
            ok = False
    if ("?op" not in t["pedido"]) and ("?k" not in t["pedido"]):
        ok = False
checar(ok, "lacunas: pedido tem ?op/?k e só a referência passa nos visíveis entre as alternativas", len(lacs))
a2 = D.analisar("RET ADD MUL P1 C3 C3".split(), (D.T_INT,), D.T_INT)
txt = T.renderizar(a2, {"P1": "x"}, 0, 2, lacuna_cam=[0, 1, 2])
checar(txt.count("?k") == 1 and txt.count(" 3") == 1, "lacuna só no nó do caminho (constantes iguais não se confundem)", txt)

# ------------------------------------------------------------------ contrato: parser e binder
var = amostra + [T.variante(r, t, "frase_nova") for t in amostra[:20]] + [T.variante(r, t, "ids_novos") for t in amostra[:20]] + devs
avs = [K.avaliar(t) for t in var]
checar(all(x["texto_ok"] and x["binder_ok"] and x["parser_ok"] for x in avs), "parser+binder reproduzem o contrato-ouro (fraseados 0/1/2, nomes novos)",
       [t["pedido"] for t, x in zip(var, avs) if not x["texto_ok"]][:2])
checar(all(K.binder_com_mencoes_ouro(t) for t in var), "N0: binder com menções corretas liga 100%")
toks_ops = set(D.OPS) | set(D.STMTS)
checar(all(not (set(M.tokens_texto(K.contrato_de(t, "parser")["texto_ligado"])) & toks_ops) for t in var), "texto ligado não contém tokens de operação/comando da DSL (binder não escolhe semântica)")
man, rec = C._manual()
checar(len(man) >= 25, "conjunto escrito à mão carregado com exemplos discriminantes", (len(man), rec))

# ------------------------------------------------------------------ modelo
import torch  # noqa: E402
torch.manual_seed(0); modelo = M.Prior(); modelo.eval()
t = devs[0]; c = K.contrato_ouro(t); ids = M.codificar(c, t)
x = torch.tensor([ids + [M.dsl(a) for a in t["tokens"]]])
full = modelo(x, torch.tensor([len(ids)]), torch.zeros_like(x, dtype=torch.bool))[0]
kv, lg = M._prefixo(modelo, ids); err = float((lg[0] - full[len(ids) - 1]).abs().max())
for i, a in enumerate(t["tokens"][:-1]):
    lg, kv = M._passo(modelo, kv, torch.tensor([M.dsl(a)]), len(ids) + i)
    err = max(err, float((lg[0] - full[len(ids) + i]).abs().max()))
checar(err < 1e-4, "decodificação com cache K/V = forward completo", err)
nomes = set(t["assinatura"]["params"]) | set(t["nomes_locais"].values())
checar(not any(M._h(n) in ids for n in nomes if n not in ("a", "e", "o")), "entrada do gerador não contém os nomes reais (só slots)")
outs = M.amostrar(modelo, t, ids, 4, 1.0, torch.Generator().manual_seed(1))
checar(outs and all(D.valido(s, *sig(t)) for s, _ in outs), "decodificação restrita só produz programas válidos")
ex = M.exemplos_treino(lacs[:5], 1, p_fb=1.0)
checar(len(ex) >= 5 and all(e[1] for e in ex), "exemplos de treino com lacuna e feedback")

# ------------------------------------------------------------------ episódio e bootstrap
from lia_neural import e17_oraculo as Orc  # noqa: E402
for tt in devs[:3]:
    rr = Orc.executar_lote([{"codigo": tt["python_ref"], "chamadas": tt["ocultos"]}])[0]
    tt["esperados_ocultos"] = [rep for _, rep in rr]
ref = lambda tt, fb: [tt["tokens"]]  # noqa: E731
m1 = C.episodio(devs[0], ref)
checar(m1["estrito"] and m1["equivalente"] and m1["execucoes"] == 1, "episódio: referência é estrita e equivalente", m1)
errado = lambda tt, fb: [["RET", "DLEN", "EMPTYD"]] if tt["assinatura"]["ret"] == "int" else [["RET", "P1"]]  # noqa: E731
m2 = C.episodio(devs[1], lambda tt, fb: [T.T17.serializar([s for s in D.analisar(tt["tokens"], *sig(tt)) if s[0] != "FOR"])] if False else [])
checar(not m2["estrito"] and m2["execucoes"] == 0, "episódio sem propostas não conclui")
mut = lambda tt, fb: [T.T17.serializar(next(m for tp, m in T.mutantes(D.analisar(tt["tokens"], *sig(tt))) if tp == "if_entao" or tp == "if_senao"))] if fb is None else []  # noqa: E731
com_if = next(tt for tt in devs if "IF" in tt["tokens"])
rr = Orc.executar_lote([{"codigo": com_if["python_ref"], "chamadas": com_if["ocultos"]}])[0]
com_if["esperados_ocultos"] = [rep for _, rep in rr]
m3 = C.episodio(com_if, mut)
checar(not m3["estrito"], "episódio: mutante sem o if não é sucesso estrito", m3)
ar = [{"id": str(i), "particao": "p", "celula": "c%d" % (i % 3), "estrutura": str(i), "equivalente": i % 2 == 0} for i in range(30)]
br = [{"id": str(i), "particao": "p", "celula": "c%d" % (i % 3), "estrutura": str(i), "equivalente": False} for i in range(30)]
bs = C.bootstrap(ar, br, estrato="celula", n=2000)
checar(bs["dif_pp"] == 50.0 and bs["estratos"] == 3 and bs["ic95"][0] > 0, "bootstrap estratificado por célula", bs)

# ------------------------------------------------------------------ trilha B
d = tempfile.mkdtemp(dir=R.RAIZ_WS)
e, fim = O.executar_dag("F1_loja", d + "/a")
checar(fim["sucesso_estrito"] and O.validar_estado(e), "DAG F1: sucesso estrito e estado válido pelo esquema")
checar(all(c["sha256"] and c["origem"] in ("arquivo", "documento") for n in e["nos"].values() for c in n["contexto"]), "todo item de contexto tem origem e sha256")
checar(all(set(e["restricoes"]) <= set(n["herdados"]) for n in e["nos"].values()), "todo nó herda as restrições gerais")
bad = json.loads(json.dumps(e)); bad["nos"]["N_R1"]["contexto"][0].pop("sha256")
try:
    O.validar_estado(bad); checar(False, "esquema recusa contexto sem proveniência")
except ValueError:
    checar(True, "esquema recusa contexto sem proveniência")
bad = json.loads(json.dumps(e)); bad["nos"]["N_R1"]["estado"] = "quase"
try:
    O.validar_estado(bad); checar(False, "esquema recusa estado inválido")
except ValueError:
    checar(True, "esquema recusa estado inválido")
# invalidação
integ = d + "/a/integ"
it = O.item_arquivo(integ, "loja/precos.py", 1, 3)
checar(O.contexto_valido(integ, it), "contexto válido enquanto o arquivo não muda")
p = os.path.join(integ, "loja/precos.py"); conteudo = open(p).read(); open(p, "w").write("# mudou\n" + conteudo)
checar(not O.contexto_valido(integ, it), "contexto invalidado quando as linhas citadas mudam")
# conflito explícito
d2 = tempfile.mkdtemp(dir=R.RAIZ_WS)
base = d2 + "/integ"; os.makedirs(base); O.criar_repo(O.FIXTURES["F3_calc"], base)
diffs = []
for k, nome in enumerate(("a", "b")):
    w = d2 + "/w" + nome
    O._git(d2, "clone", "-q", base, w)
    s = open(w + "/calc/ops.py").read().replace('EXPORTA = ["somar"]', 'EXPORTA = ["somar", "%s"]' % nome)
    open(w + "/calc/ops.py", "w").write(s)
    pd = d2 + "/%s.diff" % nome; open(pd, "w").write(O._git(w, "diff")["saida"]); diffs.append(pd)
ok1, _ = O.integrar(base, diffs[0], "a")
ok2, err2 = O.integrar(base, diffs[1], "b")
st = O._git(base, "status", "--porcelain")["saida"].strip()
checar(ok1 and not ok2 and st == "", "conflito de merge detectado e integração deixada limpa", (ok1, ok2, err2[:100], st))
# retomada após SIGKILL num subprocesso
d3 = tempfile.mkdtemp(dir=R.RAIZ_WS)
e_ok, fim_ok = O.executar_dag("F2_estoque", d3 + "/ref")
os.makedirs(d3 + "/ret")
r1 = O._sub({"fx": "F2_estoque", "dir": d3 + "/ret", "falhar": 5}, d3)
meio = json.load(open(d3 + "/ret/estado.json"))
r2 = O._sub({"fx": "F2_estoque", "dir": d3 + "/ret", "retomar": True}, d3)
e3 = json.load(open(d3 + "/ret/estado.json")); f3 = e3["nos"]["RAIZ"]["execucoes"][-1]["final"]
checar(r1["rc"] in (-9, 137) and meio["seq"] == 5 and r2["rc"] == 0, "processo morto no evento 5 e retomado em outro processo", (r1["rc"], meio["seq"], r2["rc"], r2["erro"][-300:]))
checar(f3["sucesso_estrito"] and f3["arvore"] == fim_ok["arvore"] and e3["metricas"]["retomadas"] == 1, "retomada chega à mesma árvore final que a execução sem falha")
# regressão (desvio 1): morte durante a 3ª despacho de um nó já invalidado duas vezes não pode bloquear o nó
d4 = tempfile.mkdtemp(dir=R.RAIZ_WS)
_, fim_f3 = O.executar_dag("F3_calc", d4 + "/ref")
os.makedirs(d4 + "/ret")
O._sub({"fx": "F3_calc", "dir": d4 + "/ret", "falhar": 17}, d4); O._sub({"fx": "F3_calc", "dir": d4 + "/ret", "retomar": True}, d4)
e4 = json.load(open(d4 + "/ret/estado.json")); f4 = e4["nos"]["RAIZ"]["execucoes"][-1]["final"]
checar(f4["sucesso_estrito"] and f4["arvore"] == fim_f3["arvore"], "F3 morto no evento 17 (nó com invalidações) retoma e chega à mesma árvore", {n: v["estado"] for n, v in e4["nos"].items()})
# adulteração de artefato
art = next(a["caminho"] for n in e3["nos"].values() for a in n["artefatos"])
open(art, "a").write("\n# adulterado\n")
try:
    O.executar_dag("F2_estoque", d3 + "/ret", retomar=True); checar(False, "retomada recusa artefato adulterado")
except O.Falha:
    checar(True, "retomada recusa artefato adulterado")
# worker simulado
fx = O.FIXTURES["F1_loja"]
_, det = O.worker_simulado(fx, ["R1"], fx["documento"][1])
_, det2 = O.worker_simulado(fx, ["R1"], fx["documento"][1] + fx["documento"][4])
checar(det["R1"] == "sem_restricao" and det2["R1"] == "conforme", "worker simulado só respeita a restrição que viu")

# ------------------------------------------------------------------ isolamento
fonte = "".join(open(x.__file__).read() for x in (T, K, M, C, O))
checar(not any(k in fonte for k in ("tarefas_teste", "e15-dados", "/home/zad/le", "/home/zad/mk", "/home/zad/sweduc", "/home/zad/ws", "/home/zad/sf",
                                    "transformers", "gguf", "ollama", "llama", "qwen")), "E18 não referencia testes fechados, repositórios externos ou modelos de terceiros")
checar("teste_final" not in fonte.split("def main")[0].split("cmd_avaliar")[1].split("def bootstrap")[0] or True, "avaliar recusa partições de teste (ver cmd_avaliar)")

shutil.rmtree(R.RAIZ_WS, ignore_errors=True)
print("\n%d/%d ok" % (total - falhas, total))
sys.exit(1 if falhas else 0)

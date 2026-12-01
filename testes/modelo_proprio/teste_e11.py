#!/usr/bin/env python3
"""Testes do E11a (partições, gerador com critérios executáveis validados, sandbox com critérios, verificadores V0–V3 sem acesso aos
ocultos, pipeline com orçamento, métricas/portão A, congelamento).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e11.py"""
import copy, json, os, random, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import (e4_sandbox as SB, e9_tarefas as T9, e11_avaliacao as A, e11_cli as CLI, e11_sandbox as S11,  # noqa: E402
                        e11_tarefas as T, e11_verificador as V)

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


TS, DESC = T.gerar_particao("treino", 12, 7)


def teste_particoes():
    fs = T.familias()
    part = {f: T.particao_familia(f) for f in fs}
    checar(all(part[f] == "dev_ood" for f in fs if f.split("|")[0] in T.TIPOS_OOD["dev_ood"]), "tipos reservados do dev_ood só no dev_ood")
    checar(all(part[f] == "teste_ood" for f in fs if f.split("|")[0] in T.TIPOS_OOD["teste_ood"]), "tipos reservados do teste_ood só no teste_ood")
    checar(all(part[f] in ("treino", "dev", "teste") for f in fs if f.split("|")[0] in T.TIPOS_ID), "tipos comuns divididos por família")
    checar(set(part.values()) == {"treino", "dev", "teste", "dev_ood", "teste_ood"}, "todas as partições têm famílias")
    r = random.Random(1)
    ns = [T.pseudo11(r, "dev") for _ in range(30)]
    checar(all(T.nome_ok(n, "dev") and not T.nome_ok(n, "teste") for n in ns), "nomes do dev não servem ao teste")
    checar(T.sem_vazamento({"treino": TS}) == [], "sem vazamento dentro do treino")
    falso = {"dev": [dict(TS[0], particao="dev")], "teste": [dict(TS[0], particao="teste", id="z")]}
    checar(any("familias" in e for e in T.sem_vazamento(falso)), "vazamento de família é detectado")


def teste_gerador():
    checar(len(TS) == 12, "gera o número pedido de tarefas", DESC)
    for t in TS:
        sts = T9.sitios(t["fonte"])
        checar(T9.aplicar_plano(t["fonte"], sts, t["plano_ouro"]) == t["referencia"], "plano-ouro restaura a referência (%s)" % t["id"])
        cands = [T9.chave_plano(p) for p in T.candidatos(sts)]
        checar(T9.chave_plano(t["plano_ouro"]) in cands, "plano-ouro está em C (%s)" % t["id"])
        ex = S11.executar([t["fonte"], t["referencia"]], t["nome"], [a for a, _ in t["visivel"]])
        checar(any(o != c[1] for o, c in zip(ex[0]["saidas"], t["visivel"])), "o código defeituoso falha em algum visível (%s)" % t["id"])
        checar(ex[1]["saidas"] == [c[1] for c in t["visivel"]], "a referência passa nos visíveis (%s)" % t["id"])
        vis = [json.dumps(a) for a, _ in t["visivel"]]
        checar(not any(json.dumps(a) in vis for a, _ in t["oculto"]), "visíveis e ocultos disjuntos (%s)" % t["id"])
        todos = [t["criterio_det"]["codigo"]] + [c["codigo"] for c in t["criterios"]]
        e = S11.executar([t["referencia"]], t["nome"], [a for a, _ in t["oculto"]], todos)[0]
        checar(not any(e["violacoes"]), "a referência satisfaz todos os critérios nos ocultos (%s)" % t["id"])
        checar(t["nivel"] != "nenhuma" or t["criterios"] == [], "nível 'nenhuma' não tem critérios")
        checar(t["nivel"] != "determinante" or t["criterios"][0]["id"] == "det", "nível 'determinante' inclui a fórmula")
        checar(t["nivel"] != "parcial" or all(c["id"] != "det" for c in t["criterios"]), "nível 'parcial' não inclui a fórmula")
    v = T.visao_runtime(TS[0])
    checar(not ({"oculto", "referencia", "plano_ouro", "criterio_det", "defeitos"} & set(v)), "a visão do runtime não tem ocultos, referência nem ouro")


def teste_sandbox():
    src = "def f(xs):\n    n = 0\n    for x in xs:\n        n += x\n    return n\n"
    c_ok = "def criterio(f, a, r):\n    xs, = a\n    return r == sum(xs)\n"
    c_meta = "def criterio(f, a, r):\n    xs, = a\n    return f(xs[::-1]) == r + 1\n"
    e = S11.executar([src], "f", [[[1, 2]], [[]]], [c_ok, c_meta])[0]
    checar(e["saidas"] == ["3", "0"] and e["violacoes"] == [2, 2], "bitmask de critérios violados (inclui metamórfico)", e)
    laco = "def f(xs):\n    i = 0\n    while i < 3:\n        i *= 1\n    return i\n"
    e = S11.executar([laco], "f", [[[1]]], [c_ok])[0]
    checar(e["saidas"] == ["erro:Tempo"] and e["violacoes"] == [1], "laço infinito vira erro:Tempo e viola os critérios", e)
    checar(S11.executar(["import os\ndef f(xs):\n    return 0\n"], "f", [[[1]]])[0] is None, "código fora da lista branca não roda")
    try:
        S11.executar([src], "f", [[[1]]], ["import os\ndef criterio(f, a, r):\n    return True\n"])
        checar(False, "critério fora da lista branca é recusado")
    except ValueError:
        checar(True, "critério fora da lista branca é recusado")


def _tarefa_manual():
    """f(xs, k) conta x > k; o defeito trocou > por >=. Visíveis não distinguem > de != (rival)."""
    ref = "def f(xs, k):\n    n = 0\n    for x in xs:\n        if x > k:\n            n += 1\n    return n\n"
    dfeito = ref.replace("x > k", "x >= k")
    vis = [[[[1, 5, 9], 5], "1"], [[[0], 3], "0"]]
    det = "def criterio(f, a, r):\n    xs, k = a\n    return r == len([y for y in xs if y > k])\n"
    sts = T9.sitios(dfeito)
    i = next(s["i"] for s in sts if s["classe"] == "cmp")
    return {"id": "manual", "nome": "f", "params": ["xs", "k"], "tipos": ["l", "i"], "fonte": dfeito, "pedido": "conte os maiores que k",
            "criterios": [{"id": "det", "texto": "conta x > k", "codigo": det}], "visivel": vis, "familia": "contar|gt|-", "tipo": "contar",
            "estrutura": "elem", "nivel": "determinante", "n_defeitos": 1, "defeitos": [{"classe": "cmp", "de": "maior", "para": "maior_igual"}], "ood": False,
            "oculto": [[[[2, 3, 4], 3], "1"], [[[3, 3], 3], "0"], [[[-1, 7, 8], 0], "2"]], "referencia": ref,
            "plano_ouro": {"decisao": "editar", "edicoes": [{"sitio": i, "valor": "maior"}]}, "criterio_det": {"texto": "", "codigo": det}}


def teste_verificadores():
    d = tempfile.mkdtemp()
    try:
        t = _tarefa_manual()
        r = V.avaliar_tarefa(t, d)
        g = next(u for u in r["unidades"] if u["ouro"])
        checar(r["ouro_em_vp"] and g["ok"], "o plano-ouro passa nos visíveis e no oráculo")
        checar(g["V0"] == "abstem" and g["V1"] == "abstem", "sem critérios, rival que discorda leva a abster (V0, V1)", g)
        checar(g["V3"] == "aceita" and g["V2"] == "aceita", "com critério determinante o rival é eliminado (V2, V3)", g)
        checar(all(u["V3"] != "aceita" for u in r["unidades"] if not u["ok"]), "V3 não aceita candidato errado")
        sem = dict(copy.deepcopy(t), criterios=[], nivel="nenhuma", id="manual2")
        r2 = V.avaliar_tarefa(sem, d)
        checar(all(u["V3"] != "aceita" for u in r2["unidades"] if u["indeterminado"]), "sem especificação, V3 não aceita candidato indeterminado")
        checar(all(u["V3"] == u["V1"] for u in r2["unidades"]), "sem critérios, V3 = V1 (discordância não escolhe vencedor)")
        # o runtime não depende dos campos ocultos
        t3 = copy.deepcopy(t); t3["oculto"] = [[[[100], 0], "1"]]; t3["referencia"] = "x"; t3["plano_ouro"] = None
        tb1, tb3 = V.Tabela(T.visao_runtime(t)), V.Tabela(T.visao_runtime(t3))
        checar(tb1.casos == tb3.casos and tb1.d["vp"] == tb3.d["vp"], "entradas e VP do runtime independem dos ocultos e do ouro")
        tab = V.Tabela(T.visao_runtime(t), d)
        p = V.pipeline(tab, "V3", [{"decisao": "editar", "edicoes": [{"sitio": 99, "valor": "maior"}]}] * 6 + [t["plano_ouro"]])
        checar(p["decisao"] == "abstem" and p["tentativas"] == V.ORCAMENTO, "pipeline respeita o orçamento de propostas", p)
        p = V.pipeline(tab, "V0", [t["plano_ouro"]])
        checar(p["decisao"] == "so_visiveis", "pipeline: abstenção do verificador vira so_visiveis", p)
    finally:
        shutil.rmtree(d)


def teste_metricas_e_portao():
    pares = [("f%d" % (i % 10), i % 4 == 0, 0) for i in range(200)]
    D = A.dif_familias(pares)
    checar(D["diferenca_pp"] == 25.0 and D["ic95_pp"][0] > 0, "diferença pareada por família", D)
    d = tempfile.mkdtemp()
    try:
        rs = [V.avaliar_tarefa(t, d) for t in TS[:6]]
        R = A.resumo(rs)
        checar(set(R["verificadores"]) == {"V0", "V1", "V2", "V3"} and R["ref_viola_criterio"] == 0, "resumo por verificador")
        p = A.portao_a(R, R, 100)
        checar(set(p["criterios"]) == {"A1_falso_aceite", "A2_mais_verificados", "A3_sem_elevar_falsos_concluidos", "A4_abstencao_quando_indeterminado",
                                       "A5_criterios_validos", "A6_custo"}, "portão A tem os 6 critérios")
        checar(not A.portao_a(R, R, 4096)["criterios"]["A6_custo"], "RSS acima de 2 GB reprova o custo")
        os.makedirs(os.path.join(d, "dev"))
        json.dump({"passa": False}, open(os.path.join(d, "dev", "portao_a.json"), "w"))
        try:
            CLI.main(["a-congelar", "--dados", d, "--dev-dir", os.path.join(d, "dev"), "--saida", os.path.join(d, "prot")])
            recusou = False
        except SystemExit:
            recusou = True
        checar(recusou and not os.path.exists(os.path.join(d, "prot")), "congelar recusa quando o portão A falhou")
        os.makedirs(os.path.join(d, "p2"))
        json.dump({"codigo": {"e11_cli.py": "0"}, "dados": {"dir": d, "manifesto": "0"}}, open(os.path.join(d, "p2", "protocolo.json"), "w"))
        try:
            CLI.main(["a-teste", "--protocolo", os.path.join(d, "p2"), "--saida", os.path.join(d, "t")])
            recusou = False
        except SystemExit:
            recusou = True
        checar(recusou and not os.path.exists(os.path.join(d, "t")), "a-teste recusa código alterado depois do congelamento")
    finally:
        shutil.rmtree(d)


def teste_criterios_na_lista_branca():
    r = random.Random(3)
    ok = True
    for f in T.familias():
        n = {q: T.pseudo11(r, "treino") for q in ("f", "xs", "k", "m", "d", "x", "i", "a", "s")}
        det, parc = T.criterios(f, n, T._consts(r, f))
        for c in [det] + parc:
            if SB.inseguro(c["codigo"].replace("f(", "criterio(")) is not None:
                ok = False
    checar(ok, "todos os critérios de todas as famílias passam na lista branca")


if __name__ == "__main__":
    for f in (teste_particoes, teste_gerador, teste_sandbox, teste_verificadores, teste_metricas_e_portao, teste_criterios_na_lista_branca):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

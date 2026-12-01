#!/usr/bin/env python3
"""Testes do E10 (partições, contrato de interpretação, composição determinística, auditor independente, runtime que só decide com
evidência, estado com hash, métricas e portão, treino curto e ablações, linhas de base K/T, protocolo congelado).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e10.py"""
import copy, json, os, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import (e5_programas as P, e9_runtime as RT9, e9_tarefas as T9, e10_auditoria as AU, e10_avaliacao as A,  # noqa: E402
                        e10_cli as CLI, e10_modelo as MO, e10_runtime as RT, e10_tarefas as T)

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


MIX = {"uma": 2, "uma_ref": 1, "cumulativa": 2, "seq_mesmo": 1, "seq_dif": 1, "substituicao": 1, "distrator": 1, "contr_acum": 1, "contr_pres": 1,
       "amb_ref": 1, "amb_alt": 1, "insuficiente": 1, "fora": 1, "par": 1}
TR, DESC_TR = T.gerar_bloco("treino", 5, 0, MIX, AU.auditar)
DV, _ = T.gerar_bloco("dev", 5, 0, MIX, AU.auditar)
OOD, _ = T.gerar_bloco("dev_ood", 5, 0, T.mistura_ood("dev_ood", 1), AU.auditar)
SRC = "def f(a, b):\n    s = 0\n    if a < b:\n        s = a + b\n    if b < a:\n        s = s + 1\n    return min(s, 3)\n"
STS = T9.sitios(SRC)


def _it(*cls):
    return {"versao": T.VERSAO_INTERP, "clausulas": [dict(zip(("papel", "relacao", "sitios", "valor"), c)) for c in cls]}


def _idx(classe, atual):
    return [s["i"] for s in STS if s["classe"] == classe and s["atual"] == atual]


def teste_particoes_e_gramatica():
    checar(not T.nome_ok("troque", "treino") and not T.nome_ok("lugar", "dev"), "nomes nunca coincidem com palavras da gramática")
    checar(all(T.regiao("familia|" + t["familia"]) and T.parte10("familia|" + t["familia"]) == t["particao"] for t in TR + DV + OOD),
           "famílias só da região treino E5 ∩ treino E9, redivididas com o sal do E10")
    erros = T.sem_vazamento({"treino": TR, "dev": DV, "dev_ood": OOD})
    checar(all(e.startswith("vocabulário") for e in erros), "sem vazamento de famílias, nomes, esqueletos, referências, estruturas", erros)
    checar(T.cobertura() == [] and not (T.COMBOS10["dev"] & T.COMBOS10["teste"]) and not (set(T.OOD["dev_ood"]) & set(T.OOD["teste_ood"])),
           "combinações e estruturas reservadas disjuntas; toda operação e moldura têm combinação no treino")
    checar(all(t["estrutura"] <= 2 and not t["combo_reservado"] for t in TR) and all(t["estrutura"] == 3 for t in OOD),
           "treino sem 3 cláusulas e sem combinação reservada; dev_ood só com 3 cláusulas")
    cls, cons = T.dividir("Ajuste f: use a mais b. Na verdade, em vez disso, use a menos b ou então troque a soma por subtração.")
    checar(len(cls) == 3 and cons == [". Na verdade, em vez disso, ", " ou então "], "divisão determinística pelos conectores")
    checar(all(len(T.dividir(t["instrucao"])[0]) == t["estrutura"] for t in TR + DV + OOD), "a divisão recupera o número de cláusulas do rótulo")


def teste_contrato_e_composicao():
    a = _idx("arit", "somar"); c = _idx("cmp", "menor")
    checar(len(a) == 2 and len(c) == 2, "sítios do código de exemplo", STS)
    ok = T.validar_interpretacao(_it(("editar", "inicio", [a[0]], "subtrair")), 1, STS)[0]
    checar(ok, "interpretação válida passa")
    for it, n, mot in ((_it(("editar", "acumula", [a[0]], "subtrair")), 1, "relacao_fora_de_posicao"),
                       (_it(("editar", "inicio", [a[0]], "maior")), 1, "classe_incompativel"),
                       (_it(("fora", "inicio", [a[0]], None)), 1, "fora_com_sitios"),
                       (_it(("editar", "inicio", [99], "somar")), 1, "sitio_inexistente"),
                       (_it(("editar", "inicio", [a[0]], "subtrair")), 2, "numero_de_clausulas"),
                       (_it(("preservar", "inicio", [a[0]], "somar")), 1, "valor_sem_editar")):
        checar(T.validar_interpretacao(it, n, STS) == (False, mot), "pré-condição rejeita: %s" % mot, T.validar_interpretacao(it, n, STS))
    comp = lambda *cls: T.compor(_it(*cls), STS)  # noqa: E731
    r = comp(("editar", "inicio", [a[0]], "subtrair"), ("editar", "acumula", [c[0]], "maior"))
    checar(r["estado"] == "consistente" and len(r["plano"]["edicoes"]) == 2, "acumula em sítios distintos: duas edições")
    checar(comp(("editar", "inicio", [a[0]], "subtrair"), ("editar", "acumula", [a[0]], "multiplicar"))["estado"] == "contraditorio",
           "acumula no mesmo sítio com valores diferentes: contradição formal")
    r = comp(("editar", "inicio", [a[0]], "subtrair"), ("editar", "sequencia", [a[0]], "multiplicar"))
    checar(r["estado"] == "consistente" and r["plano"]["edicoes"] == [{"sitio": a[0], "valor": "multiplicar"}], "sequência no mesmo sítio: a última vale")
    checar(len(comp(("editar", "inicio", [a[0]], "subtrair"), ("editar", "sequencia", [c[0]], "maior"))["plano"]["edicoes"]) == 2,
           "sequência em sítios distintos acumula")
    r = comp(("editar", "inicio", [c[0]], "maior"), ("editar", "substitui", [a[0]], "subtrair"))
    checar(r["plano"]["edicoes"] == [{"sitio": a[0], "valor": "subtrair"}], "substitui descarta a cláusula anterior")
    checar(comp(("editar", "inicio", [a[0]], "subtrair"), ("editar", "alternativa", [c[0]], "maior"))["acao"] == "pedir_esclarecimento",
           "alternativa: pedir esclarecimento")
    checar(comp(("editar", "inicio", [], "subtrair"))["estado"] == "insuficiente" and comp(("editar", "inicio", a, "subtrair"))["estado"] == "ambiguo",
           "0 sítios: insuficiente; 2 sítios: ambíguo")
    checar(comp(("preservar", "inicio", [a[0]], None), ("editar", "acumula", [a[0]], "subtrair"))["estado"] == "contraditorio",
           "preservar e editar o mesmo sítio: contradição")
    checar(comp(("fora", "inicio", [], None))["acao"] == "abster" and comp(("editar", "inicio", [a[0]], "somar"))["estado"] == "sem_mudanca",
           "fora do escopo e sem mudança: abster")


def teste_auditor():
    todas = TR + DV + OOD
    checar(all(AU.auditar(t) == [] for t in todas), "auditor confirma os rótulos gerados")
    checar(all(AU.compor_proprio(t["interp_ouro"], T9.sitios(t["fonte"]))[0] == t["estado_ouro"] for t in todas),
           "composição reimplementada no auditor concorda com a do runtime")
    t = next(x for x in todas if x["acao_ouro"] == "editar" and x["interp_ouro"]["clausulas"][0]["valor"])
    u = copy.deepcopy(t); u["interp_ouro"]["clausulas"][0]["valor"] = next(v for v in T.VALORES if v != t["interp_ouro"]["clausulas"][0]["valor"])
    checar(any(p.startswith("interpretacao_diverge") for p in AU.auditar(u)), "auditor detecta rótulo adulterado")
    c = next(x for x in todas if x["estado_ouro"] == "contraditorio" and x["estrutura"] == 2)
    u = copy.deepcopy(c); u["instrucao"] = u["instrucao"].replace(c["conectores"][0], ". Na verdade, em vez disso, ")
    checar(any(p.startswith(("marcador", "composicao", "interpretacao")) for p in AU.auditar(u)), "contradição com marcador de substituição é rejeitada")
    txt = "use vesi mais lote, e não vesi menos lote"
    checar(AU.ler_clausula(txt) and AU.ler_clausula(txt)[0]["negs"] == ["subtrair"], "menção negativa é extraída (caso do E9)")
    checar(sum(DESC_TR.values()) >= 0 and all(":" in k for k in DESC_TR), "descartes registrados por causa", DESC_TR)


def teste_runtime():
    d = tempfile.mkdtemp()
    try:
        t = next(x for x in DV if x["tipo"] == "uma")
        ouro = lambda v: [{"interpretacao": t["interp_ouro"]}]  # noqa: E731
        vistas = []
        r = RT.resolver(t, "ouro", lambda v: vistas.append(v) or ouro(v), os.path.join(d, "e"), os.path.join(d, "c"))
        checar(r["decisao"] in ("verificada", "so_visiveis") and r["tentou_editar"], "interpretação-ouro de edição chega a um plano verificado ou só-visíveis")
        if r["decisao"] == "verificada":
            checar(RT9.oraculo(t, r["fonte"]), "plano verificado passa no oráculo")
        checar(all("oculto" not in v and all(c not in json.dumps(v) for c in [json.dumps(x[0]) for x in t["oculto"][:3]]) for v in vistas),
               "a visão do sistema não contém os testes ocultos")
        e = json.load(open(os.path.join(d, "e", "ouro__%s.json" % t["id"])))
        checar(RT.validar_estado(e), "estado gravado é válido e selado")
        e["decisao"] = "abster"
        checar(not RT.validar_estado(e), "estado adulterado é detectado")
        a = next(x for x in DV if x["estado_ouro"] == "ambiguo")
        ra = RT.resolver(a, "ouro", lambda v: [{"interpretacao": a["interp_ouro"]}], None, os.path.join(d, "c"))
        checar(ra["decisao"] == "pedir_esclarecimento" and ra["estado"] == "ambiguo", "ambiguidade composta: pedir esclarecimento")
        ruim = {"interpretacao": {"versao": T.VERSAO_INTERP, "clausulas": []}}
        rr = RT.resolver(t, "x", lambda v: [ruim], None, os.path.join(d, "c"))
        checar(rr["interp_invalidas"] == 1 and rr["decisao"] == "abstem", "interpretação inválida é rejeitada sem efeito e consome tentativa")
        m = RT.medir(a, dict(ra, decisao="verificada", fonte=a["ref"]), True)
        checar(m["falso_concluido"] and not m["sucesso"], "concluir numa tarefa ambígua é falso concluído")
        m = RT.medir(a, ra, True)
        checar(m["sucesso"] and m["sucesso_estrito"], "pedir esclarecimento com o estado certo e interpretação exata é sucesso estrito")
        c2 = next(x for x in DV if x["tipo"] == "cumulativa")
        viz = RT.Tabela(RT9.contexto(c2), T9.sitios(c2["fonte"]), os.path.join(d, "c")).vizinhos(c2["plano_ouro"])
        k0 = T9.chave_plano(c2["plano_ouro"])
        checar(viz and all(T9.chave_plano(v) != k0 for v in viz) and any(len(v["edicoes"]) == 1 for v in viz),
               "vizinhos do plano: retirar uma edição ou trocar o valor de uma")
    finally:
        shutil.rmtree(d)


def teste_metricas():
    rx = [{"id": str(i), "familia": "f%d" % (i % 4), "sucesso_estrito": i % 8 < 4, "interp_exata": True} for i in range(40)]
    ry = [dict(r, sucesso_estrito=False) for r in rx]
    dd = A.dif_familias(rx, ry)
    checar(dd["diferenca_pp"] == 50.0 and dd["ic95_pp"][0] > 0, "diferença pareada por família", dd)
    S = {"K1": {"runtime": {"estrito_pct": 10}}, "T1": {"runtime": {"estrito_pct": 30}}, "busca": {"runtime": {"estrito_pct": 5}},
         "aleatorio": {"runtime": {"estrito_pct": 1}}}
    checar(A.melhor_simples(S, 1) == "T1", "melhor linha de base simples pelo sucesso estrito")
    base = {"resultados": rx, "runtime": {"falsos_concluidos": 0, "pedir_ok": 1, "contradicao_ok": 1, "execucao": 1, "estrito_pct": 50}}
    Sx = {"P1": base, "P1_sem_pedido": {"resultados": [dict(r, interp_exata=False) for r in rx], "runtime": base["runtime"]},
          "K1": {"resultados": ry, "runtime": {"estrito_pct": 0}}, "T1": {"resultados": ry, "runtime": {"estrito_pct": 0}},
          "busca": {"resultados": ry, "runtime": {"estrito_pct": 0}}, "aleatorio": {"resultados": ry, "runtime": {"estrito_pct": 0}}}
    D = A.comparacoes(Sx, 1)
    c = A.criterios(Sx, D, Sx, D, 1, True)
    checar(all(c.values()), "portão passa quando todas as condições valem", c)
    c = A.criterios(Sx, D, Sx, D, 1, False)
    checar(not c["6_auditoria"], "auditoria com problema reprova o portão")
    Sx["P1"] = dict(base, runtime=dict(base["runtime"], falsos_concluidos=1))
    checar(not A.criterios(Sx, D, Sx, D, 1, True)["1_zero_falsos"], "um falso concluído reprova a semente")


def teste_treino_ablacoes_e_simples():
    d = tempfile.mkdtemp()
    try:
        res = MO.treinar(TR, DV, os.path.join(d, "p"), variante="completo", semente=1, passos=30, avaliar_cada=15, threads=1)
        pl, _ = MO.carregar(os.path.join(d, "p", "interp.pt"))
        t = DV[0]
        vis = MO.visao_de_tarefa(t, T9.sitios(t["fonte"]))
        its = pl.propor(vis)
        checar(res["passos"] == 30 and its and all(len(x["interpretacao"]["clausulas"]) == t["estrutura"] for x in its),
               "rede treina, seleciona no dev e propõe interpretações por cláusula")
        checar(all(x["interpretacao"]["clausulas"][0]["relacao"] == "inicio" for x in its), "máscara estrutural: 'inicio' na 1ª cláusula")
        vt = MO.visao_de_tarefa(t, T9.sitios(t["fonte"]), True)
        voc = set(MO.vocabulario(TR)["texto"])
        j = t["estrutura"] - 1
        cp, cc, ce, ch = (MO.codificar(vt, j, voc, v) for v in ("sem_pedido", "sem_composicao", "sem_estado", "sem_historico"))
        cf = MO.codificar(vt, j, voc, "completo")
        checar(cp["foco"] in (["<primeira>"], ["<seguinte>"]) and cp["ctx"] == [], "sem_pedido remove o texto")
        checar(cc["ctx"] == [] and cc["foco"] == cf["foco"], "sem_composicao remove conector e cláusula anterior")
        checar(ce["vis"] == [] and ce["tent"] == [] and all(f[2] == "<pad>" for f in ce["sts"]), "sem_estado remove sítios, visíveis e tentativas")
        checar(ch["tent"] == [] and all(f[-1] == "h:0" for f in ch["sts"]) and cf["tent"], "sem_historico remove as tentativas")
        mod = {"K": MO.treinar_palavras(TR, 1), "T": MO.treinar_templates(TR)}
        kk = MO.Palavras(mod["K"]); tt = MO.Templates(mod["T"], kk)
        for nome, s in (("K", kk), ("T", tt)):
            ps = s.propor(vis)
            checar(ps and all(len(x["interpretacao"]["clausulas"]) == t["estrutura"] for x in ps), "linha de base %s propõe interpretações" % nome)
        acertos = sum(MO._normal(tt.propor(MO.visao_de_tarefa(x, T9.sitios(x["fonte"])))[0]["interpretacao"]) == x["interp_ouro"] for x in TR)
        checar(acertos >= 0.8 * len(TR), "templates reproduzem o próprio treino", (acertos, len(TR)))
    finally:
        shutil.rmtree(d)


def teste_protocolo():
    d = tempfile.mkdtemp()
    try:
        for f in ("dados/teste.jsonl", "dados/manifesto.json", "dev/dev.json", "p/interp.pt", "p/treino.json", "s.json"):
            os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
            open(os.path.join(d, f), "w").write(f)
        g = {"p": os.path.join(d, "p"), "ablacoes": [os.path.join(d, "p")] * 4, "simples": os.path.join(d, "s.json")}
        prot = {"dados": {"dir": os.path.join(d, "dados")}, "dev_dir": os.path.join(d, "dev"), "codigo": CLI._hashes_codigo(), "grupos": {"comum": {}, "1": g}}
        prot["artefatos"] = {rot: CLI._sha(c) for rot, c in CLI._arquivos(prot)}
        ok0 = CLI.conferir_protocolo(prot) == []
        os.remove(os.path.join(d, "dados", "teste.jsonl"))
        prot["codigo"]["e10_cli.py"] = "0"
        e = CLI.conferir_protocolo(prot)
        checar(ok0 and "artefato: dados/teste.jsonl" in e and "código: e10_cli.py" in e, "protocolo detecta partição ausente e código alterado", e)
        try:
            CLI.main(["dev", "--dados", d, "--grupo", "comum", "--cache", d, "--estado", d, "--saida", os.path.join(d, "x.json"), "--particoes", "teste"])
            recusou = False
        except SystemExit:
            recusou = True
        checar(recusou, "o comando dev recusa a partição de teste")
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    P.particao("x")
    for f in (teste_particoes_e_gramatica, teste_contrato_e_composicao, teste_auditor, teste_runtime, teste_metricas, teste_treino_ablacoes_e_simples,
              teste_protocolo):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

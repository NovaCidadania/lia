#!/usr/bin/env python3
"""Testes do E9 (partições, sítios tipados, plano e pré/pós-condições, gerador, runtime que só decide com evidência, estado com hash,
métricas contrafactuais, treino curto, regras, protocolo congelado).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e9.py"""
import json, os, random, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e5_programas as P, e9_avaliacao as A9, e9_cli as CLI, e9_modelo as MO, e9_runtime as RT, e9_tarefas as T  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


MIX = {"pares": 2, "uma": 2, "duas": 2, "distrator": 1, "contraditorio": 1, "insuficiente": 1, "fora_escopo": 1}
TR = T.gerar_bloco("treino", 5, 0, MIX, T.PARES_COMUNS)
DV = T.gerar_bloco("dev", 5, 0, MIX, T.PARES_COMUNS)
SRC = "def f(a, b):\n    s = 0\n    if a < b:\n        s += a * 2\n    return min(s, 3)\n"


def teste_particoes():
    checar(not T.nome_ok("deve", "treino") and not T.nome_ok("use", "dev"), "nomes nunca coincidem com palavras da gramática")
    fam = {k: {t["familia"] for t in v} for k, v in (("treino", TR), ("dev", DV))}
    checar(all(P.particao("familia|" + f) == "treino" for f in fam["treino"] | fam["dev"]), "famílias só da região 'treino' do E5")
    checar(all(T.parte9("familia|" + t["familia"]) == t["particao"] for t in TR + DV), "famílias redivididas com o sal do E9")
    checar(not (fam["treino"] & fam["dev"]) and T.sem_vazamento({"treino": TR, "dev": DV}) == []
           or all(e.startswith("vocabulário") for e in T.sem_vazamento({"treino": TR, "dev": DV})), "sem vazamento de famílias, nomes, esqueletos, referências")
    checar(not (T.PARES_RESERVADOS["dev_ood"] & T.PARES_RESERVADOS["teste_ood"]) and all(
        any(c in p.split("+") for p in T.PARES_COMUNS) for c in T.CLASSES), "composições reservadas disjuntas; toda classe tem par no treino")


def teste_sitios_e_plano():
    sts = T.sitios(SRC)
    cl = [(s["classe"], s["atual"]) for s in sts]
    checar(("cmp", "menor") in cl and ("arit", "somar") in cl and ("arit", "multiplicar") in cl and ("minmax", "minimo") in cl and ("const", "k3") in cl,
           "sítios tipados: comparação, aritmética (aumentada e binária), min/max e constante", cl)
    i_cmp = next(s["i"] for s in sts if s["classe"] == "cmp")
    i_k3 = next(s["i"] for s in sts if s["atual"] == "k3")
    ruins = [{"decisao": "editar", "edicoes": [{"sitio": i_cmp, "valor": "somar"}]}, {"decisao": "editar", "edicoes": [{"sitio": i_cmp, "valor": "menor"}]},
             {"decisao": "editar", "edicoes": [{"sitio": 99, "valor": "maior"}]}, {"decisao": "editar", "edicoes": []},
             {"decisao": "editar", "edicoes": [{"sitio": i_cmp, "valor": "maior"}, {"sitio": i_cmp, "valor": "igual"}]},
             {"decisao": "concluido", "edicoes": []}, {"decisao": "abster", "edicoes": [{"sitio": 0, "valor": "maior"}]}, "texto livre"]
    mot = [T.validar_plano(p, sts)[1] for p in ruins]
    checar(mot == ["classe_incompativel", "nao_muda", "sitio_inexistente", "numero_de_edicoes", "sitio_repetido", "esquema", "edicoes_sem_editar", "esquema"],
           "pré-condições recusam classe errada, no-op, sítio inexistente, aridade, repetição, decisão fora do esquema (não há 'concluído') e texto livre", mot)
    i_mul = next(s["i"] for s in sts if s["atual"] == "multiplicar")
    i_aug = next(s["i"] for s in sts if s["atual"] == "somar")
    p2 = {"decisao": "editar", "edicoes": [{"sitio": i_aug, "valor": "subtrair"}, {"sitio": i_mul, "valor": "somar"}]}
    checar(T.validar_plano(p2, sts)[0] and "s -= a + 2" in T.aplicar_plano(SRC, sts, p2), "duas edições na MESMA linha aplicadas da direita para a esquerda")
    checar("min(s, 7)" in T.aplicar_plano(SRC, sts, {"decisao": "editar", "edicoes": [{"sitio": i_k3, "valor": "k7"}]}), "troca de constante")


def teste_gerador():
    checar(TR == T.gerar_bloco("treino", 5, 0, MIX, T.PARES_COMUNS), "gerador determinístico")
    checar(all(not CLI.conferir_tarefa(t) for t in TR + DV), "referência passa; defeito falha nos visíveis; plano-ouro válido reproduz a referência; "
           "em `duas` cada conserto sozinho falha")
    duas = [t for t in TR + DV if t["tipo"] == "duas"]
    checar(duas and all(len(t["plano_ouro"]["edicoes"]) == 2 and t["classes"] in T.PARES_COMUNS for t in duas), "duas edições com par de classes do treino")
    pares = {}
    for t in TR:
        if t["contrafactual"] == "mesmo_codigo":
            pares.setdefault(t["par"], []).append(t)
    checar(pares and all(a["fonte"] == b["fonte"] and a["plano_ouro"] != b["plano_ouro"] and a["instrucao"] != b["instrucao"] for a, b in pares.values()),
           "pares mesmo_codigo: mesmo código, pedidos e planos diferentes")
    ab = {t["tipo"]: t["plano_ouro"]["decisao"] for t in TR if t["tipo"] in ("contraditorio", "insuficiente", "fora_escopo")}
    checar(ab == {"contraditorio": "abster", "insuficiente": "pedir_contexto", "fora_escopo": "abster"}, "decisões de abstenção por tipo", ab)
    checar(all("hoje dá" not in t["pedido"] and t["historico_treino"] for t in TR), "pedido sem a saída atual; estado de treino com tentativa real")


def teste_runtime():
    d = tempfile.mkdtemp()
    try:
        t = next(x for x in TR if x["tipo"] == "uma")
        st = T.sitios(t["fonte"])
        ruim = {"decisao": "editar", "edicoes": [{"sitio": 0, "valor": "k5" if st[0]["classe"] != "const" else "somar"}]}
        r = RT.resolver(t, "x", lambda v: [ruim, t["plano_ouro"]], os.path.join(d, "e"), os.path.join(d, "c"))
        est = json.load(open(os.path.join(d, "e", "x__%s.json" % t["id"])))
        checar(est["tentativas"][0]["valido"] is False and est["tentativas"][0]["motivo"] == "classe_incompativel" and r["invalidos"] == 1
               and r["tentativas"] == 2, "plano inválido é rejeitado sem efeito e consome uma tentativa", est["tentativas"][:1])
        checar(r["decisao"] in ("verificada", "so_visiveis") and r["plano"] == t["plano_ouro"] and RT.validar_estado(est), "estado JSON validado e com hash")
        est["tentativas"] = []
        checar(not RT.validar_estado(est), "estado adulterado é detectado pelo hash")
        r = RT.resolver(t, "y", lambda v: [{"decisao": "abster", "edicoes": []}], None, os.path.join(d, "c"))
        checar(r["decisao"] == "abster" and r["fonte"] is None, "ABSTER encerra sem patch")
        r = RT.resolver(t, "z", lambda v: [], None, os.path.join(d, "c"))
        checar(r["decisao"] == "abstem" and r["motivo"] == "sem_proposta", "sem proposta: o runtime se abstém")
        vis = []
        RT.resolver(t, "w", lambda v: (vis.append(v), [])[1], None, os.path.join(d, "c"))
        checar(vis and set(vis[0]) == {"instrucao", "nome", "params", "fonte", "sitios", "rel_original", "tentativas"} and "oculto" not in json.dumps(vis[0]),
               "a visão do modelo não contém os testes ocultos")
        rs = RT.avaliar([t], "ouro", lambda v: [t["plano_ouro"]], None, os.path.join(d, "c"))
        checar(rs[0]["sucesso"] == (rs[0]["decisao"] == "verificada") and not rs[0]["falso_oraculo"], "oráculo só depois da decisão; plano-ouro sem falso concluído")
        ab = next(x for x in TR if x["tipo"] == "fora_escopo")
        rs = RT.avaliar([ab], "cego", lambda v: RT.pool({"instrucao": v["instrucao"]}, v["sitios"]), None, os.path.join(d, "c"))
        checar(rs[0]["sucesso"] is False and rs[0]["indevido"] == (rs[0]["decisao"] == "verificada"), "conserto num pedido fora do escopo conta como concluído indevido")
    finally:
        shutil.rmtree(d)


def teste_metricas():
    pares = [t for t in TR if t["contrafactual"] == "mesmo_codigo"]
    vazio = {t["id"]: [] for t in pares}
    perfeito = {t["id"]: [T.chave_plano(t["plano_ouro"]), T.chave_plano(t["par_ouro"])] for t in pares}
    checar(A9.usa_pedido(vazio, pares)["usa_pedido"] == 0.5 and A9.usa_pedido(perfeito, pares)["usa_pedido"] == 1.0, "usa_pedido: 0,5 sem ranking, 1 perfeito")
    rs = [{"id": str(i), "familia": "f%d" % (i % 3), "sucesso": i % 2 == 0} for i in range(12)]
    checar(A9.dif_familias(rs, rs)["diferenca_pp"] == 0.0, "diferença pareada por família")


def teste_treino_e_regras():
    d = tempfile.mkdtemp()
    try:
        res = MO.treinar(TR, DV, os.path.join(d, "p"), variante="completo", semente=1, passos=6, avaliar_cada=3, log=lambda *_: None)
        pl, meta = MO.carregar(os.path.join(d, "p", "planos.pt"))
        vis = RT.visao_inicial(DV[0], os.path.join(d, "c"))
        ps = pl.propor(vis)
        checar(len(res["historico"]) == 2 and ps and all(isinstance(p, dict) and p["decisao"] in T.DECISOES for p in ps), "rede treina, seleciona no dev e propõe planos")
        try:
            MO.treinar(TR, DV, os.path.join(d, "p"), variante="completo", semente=1, passos=1, log=lambda *_: None); ok = False
        except SystemExit:
            ok = True
        checar(ok, "não sobrescreve um diretório de rodada")
        for var in ("sem_texto", "sem_estado"):
            c = MO.codificar(vis, set(), var)
            checar((c["txt"] == []) if var == "sem_texto" else (c["vis"] == [] and c["tent"] == [] and all(f[1].startswith("t:") for f in c["sts"])),
                   "ablação %s remove o que diz" % var)
        k = MO.Regras(MO.treinar_regras(TR, 1))
        checar(k.propor(vis) and isinstance(k.ranking(vis), list), "regras/palavras-chave propõem planos e ranking")
    finally:
        shutil.rmtree(d)


def teste_protocolo():
    d = tempfile.mkdtemp()
    try:
        for f in ("dados/teste.jsonl", "dados/manifesto.json", "dev/dev.json", "p/planos.pt", "p/treino.json", "k.json"):
            os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
            open(os.path.join(d, f), "w").write(f)
        g = {"p": os.path.join(d, "p"), "pt": os.path.join(d, "p"), "pe": os.path.join(d, "p"), "k": os.path.join(d, "k.json")}
        prot = {"dados": {"dir": os.path.join(d, "dados")}, "dev_dir": os.path.join(d, "dev"), "codigo": CLI._hashes_codigo(), "grupos": {"comum": {}, "1": g}}
        prot["artefatos"] = {rot: CLI._sha(c) for rot, c in CLI._arquivos(prot)}
        ok0 = CLI.conferir_protocolo(prot) == []
        os.remove(os.path.join(d, "dados", "teste.jsonl"))
        prot["codigo"]["e9_cli.py"] = "0"
        e = CLI.conferir_protocolo(prot)
        checar(ok0 and "artefato: dados/teste.jsonl" in e and "código: e9_cli.py" in e, "protocolo detecta partição ausente e código alterado", e)
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    for f in (teste_particoes, teste_sitios_e_plano, teste_gerador, teste_runtime, teste_metricas, teste_treino_e_regras, teste_protocolo):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

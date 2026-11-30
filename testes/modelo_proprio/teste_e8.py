#!/usr/bin/env python3
"""Testes do E8 (esquema estrito, analisador de candidatos, gramática dos pedidos e divisão de combinações, gerador, compatibilidade,
priorizador que nunca transforma intenção inválida em patch, métricas contrafactuais, treino curto).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e8.py"""
import json, os, random, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import agente_runtime as R, e8_avaliacao as A8, e8_cli as CLI, e8_intencao as I, e8_modelo as MO  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


TR = I.gerar_bloco("treino", 7, 0, 6, 8, 2)
DV = I.gerar_bloco("dev", 7, 0, 3, 4, 1)
SRC = "def f(a, b):\n    s = 0\n    if a < b:\n        s += a\n    s = s * 2\n    return min(s, b)\n"


def teste_esquema():
    ctx = {"fonte": SRC, "nome": "f"}
    bom = {"alvo": "f", "operacao": "menor", "operandos": ["a", "b"], "limite": None, "exemplos": [[[1, 2], "0"]]}
    checar(I.validar(bom, ctx) == (True, None), "intenção bem formada é aceita")
    ruins = [dict(bom, alvo="g"), dict(bom, operacao="dividir"), dict(bom, operandos=["a", "zz"]), dict(bom, operandos=["a"]), dict(bom, limite=3),
             dict(bom, operacao="usar_constante", operandos=["a"], limite=None), dict(bom, operacao="usar_constante", operandos=["a"], limite=11),
             dict(bom, exemplos=[]), {k: v for k, v in bom.items() if k != "exemplos"}, dict(bom, extra=1), "texto"]
    checar(all(not I.validar(x, ctx)[0] for x in ruins), "esquema estrito recusa alvo errado, operação fora do enum, nome inexistente, aridade, limite e campos")
    inv = dict(bom, operacao="maior", operandos=["b", "a"])
    checar(I.canonica(inv) == I.canonica(bom) and I.canonica(dict(bom, operacao="somar", operandos=["b", "a"])) == I.canonica(dict(bom, operacao="somar")),
           "forma canônica: relação invertida e operação comutativa são equivalentes")
    checar(I.canonica(dict(bom, operacao="subtrair", operandos=["b", "a"])) != I.canonica(dict(bom, operacao="subtrair")), "subtração não é comutativa")


def teste_analisar():
    a = I.analisar(SRC, "m3_9_10_<=")
    checar(a["classe"] == "cmp" and a["op"] == "menor_igual" and (a["esq"], a["dir"]) == ("a", "b"), "analisador: comparação", a)
    a = I.analisar(SRC, "m4_10_12_-=")
    checar(a["classe"] == "arit" and a["op"] == "subtrair" and (a["esq"], a["dir"]) == ("s", "a"), "analisador: atribuição aumentada", a)
    a = I.analisar(SRC, "m5_10_11_+")
    checar(a["classe"] == "arit" and a["op"] == "somar" and (a["esq"], a["dir"]) == ("s", "2"), "analisador: operação binária", a)
    a = I.analisar(SRC, "m6_11_14_max")
    checar(a["classe"] == "minmax" and a["op"] == "maximo", "analisador: min/max", a)
    a = I.analisar(SRC, "m5_12_13_3")
    checar(a["classe"] == "const" and a["esq"] == "s" and a["novo"] == "3", "analisador: constante ao lado de um nome", a)
    neg = "def f(a, b):\n    s = 0\n    if not (a < b):\n        s += 1\n    return s\n"
    checar(I.intencao_do_conserto(I.analisar(neg, "m3_14_15_>")) is None, "comparação sob `not` fica fora do esquema")


def teste_gramatica():
    checar(I.cobertura() == [] and not (I.COMBOS_DEV & I.COMBOS_TESTE), "toda operação/moldura tem combinação no treino; dev e teste disjuntos")
    checar(all(m != "imp" for _, m in I.COMBOS_DEV | I.COMBOS_TESTE), "moldura imp (verbos exclusivos) nunca é reservada")
    r = random.Random(0); ok = True
    for op in I.OPS:
        for m in I.MOLDURAS[I.CLASSE[op]]:
            it = {"operacao": op, "operandos": ["x"] if op == "usar_constante" else ["x", "y"], "limite": 4 if op == "usar_constante" else None}
            _, (o, ops) = I.frase(r, it, m, "7")
            dita = {"operacao": o, "operandos": ops, "limite": it["limite"]}
            ok = ok and I.canonica(dita) == I.canonica(it)
    checar(ok, "em toda moldura a intenção dita equivale à do conserto")
    _, (o, _o) = I.frase(r, {"operacao": "menor", "operandos": ["x", "y"], "limite": None}, "neg")
    checar(o == "menor", "'x não deve ser REL¬ y' tem a operação do conserto")


def teste_gerador():
    checar(TR == I.gerar_bloco("treino", 7, 0, 6, 8, 2), "gerador do E8 determinístico")
    checar(all(not CLI.conferir_tarefa(t) for t in TR + DV), "referência passa, defeito falha nos visíveis, `correto` reproduz a referência, alvo resolve")
    checar(all(t["combo_novo"] and tuple(t["combo"].split("|")) in I.COMBOS_DEV for t in DV), "dev só tem combinações reservadas ao dev")
    checar(all(I.grupo_combo(*t["combo"].split("|")) == "treino" for t in TR), "treino só tem combinações do treino")
    mc = A8._pares(TR)
    checar(mc and all(a["fonte"] == b["fonte"] and a["correto"] != b["correto"] and a["pedido"] != b["pedido"] for a, b in mc),
           "mesmo_codigo: mesmo código, pedidos e consertos diferentes")
    mp = {}
    for t in TR:
        if t["contrafactual"] == "mesmo_pedido":
            mp.setdefault(t["par"], []).append(t)
    checar(mp and all(a["pedido"] == b["pedido"] and a["fonte"] != b["fonte"] for a, b in mp.values()), "mesmo_pedido: texto idêntico, códigos diferentes")
    checar(all("hoje dá" not in t["pedido"] for t in TR), "o pedido não traz a saída atual do código")
    checar(I.sem_vazamento({"treino": TR, "dev": DV}) == [] or all(e.startswith("vocabulário") for e in I.sem_vazamento({"treino": TR, "dev": DV})),
           "sem vazamento de famílias, nomes, esqueletos, referências e combinações")


def teste_compat_e_priorizador():
    pesos = MO.treinar_compat(TR, semente=0, passos=150)["pesos"]
    t = TR[0]
    ouro = lambda ctx: t["intencao"]  # noqa: E731
    pr = MO.ordem_intencao(ouro, pesos, R.ordem_fonte)
    ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
    o, ev = pr(ctx, cands)
    sc = {c["id"]: MO.escore_compat(pesos, t["intencao"], I.analisar(t["fonte"], c["id"])) for c in cands}
    checar(sc[t["correto"]] == max(sc.values()) and ev["intencao"] == t["intencao"] and sc[o[0]["id"]] == max(sc.values()),
           "com a intenção-ouro o conserto certo fica no grupo de escore máximo (pode haver outra linha que a intenção também descreve)")
    ruim = MO.ordem_intencao(lambda ctx: dict(t["intencao"], alvo="outra"), pesos, R.ordem_fonte)
    o, ev = ruim(ctx, cands)
    d = R.resolver(t, "t", ruim, None)
    checar(o == [] and ev["invalida"] == "alvo" and d["decisao"] == "abstem" and d["tentativas"] == 0,
           "intenção inválida → ordem vazia → runtime se abstém sem tentar patch")
    kw = MO.treinar_palavras(TR, semente=0, epocas=1)
    it = MO.intencao_palavras(kw, t["instrucao"], t["fonte"], t["nome"], t["pedido"])
    checar(set(it) == set(I.CAMPOS), "linha de base de palavras-chave produz intenção no esquema")


def teste_metricas():
    mc = [t for t in TR if t["contrafactual"] == "mesmo_codigo"]
    cego, perfeito = {}, {}
    for t in mc:
        ctx, _ = R.w_contexto(t); ids = [c["id"] for c in R.w_enumerar(ctx)[0]]
        cego[t["id"]] = A8.postos_da_ordem(ids, ids)
        perfeito[t["id"]] = A8.postos_da_ordem([t["correto"]] + [i for i in ids if i != t["correto"]], ids)
    checar(A8.usa_pedido(cego, mc)["usa_pedido"] == 0.5 and A8.usa_pedido(perfeito, mc)["usa_pedido"] == 1.0, "usa_pedido: 0,5 cego, 1 perfeito")
    checar(A8.acerto_pareado(perfeito, mc) == 1.0 and A8.diferenca_usa_pedido(perfeito, cego, mc)["diferenca"] == 0.5, "acerto pareado e diferença pareada")
    checar(A8.postos_da_ordem([], ["a", "b"]) == {"a": 3, "b": 3}, "ordem vazia (intenção inválida) não dá crédito a nenhum candidato")


def teste_treino_curto():
    d = tempfile.mkdtemp()
    try:
        res = MO.treinar_codificador(TR, DV, os.path.join(d, "c"), semente=1, passos=20, avaliar_cada=10, log=lambda *_: None)
        m, vocab, meta = MO.carregar_codificador(os.path.join(d, "c", "codificador.pt"))
        t = DV[0]
        it = MO.decodificar(m, vocab, t["instrucao"], t["fonte"], t["nome"], t["pedido"])
        checar(len(res["historico"]) == 3 and set(it) == set(I.CAMPOS) and it["exemplos"] == t["intencao"]["exemplos"],
               "codificador treina, seleciona no dev e decodifica no esquema (exemplos extraídos do texto)")
        try:
            MO.treinar_codificador(TR, DV, os.path.join(d, "c"), semente=1, passos=1, log=lambda *_: None); ok = False
        except SystemExit:
            ok = True
        checar(ok, "não sobrescreve um diretório de rodada")
    finally:
        shutil.rmtree(d)


def teste_protocolo():
    d = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(d, "dados")); os.makedirs(os.path.join(d, "dev")); os.makedirs(os.path.join(d, "c"))
        for f in ("dados/teste_s1.jsonl", "dados/manifesto.json", "dev/dev.json", "c/codificador.pt", "c/compat.json", "c/palavras.json",
                  "c/treino.json", "r.pt", "f.json"):
            open(os.path.join(d, f), "w").write(f)
        prot = {"dados": {"dir": os.path.join(d, "dados")}, "dev_dir": os.path.join(d, "dev"), "codigo": CLI._hashes_codigo(),
                "grupos": {"comum": {}, "1": {"c": os.path.join(d, "c"), "r": os.path.join(d, "r.pt"), "freq": os.path.join(d, "f.json")}}}
        prot["artefatos"] = {rot: CLI._sha(c) for rot, c in CLI._arquivos(prot)}
        ok0 = CLI.conferir_protocolo(prot) == []
        open(os.path.join(d, "c", "compat.json"), "a").write("x")
        os.remove(os.path.join(d, "dados", "teste_s1.jsonl"))
        erros = CLI.conferir_protocolo(prot)
        prot["codigo"]["e8_cli.py"] = "0" * 64
        checar(ok0 and set(erros) == {"artefato: C1/compat.json", "artefato: dados/teste_s1.jsonl"} and "código: e8_cli.py" in CLI.conferir_protocolo(prot),
               "protocolo congelado detecta artefato alterado, partição ausente e código alterado", erros)
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    for f in (teste_esquema, teste_analisar, teste_gramatica, teste_gerador, teste_compat_e_priorizador, teste_metricas, teste_treino_curto,
              teste_protocolo):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

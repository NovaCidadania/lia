#!/usr/bin/env python3
"""Testes do E7 (dados contrafactuais balanceados, negativos difíceis, escore igual ao do runtime, métricas contrafactuais, treino curto).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e7.py"""
import collections, json, os, random, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
import torch  # noqa: E402
from lia_neural import agente_runtime as R, bpe as B, e5_avaliacao as E, e5_programas as P, e7_avaliacao as X7, e7_contrastivo as Z, e7_treino as T  # noqa: E402
from lia_neural import gerador_modelo as G, gerador_treino as GT  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


TAB = R.tabela_frequencia([P.para_conteudo(t) for t in P.gerar_particao("treino", 40, 3)])
TR = Z.gerar_bloco("treino", 5, 0, 4, 5, 2, TAB)
DV = Z.gerar_bloco("dev", 5, 0, 2, 3, 1, TAB)


def teste_dados():
    checar(TR == Z.gerar_bloco("treino", 5, 0, 4, 5, 2, TAB), "gerador E7 determinístico")
    checar(all(P.particao("familia|" + t["familia"]) == "treino" for t in TR) and all(P.particao("familia|" + t["familia"]) == "dev_novo" for t in DV),
           "treino usa famílias do treino do E5; dev, as do dev_novo")
    checar(all(E.verificar(t, t["alvo"], {})["resolvido"] for t in TR + DV if not t["alvo_ambiguo"]), "o alvo de toda tarefa resolve (runtime + oráculo)")
    ok = True
    for t in TR + DV:
        cand = dict((c[0], c[1]) for c in t["cand"])
        src, _ = P.aplicar_patch_conteudo(t["fonte"], cand[t["correto"]]) if not t["alvo_ambiguo"] else (None, None)
        if src is not None and src.rstrip("\n") != t["ref"].rstrip("\n"):
            ok = False
    checar(ok, "o candidato marcado como correto reproduz a referência")
    prs = T.pares([t for t in TR if t["contrafactual"] == "mesmo_codigo"])
    checar(prs and all(a["fonte"] == b["fonte"] and a["correto"] == b["par_correto"] and b["correto"] == a["par_correto"] and a["correto"] != b["correto"]
                       for a, b in prs), "pares mesmo_codigo: mesmo código, consertos trocados entre si")
    ok = True
    for t in TR:
        cand = dict((c[0], c[1]) for c in t["cand"])
        for cid in t["dificeis"]:
            src, _ = P.aplicar_patch_conteudo(t["fonte"], cand[cid])
            if src is None:
                continue
            vis = all(P.executar(src, t["nome"], a) == e for a, e in t["visivel"])
            oc = all(P.executar(src, t["nome"], a) == e for a, e in t["oculto"])
            ok = ok and vis and not oc
    checar(ok, "negativos difíceis passam nos visíveis e falham nos ocultos")


def teste_balanco():
    b = Z.Balanco(); r = random.Random(0)
    esc = [b.escolher(r, [("x", 1), ("y", 2), ("z", 3)]) for _ in range(9)]
    checar(sorted(collections.Counter(esc).values()) == [3, 3, 3], "o balanço escolhe sempre a chave menos usada")


def _modelo():
    b = B.BPE.treinar_rapido([t["pedido"] + t["fonte"] for t in TR], 120)
    m = G.Gerador(dict(d=16, camadas=1, cabecas=2, ff=4, dropout=0.0, copia=True, contexto=1024, vocab=b.n_vocab + len(G.ESPECIAIS), nome="t"))
    m.bpe = b
    return m


def teste_escore_igual_ao_runtime():
    torch.manual_seed(0); m = _modelo(); t = TR[0]
    cids = [c[0] for c in t["cand"]]
    e = T.escores(m, t, cids)
    ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
    ordem, _ = R.ordem_modelo(m, gerar=False, ordenar=True)(ctx, cands)
    minha = [cids[i] for i in sorted(range(len(cids)), key=lambda i: -float(e[i]))]
    checar(minha == [c["id"] for c in ordem], "o escore do treino ordena os candidatos exatamente como o runtime")


def teste_metricas():
    mc = [t for t in DV if t["contrafactual"] == "mesmo_codigo"]
    cego = {t["id"]: {c[0]: i + 1 for i, c in enumerate(t["cand"])} for t in mc}
    checar(T.usa_pedido_completo(cego, mc)["usa_pedido"] == 0.5, "quem ignora o pedido tem usa_pedido = 0,5")
    perfeito = {}
    for t in mc:
        ids = [t["correto"]] + [c[0] for c in t["cand"] if c[0] != t["correto"]]
        perfeito[t["id"]] = {c: i + 1 for i, c in enumerate(ids)}
    checar(T.usa_pedido_completo(perfeito, mc)["usa_pedido"] == 1.0, "quem põe o conserto do próprio pedido em 1º tem usa_pedido = 1")
    r = random.Random(1); ids = T.conjunto(TR[0], 6, r)
    checar(ids[0] == TR[0]["correto"] and len(set(ids)) == len(ids) and (not TR[0].get("par_correto") or TR[0]["par_correto"] in ids),
           "conjunto contrastivo: certo em 1º, conserto do par incluído, sem repetição")
    d = tempfile.mkdtemp()
    try:
        f = os.path.join(d, "dev.json")
        json.dump({"sistemas": {"R1": {"usa_pedido_completo": {"usa_pedido": 0.7, "ic95": [0.6, 0.8]}},
                                "R2": {"usa_pedido_completo": {"usa_pedido": 0.62, "ic95": [0.49, 0.75]}}}}, open(f, "w"))
        det, passa = X7.portao_dev(f)
        checar(det["R1"]["passa"] and not det["R2"]["passa"] and not passa, "portão do dev exige ≥ 0,60 e IC acima de 0,5 nas duas sementes")
    finally:
        shutil.rmtree(d)


def teste_treino_curto():
    d = tempfile.mkdtemp()
    try:
        torch.manual_seed(0); m = _modelo()
        ck = os.path.join(d, "init.pt")
        GT.salvar(ck, m, m.bpe, semente=0, hash_corpus="t", passo=0, historico=[])
        r = T.treinar(TR, DV, ck, os.path.join(d, "o"), semente=1, passos=4, avaliar_cada=2, log=lambda *_: None)
        meta = json.load(open(os.path.join(d, "o", "melhor.pt.json")))
        checar(len(r["historico"]) == 3 and meta["extras"]["particao_selecao"].startswith("dev") and os.path.exists(os.path.join(d, "o", "ultimo.pt")),
               "treino contrastivo roda, avalia no dev contrafactual e guarda melhor/último")
        try:
            T.treinar(TR, DV, ck, os.path.join(d, "o"), semente=1, passos=1, log=lambda *_: None); ok = False
        except SystemExit:
            ok = True
        checar(ok, "não sobrescreve um diretório de rodada")
    finally:
        shutil.rmtree(d)


if __name__ == "__main__":
    for f in (teste_dados, teste_balanco, teste_escore_igual_ao_runtime, teste_metricas, teste_treino_curto):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

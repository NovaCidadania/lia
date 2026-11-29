#!/usr/bin/env python3
"""Testes do E5 (programas por gramática, partição por família, nomes disjuntos, edição de uma linha, regra do runtime, baselines, treino curto).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e5.py"""
import hashlib, json, os, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
import torch  # noqa: E402,F401
from lia_neural import e4_treino as E4T, e5_avaliacao as E, e5_programas as P, gerador_modelo as G  # noqa: E402
from lia_neural.bpe import BPE  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


DS = {k: P.gerar_particao(k, 40, 5) for k in ("treino", "dev_novo", "cal", "teste")}


def teste_gerador():
    checar(DS["dev_novo"] == P.gerar_particao("dev_novo", 40, 5), "gerador determinístico")
    checar(P.sem_vazamento(DS) == [], "famílias, nomes, esqueletos e referências disjuntos entre partições", P.sem_vazamento(DS))
    checar(all(P.particao("familia|" + t["familia"]) == k for k, v in DS.items() for t in v), "cada família cai inteira na sua partição")
    checar(all(P.particao("nome|" + n) == k for k, v in DS.items() for t in v for n in t["params"]), "parâmetros vêm do conjunto de nomes da partição")
    ok = True
    for v in DS.values():
        for t in v:
            if not all(P.executar(t["ref"], t["nome"], c[0]) == c[1] for c in t["visivel"] + t["oculto"]):
                ok = False
            if all(P.executar(t["fonte"], t["nome"], c[0]) == c[1] for c in t["visivel"]):
                ok = False
    checar(ok, "a referência passa em tudo; o código com defeito falha em algum visível")
    rep = [t for v in DS.values() for t in v if t["tipo"] == "reparar"]
    checar(all(E.verificar(t, t["alvo"], {})["resolvido"] for t in rep), "a edição-alvo de toda tarefa é resolvida pela regra do runtime + oráculo")
    ns = [t for v in DS.values() for t in v if t["tipo"] == "nao_sei"]
    checar(ns and all(sum(a != b for a, b in zip(t["fonte"].split("\n"), t["ref"].split("\n"))) == 2 for t in ns), "fora do escopo: duas linhas mudadas")


def teste_edicao():
    src = "def f(a):\n    x = a\n    if x > 2:\n        return 1\n    return 0\n"
    checar(P.aplicar_edicao(src, "1|def f(b):")[1] == "interface", "edição na linha 1 (interface) é recusada")
    novo, _ = P.aplicar_edicao(src, "3|if x >= 2:")
    checar(novo == src.replace("x > 2", "x >= 2"), "a indentação vem da linha original")
    checar(P.aplicar_edicao(src, "9|x = 1")[1] == "linha_inexistente" and P.aplicar_edicao(src, "lixo")[1] == "formato", "linha inexistente e formato inválido recusados")
    checar(P.aplicar_edicao(src, "3|if x > 2:")[1] == "nao_mudou", "edição que não muda nada é recusada")
    t = [t for t in DS["dev_novo"] if t["tipo"] == "reparar"][0]
    n = int(t["alvo"].split("|")[0])
    errada = "%d|%s" % (n, "pass")
    v = E.verificar(t, errada, {})
    checar(not v["resolvido"], "edição errada não é resolvida")
    d = E._fora_do_escopo(t, E.decidir(t, [{"texto": "<nao_sei>", "lp_medio": 0.0}]))
    checar(d["decisao"] == "abstem" and not d["falso_concluido"], "<nao_sei> é abstenção")


def teste_baselines():
    rs = E.avaliar(DS["dev_novo"][:15], "exaustiva", log=lambda *_: None)
    r = E.resumo(rs)
    checar(r["n"] == 15 and r["resolvidas"] + r["falsos_concluido"] <= r["concluidas"] + 15, "busca exaustiva roda e resume")
    rs = E.avaliar(DS["dev_novo"][:5], "copia", log=lambda *_: None)
    checar(all(x["decisao"] == "abstem" for x in rs), "cópia da entrada nunca conclui (código com defeito falha nos visíveis)")


def teste_treino_curto():
    tmp = tempfile.mkdtemp()
    try:
        ds = {"treino": DS["treino"], "dev_novo": DS["dev_novo"][:6]}
        man = {"hash_conjunto": "t", "particoes": {k: {"hash": hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()} for k, v in ds.items()}}
        d = os.path.join(tmp, "d"); os.makedirs(d)
        for k, v in ds.items():
            open(os.path.join(d, k + ".jsonl"), "w").write("".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in v))
        json.dump(man, open(os.path.join(d, "manifesto.json"), "w"))
        c = os.path.join(tmp, "c"); os.makedirs(c)
        b = BPE.treinar_rapido([t["pedido"] + t["codigo"] for t in ds["treino"]], 100)
        torch.save(torch.zeros(10, dtype=torch.int16), os.path.join(c, "treino.pt")); torch.save(torch.zeros(10, dtype=torch.int16), os.path.join(c, "val.pt"))
        json.dump({"merges": [list(m) for m in b.merges]}, open(os.path.join(c, "bpe.json"), "w"))
        json.dump({"tokenizador": {"identidade": b.identidade(), "vocab": b.n_vocab + len(G.ESPECIAIS)}, "particoes": {"treino": {"tokens": 10}, "val": {"tokens": 10}},
                   "hash_corpus": "c"}, open(os.path.join(c, "manifesto.json"), "w"))
        G.CONFIGS["t"] = dict(d=16, camadas=1, cabecas=2)
        r = E4T.treinar(d, os.path.join(tmp, "o"), corpus=c, config="t", passos=4, lote_tam=2, avaliar_cada=2, n_dev_gerar=3, log=lambda *_: None,
                        aval=E, part_dev="dev_novo")
        meta = json.load(open(os.path.join(tmp, "o", "melhor.pt.json")))
        checar(r["passo_final"] == 4 and meta["extras"]["particao_selecao"] == "dev_novo", "treino E5 roda e seleciona pelo dev_novo")
    finally:
        G.CONFIGS.pop("t", None); shutil.rmtree(tmp)


if __name__ == "__main__":
    for f in (teste_gerador, teste_edicao, teste_baselines, teste_treino_curto):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

#!/usr/bin/env python3
"""Testes do gerador E4 (tokenizador incremental, decodificação, máscara de prefixo, cópia, cache de K/V, checkpoint, pré-treino curto,
corpus da stdlib sem os repositórios do usuário). Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_gerador.py"""
import json, math, os, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
import torch  # noqa: E402
from lia_neural import gerador_modelo as G, gerador_treino as GT, corpus_stdlib as CS  # noqa: E402
from lia_neural.bpe import BPE  # noqa: E402
from lia_neural.checkpoint import CheckpointInvalido  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


def teste_bpe():
    tx = ["def f(x):\n    return x + 1\n", "class A:\n    def g(self, y):\n        return [y * 2 for _ in range(3)]\n", "soma os elementos da lista"] * 4
    checar(BPE.treinar(tx, 120).merges == BPE.treinar_rapido(tx, 120).merges, "BPE incremental = BPE de referência (mesmos merges, mesmo desempate)")
    b = BPE.treinar_rapido(tx, 120)
    s = "π = 3  # ação → ok\n\tx_ω += 1\r\n"
    checar(b.decodificar(b.codificar(s)[0]) == s, "codificar/decodificar é ida e volta exata (inclusive Unicode fora de À-ÿ)")


def teste_modelo():
    torch.manual_seed(0)
    for copia in (True, False):
        m = G.Gerador(dict(vocab=300, d=32, camadas=2, cabecas=2, contexto=64, copia=copia, dropout=0.0)); m.eval()
        x = torch.randint(0, 300, (1, 20))
        out = m.gerar(x[0].tolist(), 8)
        seq, ref = x[0].tolist(), []
        for _ in range(8):
            h = m._oculto(torch.tensor([seq]))[0]; u = h[-1]
            p = torch.softmax(u @ m.tok.weight.T, -1)
            if copia:
                a = torch.softmax(m.ck(h) @ m.cq(u) / math.sqrt(32), -1); g = torch.sigmoid(m.cg(u))[0]
                p = g * p + (1 - g) * torch.zeros_like(p).index_add_(0, torch.tensor(seq), a)
            t = int(p.argmax()); ref.append(t); seq.append(t)
        checar(out == ref, "geração com cache de K/V = recomputação completa (cópia=%s)" % copia)
        l, _, nll = m.perda(x[:, :-1], x[:, 1:])
        checar(torch.isfinite(l) and nll.shape == (1, 19), "perda finita e por token (cópia=%s)" % copia)
    mk = G.Gerador.mascara(6, torch.tensor([4]))[0, 0]
    checar(bool(mk[0, 3]) and not bool(mk[0, 4]) and bool(mk[5, 5]) and not bool(mk[4, 5]), "máscara: bidirecional no prefixo, causal depois")


def teste_corpus_e_treino():
    arqs = CS.listar()
    checar(arqs and all(os.path.realpath(a).startswith(os.path.realpath(CS.raiz_stdlib())) for a in arqs), "corpus lê só a stdlib")
    proib = ["/home/zad/le", "/home/zad/mk", "/home/zad/ws", "/home/zad/sf", "/home/zad/sweduc"]
    checar(not any(os.path.realpath(a).startswith(p + "/") for a in arqs for p in proib), "corpus nunca inclui os cinco repositórios do usuário")
    checar(not any("/test/" in a or "/tests/" in a or "site-packages" in a for a in arqs), "corpus exclui testes e site-packages")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "c"); os.makedirs(d)
        b = BPE.treinar_rapido(["def f(x):\n    return x\n"] * 3, 30)
        nv = b.n_vocab + len(G.ESPECIAIS)
        ids = [G.esp(b.n_vocab, "<arquivo>")] + b.codificar("def f(x):\n    return x + 1\n" * 40)[0]
        torch.save(torch.tensor(ids, dtype=torch.int16), os.path.join(d, "treino.pt")); torch.save(torch.tensor(ids[:200], dtype=torch.int16), os.path.join(d, "val.pt"))
        json.dump({"merges": [list(m) for m in b.merges]}, open(os.path.join(d, "bpe.json"), "w"))
        json.dump({"tokenizador": {"identidade": b.identidade(), "vocab": nv}, "particoes": {"treino": {"tokens": len(ids)}, "val": {"tokens": 200}}, "hash_corpus": "x"},
                  open(os.path.join(d, "manifesto.json"), "w"))
        G.CONFIGS["t"] = dict(d=16, camadas=1, cabecas=2)
        r = GT.treinar(d, os.path.join(tmp, "o"), config="t", passos=40, lote=4, contexto=32, lr=3e-3, avaliar_cada=20, log=lambda *_: None)
        h = [json.loads(l) for l in open(os.path.join(tmp, "o", "treino.jsonl"))]
        checar(r["passo_final"] == 40 and h[-1]["perda_val"] < h[0]["perda_val"] + 0.5, "pré-treino curto roda e registra perda de val", h)
        m, dd = GT.carregar(os.path.join(tmp, "o", "ultimo.pt"))
        checar(dd["passo"] == 40 and dd["otimizador"] is not None and m.bpe.identidade() == b.identidade(), "checkpoint: passo, otimizador e tokenizador embutido")
        r2 = GT.treinar(d, os.path.join(tmp, "o"), config="t", passos=50, lote=4, contexto=32, lr=3e-3, avaliar_cada=10, retomar=os.path.join(tmp, "o", "ultimo.pt"), log=lambda *_: None)
        checar(r2["passo_final"] == 50, "retomada continua do passo salvo")
        open(os.path.join(tmp, "o", "melhor.pt"), "ab").write(b"x")
        try:
            GT.carregar(os.path.join(tmp, "o", "melhor.pt")); ok = False
        except CheckpointInvalido:
            ok = True
        checar(ok, "checkpoint adulterado é recusado (sha256)")
    finally:
        G.CONFIGS.pop("t", None); shutil.rmtree(tmp)


if __name__ == "__main__":
    for f in (teste_bpe, teste_modelo, teste_corpus_e_treino):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

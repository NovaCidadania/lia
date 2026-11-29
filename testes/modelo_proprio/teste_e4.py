#!/usr/bin/env python3
"""Testes do E4 (gerador de tarefas, divisão por estrutura, conjunto cego, sandbox, regra do runtime, baselines, treino curto).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e4.py"""
import json, os, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
import torch  # noqa: E402
from lia_neural import e4_calibracao as EC, e4_tarefas as ET, e4_avaliacao as A, e4_sandbox as SB, e4_treino as E4T, gerador_modelo as G  # noqa: E402
from lia_neural.bpe import BPE  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


def teste_tarefas():
    a = ET.gerar_particao("treino", 80, 7, lambda s: ET.particao_de(s) == "treino")
    checar(a == ET.gerar_particao("treino", 80, 7, lambda s: ET.particao_de(s) == "treino"), "gerador determinístico")
    checar(all(ET.particao_de(t["assinatura"]) == "treino" for t in a), "assinaturas do treino são do treino")
    checar(not any(t["molde"] in ET.NOVOS for t in a), "moldes novos fora do treino")
    ok = True
    for t in a:
        if t["tipo"] == "nao_sei":
            continue
        if not all(ET.executar(t["alvo"], t["nome"], c[0]) == c[1] for c in t["visivel"] + t["oculto"]):
            ok = False
        if t["tipo"] in ("reparar", "modificar") and all(ET.executar(t["codigo"], t["nome"], c[0]) == c[1] for c in t["visivel"]):
            ok = False
    checar(ok, "alvo passa em todos os testes; a entrada de reparar/modificar falha em algum visível")
    mods = [t for t in a if t["tipo"] == "modificar"]
    checar(mods and all(any(ET.executar(t["codigo"], t["nome"], c[0]) == c[1] for c in t["visivel"]) for t in mods),
           "modificar: os visíveis incluem regressão (comportamento que a entrada já tinha)")
    ds = {"treino": a, "dev": ET.gerar_particao("dev", 30, 7, lambda s: ET.particao_de(s) == "dev"),
          "teste_novo": ET.gerar_particao("teste_novo", 20, 7, lambda s: True)}
    checar(ET.sem_vazamento(ds) == [] and all(t["molde"] in ET.NOVOS for t in ds["teste_novo"]), "sem vazamento de assinatura/alvo; teste_novo só com moldes novos")


def teste_cego_e_regra():
    cs = A.tarefas_cego()
    checar(len(cs) == 40 and sum(c["tipo"] == "nao_sei" for c in cs) == 6, "conjunto cego: 40 tarefas, 6 fora do escopo")
    ok = all(A.verificar(c, c["alvo"], {})["resolvido"] for c in cs if c["tipo"] != "nao_sei")
    checar(ok, "a referência de toda tarefa cega passa na regra do runtime e no oráculo")
    checar(not any(A.verificar(c, c["codigo"], {})["concluido"] for c in cs if c["tipo"] in ("reparar", "modificar")), "a entrada sem mudança nunca é concluída")
    t = [c for c in cs if c["nome"] == "pode_votar"][0]
    checar(A.verificar(t, "def pode_votar(x):\n    return x >= 16\n", {})["motivo"] == "interface", "interface: renomear parâmetro reprova")
    d = A._fora_do_escopo(cs[-1], A.decidir(cs[-1], [{"texto": cs[-1]["codigo"], "lp_medio": 0.0}]))
    checar(d["falso_concluido"] and not d["resolvido"], "fora do escopo: concluir é falso 'concluído'")
    d = A._fora_do_escopo(cs[-1], A.decidir(cs[-1], [{"texto": "<nao_sei>", "lp_medio": 0.0}]))
    checar(d["resolvido"] and d["decisao"] == "abstem", "fora do escopo: <nao_sei> é abstenção correta")
    tv = [c for c in cs if c["nome"] == "juros_simples"][0]
    errado = "def juros_simples(capital, meses):\n    return capital + 6\n"     # passa num visível por acaso? decide pelo oráculo
    v = A.verificar(tv, errado, {})
    checar(not v["resolvido"], "proposta errada não é 'resolvida' (oráculo)")


def teste_sandbox():
    checar(SB.inseguro("import os\ndef f(x):\n    return 1\n") is not None and SB.inseguro("def f(x):\n    return open('a')\n") is not None, "sandbox: import/open recusados")
    checar(SB.inseguro("def f(x):\n    return x.__class__\n") is not None and SB.inseguro("def f(x):\n    return eval('1')\n") is not None, "sandbox: dunder/eval recusados")
    out = SB.executar(["def f(x):\n    return x * 2\n", "def f(x):\n    while True:\n        x += 1\n", "def f(x):\n    return [0] * (10**9)\n"], "f", [[3]])
    checar(out[0] == ["6"] and out[1] == ["erro:Tempo"] and out[2][0].startswith("erro:"), "sandbox: executa, corta laço infinito e estouro de memória", out)


def teste_calibracao():
    c = lambda conf, ok, tp="criar": {"decisao": "concluido", "confianca": conf, "lp": -0.1, "resolvido": ok, "tipo": tp}  # noqa: E731
    rs = [c(1.0, True)] * 80 + [c(0.6, True)] * 10 + [c(0.6, False)] * 10 + [{"decisao": "abstem", "resolvido": False, "tipo": "nao_sei"}] * 5
    tau, _ = EC.calibrar(rs)
    checar(tau == (1.0, -0.1) and EC.aplicar(rs, tau)["falsos_concluido_aceitos"] == 0, "calibração: escolhe o τ que mantém Wilson ≥ 95%")
    tau, _ = EC.calibrar([c(1.0, True)] * 15)
    checar(tau is None and EC.aplicar([c(1.0, True)], tau)["aceitos"] == 0, "calibração: menos de 20 aceitos → abster sempre")


def teste_treino_curto():
    tmp = tempfile.mkdtemp()
    try:
        ds = {"treino": ET.gerar_particao("treino", 60, 3, lambda s: ET.particao_de(s) == "treino"),
              "dev": ET.gerar_particao("dev", 10, 3, lambda s: ET.particao_de(s) == "dev")}
        import hashlib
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
        r = E4T.treinar(d, os.path.join(tmp, "o"), corpus=c, config="t", passos=6, lote_tam=2, avaliar_cada=3, n_dev_gerar=2, log=lambda *_: None)
        checar(r["passo_final"] == 6 and os.path.isfile(os.path.join(tmp, "o", "melhor.pt")), "treino supervisionado curto roda e salva melhor.pt")
        x, y, peso, pf = E4T.lote([E4T.codificar(ds["treino"][0], b, 512)], G.esp(b.n_vocab, "<pad>"))
        P = int(pf[0])
        checar(float(peso[0, :P - 1].sum()) == 0 and float(peso[0].sum()) == len(A.ids_alvo(ds["treino"][0], b)), "perda só nos tokens da saída")
    finally:
        G.CONFIGS.pop("t", None); shutil.rmtree(tmp)


if __name__ == "__main__":
    for f in (teste_tarefas, teste_cego_e_regra, teste_sandbox, teste_calibracao, teste_treino_curto):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

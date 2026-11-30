"""E7: protocolo, métricas e regra de decisão (escritas ANTES do treino).

PORTÃO NO DEV (antes de abrir o teste): para R1 e R2, `usa_pedido` com postos completos nos pares mesmo_codigo do dev ≥ 0,60 e IC 95 %
(bootstrap de pares) com limite inferior > 0,5. Se qualquer um falhar, o teste NÃO é aberto e o resultado é negativo.

REGRA NO TESTE (as duas sementes pareadas: teste_s3/freq_s1/R1 e teste_s4/freq_s2/R2):
  1. resolvidas R − freq > 0 com IC 95 % por família (bootstrap) acima de 0;
  2. usa_pedido de R ≥ 0,60 com IC 95 % (bootstrap de pares) acima de 0,5 nos pares mesmo_codigo do teste;
  3. patches inválidos de R ≤ freq;
  4. falsos "concluído" de R ≤ freq.
Se falhar: nenhum treino longo; o modelo ainda não aprendeu a semântica do pedido."""
import hashlib, json, os, random

from . import e5_programas as P, e6_avaliacao as X6

VERSAO = "lia-e7-avaliacao/1"
REGRA = __doc__.split("REGRA NO TESTE")[1].strip()
PORTAO_DEV = {"usa_pedido_min": 0.60, "ic_inferior_acima_de": 0.5}
ARQUIVOS = X6.ARQUIVOS_CODIGO + ("e7_contrastivo.py", "e7_treino.py", "e7_avaliacao.py", "e7_cli.py")


def hashes_codigo():
    aqui = os.path.dirname(os.path.abspath(__file__))
    return {f: X6.sha(os.path.join(aqui, f)) for f in ARQUIVOS}


def conferir(prot):
    erros = []
    d = prot["dados"]["dir"]
    if json.load(open(os.path.join(d, "manifesto.json")))["hash_conjunto"] != prot["dados"]["hash_conjunto"]:
        erros.append("dados")
    for k in prot["matriz"]:
        if P.hash_part([json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))]) != prot["dados"]["particoes"][k]:
            erros.append("partição %s" % k)
    for f, h in hashes_codigo().items():
        if prot["codigo"].get(f) != h:
            erros.append("código %s" % f)
    for n, c in list(prot["checkpoints"].items()) + list(prot["tabelas_frequencia"].items()):
        if X6.sha(c["caminho"]) != c["sha256"]:
            erros.append(n)
    return erros


def portao_dev(dev_json, nomes=("R1", "R2")):
    d = json.load(open(dev_json))["sistemas"]
    out = {}
    for n in nomes:
        u = d[n]["usa_pedido_completo"]
        out[n] = {"usa_pedido": u["usa_pedido"], "ic95": u["ic95"], "passa": u["usa_pedido"] >= PORTAO_DEV["usa_pedido_min"] and u["ic95"][0] > PORTAO_DEV["ic_inferior_acima_de"]}
    return out, all(v["passa"] for v in out.values())


def usa_pedido_ic(ts, dir_estado, sistema, alvos, n_boot=4000, semente=0):
    por_id = {t["id"]: t for t in ts}; pares = {}
    for t in ts:
        if t.get("contrafactual") == "mesmo_codigo":
            pares.setdefault(t["par"], []).append(t["id"])
    v = []
    for ids in pares.values():
        a, b = sorted(ids)
        oa, ob = X6.ordem_salva(dir_estado, sistema, a), X6.ordem_salva(dir_estado, sistema, b)
        x = []
        for i, ox, oy in ((a, oa, ob), (b, ob, oa)):
            c = alvos.get(i)
            if c is not None:
                p1, p2 = X6.posto(ox, c), X6.posto(oy, c)
                x.append(1.0 if p1 < p2 else 0.5 if p1 == p2 else 0.0)
        if x:
            v.append(x)
    r = random.Random(semente); m = lambda ps: sum(sum(x) for x in ps) / max(1, sum(len(x) for x in ps))  # noqa: E731
    bs = sorted(m([r.choice(v) for _ in v]) for _ in range(n_boot))
    return {"usa_pedido": round(m(v), 4), "ic95": [round(bs[int(0.025 * n_boot)], 4), round(bs[int(0.975 * n_boot) - 1], 4)], "pares": len(v)}


def relatorio(protocolo, resultados):
    prot = json.load(open(os.path.join(protocolo, "PROTOCOLO.json")))
    h = X6.sha(os.path.join(protocolo, "PROTOCOLO.json"))
    rels = {p: json.load(open(os.path.join(resultados, p + ".json"))) for p in prot["matriz"]}
    for p, rel in rels.items():
        if rel["protocolo"] != h:
            raise SystemExit("%s foi gerado com outro protocolo" % p)
    rs = lambda p, s: rels[p]["sistemas"][s]["resultados"]  # noqa: E731
    out = {"protocolo": h, "sementes": {}, "cruzado": {}}
    passa = True
    for k, sp in prot["sementes_pareadas"].items():
        p, f, q, qa = sp["dados"], sp["freq"], sp["neural"], sp["anterior"]
        S = rels[p]["sistemas"]
        d = {"R_menos_freq": X6.bootstrap_familias(rs(p, q), rs(p, f)), "R_menos_fonte": X6.bootstrap_familias(rs(p, q), rs(p, "fonte")),
             "R_menos_Q_anterior": X6.bootstrap_familias(rs(p, q), rs(p, qa)), "freq_menos_fonte": X6.bootstrap_familias(rs(p, f), rs(p, "fonte"))}
        u = S[q]["resumo"]["usa_pedido_ic"]
        crit = {"1_R_acima_freq": d["R_menos_freq"]["ic95_pp"][0] > 0, "2_usa_pedido": u["usa_pedido"] >= 0.60 and u["ic95"][0] > 0.5,
                "3_invalidos_R_le_freq": S[q]["resumo"]["patches_invalidos_pct"] <= S[f]["resumo"]["patches_invalidos_pct"],
                "4_falsos_R_le_freq": S[q]["resumo"]["falsos_concluido"] <= S[f]["resumo"]["falsos_concluido"]}
        passa = passa and all(crit.values())
        out["sementes"][k] = {"dados": p, "freq": f, "neural": q, "diferencas": d, "usa_pedido": {s: S[s]["resumo"]["usa_pedido_ic"] for s in (q, qa)},
                              "criterios": crit}
    for p in prot["matriz"]:
        out["cruzado"][p] = {a + "_menos_" + b: X6.bootstrap_familias(rs(p, a), rs(p, b)) for a, b in
                             (("R1", "freq_s1"), ("R2", "freq_s2"), ("R1", "freq_s2"), ("R2", "freq_s1"), ("R1", "R2"), ("R1", "Q1"), ("R2", "Q2"))}
    out["decisao"] = "E7 passa: o ranking contrastivo agrega valor sobre a frequência (capacidade estreita)" if passa else \
        "E7 NÃO passa: sem justificativa para treino longo; o modelo ainda não aprendeu a semântica do pedido"
    return out

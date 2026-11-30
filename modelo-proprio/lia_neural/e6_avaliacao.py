"""E6: protocolo congelado, matriz de sistemas e análise (pareada, agrupada por família, contrafactual).

Sistemas (mesmo executor, mesmo orçamento, mesma regra de validade e mesmo verificador para A, B e C):
  A `fonte`      enumeração em ordem de fonte, 5 tentativas
  B `freq_sK`    prior de frequência estimado só no treino do E5 (amostra de 8000 tarefas com a semente K), 5 tentativas
  C `QK`         prior neural (checkpoint E5b da semente K) ordenando a enumeração pela log-verossimilhança do patch, 5 tentativas
  D `exaustiva`  todas as mudanças enumeradas — REFERÊNCIA SUPERIOR com orçamento desigual, não é baseline de orçamento igual
Os testes ocultos (oráculo) só entram depois que o runtime decidiu."""
import hashlib, json, os, random

from . import agente_runtime as R, e5_avaliacao as E, e5_programas as P

VERSAO = "lia-e6-avaliacao/1"
ARQUIVOS_CODIGO = ("agente_runtime.py", "e5_avaliacao.py", "e5_programas.py", "e6_contrafactual.py", "e6_avaliacao.py", "e4_sandbox.py",
                   "repair_dados.py", "gerador_modelo.py", "e4_avaliacao.py", "e4_treino.py", "cli.py")


def sha(caminho):
    return hashlib.sha256(open(caminho, "rb").read()).hexdigest()


def hashes_codigo():
    aqui = os.path.dirname(os.path.abspath(__file__))
    return {f: sha(os.path.join(aqui, f)) for f in ARQUIVOS_CODIGO}


def conferir_protocolo(prot, dados_dir):
    """-> lista de divergências entre o protocolo congelado e o que está no disco agora (vazia = pode rodar)"""
    erros = []
    man = json.load(open(os.path.join(dados_dir, "manifesto.json")))
    if man["hash_conjunto"] != prot["dados"]["hash_conjunto"]:
        erros.append("dados: hash_conjunto")
    for k, v in prot["dados"]["particoes"].items():
        if P.hash_part([json.loads(l) for l in open(os.path.join(dados_dir, k + ".jsonl"))]) != v:
            erros.append("dados: partição %s" % k)
    for f, h in hashes_codigo().items():
        if prot["codigo"].get(f) != h:
            erros.append("código: %s" % f)
    for nome, c in prot["checkpoints"].items():
        if sha(c["caminho"]) != c["sha256"]:
            erros.append("checkpoint %s" % nome)
    for nome, c in prot["tabelas_frequencia"].items():
        if sha(c["caminho"]) != c["sha256"]:
            erros.append("tabela %s" % nome)
    return erros


# ------------------------------------------------------------------ análise
def alvo_id(t):
    """id do candidato enumerado que reproduz a referência (None: o conserto certo não está na enumeração)"""
    if t["tipo"] != "reparar":
        return None
    ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
    ref = t["ref"].rstrip("\n")
    return next((c["id"] for c in cands if c["fonte"].rstrip("\n") == ref), None)


def ordem_salva(dir_estado, sistema, tid):
    d = json.load(open(os.path.join(dir_estado, "%s__%s.json" % (sistema, tid))))
    return [c["id"] for c in d["ordem"]]


def neural_pontuou(dir_estado, sistema, tid):
    d = json.load(open(os.path.join(dir_estado, "%s__%s.json" % (sistema, tid))))
    ev = next(c["evidencia"] for c in d["comandos"] if c["worker"] == sistema)
    return ev.get("lp_topo") is not None and ev["lp_topo"] != float("-inf")


def posto(ordem, cid):
    return ordem.index(cid) + 1 if cid in ordem else None


def contrafactual(tarefas, rs, dir_estado, sistema, alvos):
    """mesmo_codigo: o conserto de A fica mais bem colocado sob o pedido de A do que sob o pedido de B? (0,5 = ignora o pedido)
    mesmo_pedido: posto do conserto certo em cada código; ambos resolvidos no par."""
    por_id = {t["id"]: t for t in tarefas}; res = {r["id"]: r for r in rs}
    pares = {}
    for t in tarefas:
        if t.get("par"):
            pares.setdefault(t["par"], []).append(t["id"])
    mc_score, mc_iguais, mc_n, mp_postos, mp_ambos, mp_n, mc_ambos = [], 0, 0, [], 0, 0, 0
    for ids in pares.values():
        a, b = sorted(ids)
        ta = por_id[a]
        oa, ob = ordem_salva(dir_estado, sistema, a), ordem_salva(dir_estado, sistema, b)
        if ta["contrafactual"] == "mesmo_codigo":
            mc_n += 1; mc_iguais += oa == ob; mc_ambos += res[a]["resolvido"] and res[b]["resolvido"]
            for x, ox, oy in ((a, oa, ob), (b, ob, oa)):
                c = alvos.get(x)
                if c is None:
                    continue
                p1, p2 = posto(ox, c), posto(oy, c)
                mc_score.append(1.0 if p1 < p2 else 0.5 if p1 == p2 else 0.0)
        else:
            mp_n += 1; mp_ambos += res[a]["resolvido"] and res[b]["resolvido"]
            for x, ox in ((a, oa), (b, ob)):
                c = alvos.get(x)
                if c is not None:
                    mp_postos.append(posto(ox, c))
    med = lambda v: sorted(v)[len(v) // 2] if v else None
    return {"mesmo_codigo": {"pares": mc_n, "ordem_identica": mc_iguais, "usa_pedido": round(sum(mc_score) / len(mc_score), 3) if mc_score else None,
                             "n_comparacoes": len(mc_score), "ambos_resolvidos": mc_ambos},
            "mesmo_pedido": {"pares": mp_n, "posto_mediano_do_conserto": med(mp_postos), "no_top5": sum(p <= 5 for p in mp_postos), "n": len(mp_postos),
                             "ambos_resolvidos": mp_ambos}}


def bootstrap_familias(rs_x, rs_y, n=4000, semente=0):
    """diferença pareada (x − y) na taxa de resolvidas entre tarefas solucionáveis, IC 95 % por reamostragem de FAMÍLIAS"""
    fam = {}
    for a, b in zip(rs_x, rs_y):
        assert a["id"] == b["id"]
        if a["tipo"] == "nao_sei":
            continue
        fam.setdefault(a["familia"], []).append((a["resolvido"], b["resolvido"]))
    ks = sorted(fam); r = random.Random(semente)
    tot = lambda sel: (sum(x - y for k in sel for x, y in fam[k]), sum(len(fam[k]) for k in sel))
    d, m = tot(ks)
    ds = []
    for _ in range(n):
        s, mm = tot([r.choice(ks) for _ in ks])
        ds.append(s / mm)
    ds.sort()
    so_x = sum(x and not y for k in ks for x, y in fam[k]); so_y = sum(y and not x for k in ks for x, y in fam[k])
    return {"diferenca_pp": round(100 * d / m, 2), "ic95_pp": [round(100 * ds[int(0.025 * n)], 2), round(100 * ds[int(0.975 * n) - 1], 2)],
            "so_x": so_x, "so_y": so_y, "familias": len(ks), "n": m}


def por_familia(rs):
    out = {}
    for x in rs:
        if x["tipo"] == "nao_sei":
            continue
        f = out.setdefault(x["familia"], [0, 0]); f[0] += x["resolvido"]; f[1] += 1
    return out

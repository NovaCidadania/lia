"""E19 etapa 1 (E19.md): pools -> pontuações -> análise de ranking. Sem treino; nenhum teste fechado é lido ou gerado.

  python -m lia_neural.e19_cli pools
  python -m lia_neural.e19_cli pontuar --pontuador P-s1 [--threads 2]
  python -m lia_neural.e19_cli analisar
"""
import argparse, hashlib, json, os, random, resource, time

from . import e19_ranking as Rk

BASE = os.path.expanduser("~/.lia/modelo-proprio/e19")
E18 = os.path.expanduser("~/.lia/modelo-proprio/e18")
DADOS18 = os.path.join(E18, "dados-v1")
POOLS = os.path.join(BASE, "pools-v1")
PONT = os.path.join(BASE, "pontuacoes")
CKPT = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
PARTICOES = ["val_id", "val_lacuna", "val_frase", "ood_dev", "ood_dev_lacuna", "ood_dev_frase", "manual"]
PONTUADORES = (["P-s%d" % s for s in (1, 2)] + ["P-s%d-%s" % (s, a) for s in (1, 2) for a in ("sem_pedido", "sem_exemplos", "incond", "parser")]
               + ["aleatorio-s1", "aleatorio-s2", "uniforme", "enumeracao", "templates", "copia", "freq", "freq_cond", "centro"])


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def ler(p):
    return [json.loads(l) for l in open(p)]


def cmd_pools(a):
    os.makedirs(POOLS, exist_ok=True)
    man = {"versao": Rk.VERSAO, "n_pool": Rk.N_POOL, "n_uma": Rk.N_UMA, "origem_dados": DADOS18, "particoes": {}}
    for p in PARTICOES:
        dst = os.path.join(POOLS, p + ".jsonl")
        if os.path.exists(dst):
            raise SystemExit("recusado: %s existe" % dst)
        t0 = time.time(); n = 0; info = {}
        with open(dst, "w") as f:
            for t in ler(os.path.join(DADOS18, p + ".jsonl")):
                pool, i = Rk.gerar_pool(t)
                for k, v in i.items():
                    info[k] = info.get(k, 0) + v
                f.write(json.dumps({"id": t["id"], "particao": p, "pool": pool, "info": i}, ensure_ascii=False) + "\n"); n += 1
        os.chmod(dst, 0o444)
        man["particoes"][p] = {"tarefas": n, "sha256": _sha(dst), "segundos": round(time.time() - t0, 1), "info": info,
                               "origem_sha256": _sha(os.path.join(DADOS18, p + ".jsonl"))}
        print(p, man["particoes"][p], flush=True)
    json.dump(man, open(os.path.join(POOLS, "manifesto.json"), "w"), indent=1)


def _tarefas():
    ts = {}
    for p in PARTICOES:
        for t in ler(os.path.join(DADOS18, p + ".jsonl")):
            ts[(t["id"], p)] = t
    return ts


def cmd_pontuar(a):
    import torch
    torch.set_num_threads(a.threads)
    nome = a.pontuador
    os.makedirs(PONT, exist_ok=True)
    dst = os.path.join(PONT, nome + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    ts = _tarefas()
    treino = None
    if nome in ("templates", "copia", "freq", "freq_cond"):
        treino = ler(os.path.join(DADOS18, "treino.jsonl"))
    fn, modelo, kw = None, None, {}
    if nome.startswith("P-s") or nome.startswith("aleatorio"):
        s = int(nome.split("-s")[1][0])
        modelo = Rk._modelo("aleatorio", s) if nome.startswith("aleatorio") else Rk._modelo(CKPT[s])
        suf = nome.split("-", 2)[2] if nome.count("-") >= 2 else ""
        kw = {"sem_pedido": suf in ("sem_pedido", "incond"), "sem_exemplos": suf in ("sem_exemplos", "incond"),
              "contrato": "parser" if suf == "parser" else "ouro"}
    elif nome == "templates":
        tp = Rk.Templates(treino); fn = lambda t, c: tp(t, c["tokens"])
    elif nome == "copia":
        cp = Rk.Copia(treino); cache = {}

        def fn(t, c):
            if t["id"] not in cache:
                cache[t["id"]] = cp.vizinhos(t)
            from collections import Counter
            q = Counter(c["tokens"])
            return max([Rk.Copia.sim(q, v) for v in cache[t["id"]]] or [0.0])
    elif nome in ("freq", "freq_cond"):
        fq = Rk.Frequencia(treino)
        fn = (lambda t, c: fq.bigrama(c["tokens"])) if nome == "freq" else (lambda t, c: fq.condicionado(t, c["tokens"]))
    elif nome == "centro":
        fn = "centro"        # artefato do pool: semelhança média com os outros candidatos (não lê a tarefa)
    elif nome == "uniforme":
        fn = lambda t, c: 0.0
    elif nome == "enumeracao":
        fn = lambda t, c: Rk.enumeracao(c["tokens"])
    else:
        raise SystemExit("pontuador desconhecido")
    parts = ["manual"] if kw.get("contrato") == "parser" else PARTICOES
    out, t0 = {}, time.time()
    for p in parts:
        for linha in ler(os.path.join(POOLS, p + ".jsonl")):
            t = ts[(linha["id"], p)]
            ta = time.time()
            if modelo is not None:
                sc = Rk.pontuar_prior(modelo, t, linha["pool"], **kw)
                out[p + "|" + t["id"]] = {"soma": [x[0] for x in sc], "seg": round(time.time() - ta, 4)}
            elif fn == "centro":
                from collections import Counter
                cs = [Counter(c["tokens"]) for c in linha["pool"]]
                out[p + "|" + t["id"]] = {"soma": [sum(Rk.Copia.sim(x, y) for j, y in enumerate(cs) if j != i) / max(1, len(cs) - 1)
                                                   for i, x in enumerate(cs)], "seg": round(time.time() - ta, 4)}
            else:
                out[p + "|" + t["id"]] = {"soma": [fn(t, c) for c in linha["pool"]], "seg": round(time.time() - ta, 4)}
        print(p, "%.0fs" % (time.time() - t0), flush=True)
    json.dump({"pontuador": nome, "segundos": round(time.time() - t0, 1), "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
               "pontuacoes": out}, open(dst, "w"))
    os.chmod(dst, 0o444)


# ------------------------------------------------------------------ análise (escrita antes de ver pontuações; E19.md §5)
BASELINES = ["uniforme", "enumeracao", "templates", "copia", "freq", "freq_cond", "centro"]   # + aleatorio-s<mesma semente>


def _metricas(nome, pools, ts, media=False):
    """-> {chave: registro por tarefa}"""
    d = json.load(open(os.path.join(PONT, nome + ".json")))["pontuacoes"]
    out = {}
    for k, linha in pools.items():
        if k not in d:
            continue
        pool = linha["pool"]
        sc = d[k]["soma"]
        if media:
            sc = [x / len(c["tokens"]) for x, c in zip(sc, pool)]
        rot = [c["origem"] == "ref" for c in pool]
        comp = [len(c["tokens"]) for c in pool]
        rk = Rk.posto(sc, rot)
        ex, ac, cor = Rk.busca_simulada(sc, pool, 10, semente=0)
        p, tid = k.split("|", 1)
        t = ts[(tid, p)]
        ref = sc[rot.index(True)]
        por_classe = {}
        for s_, c in zip(sc, pool):
            if c["origem"] == "ref":
                continue
            cl = c["origem"].split(":")[0] if c["origem"].startswith("duas") else c["origem"]
            por_classe.setdefault(cl, []).append(1.0 if ref > s_ else 0.5 if ref == s_ else 0.0)
        out[k] = {"id": tid, "particao": p, "nivel": t["nivel"], "celula": t.get("celula") or "-", "estrutura": t["estrutura"],
                  "variante": t["variante"], "rr": 1.0 / rk, "posto": rk, "top1": rk <= 1.0, "top5": rk <= 5.0,
                  "auc": Rk.auc(sc, rot), "auc_mesmo_comp": Rk.auc(sc, rot, comp), "exec": ex, "aceitou": ac, "aceito_correto": cor,
                  "por_classe": {c: sum(v) / len(v) for c, v in por_classe.items()}, "seg": d[k]["seg"]}
    return out


def _agrega(rs):
    n = len(rs)
    if not n:
        return None
    am = [r["auc_mesmo_comp"] for r in rs if r["auc_mesmo_comp"] is not None]
    return {"n": n, "MRR": round(sum(r["rr"] for r in rs) / n, 3), "top1": sum(r["top1"] for r in rs), "top5": sum(r["top5"] for r in rs),
            "posto_mediano": sorted(r["posto"] for r in rs)[n // 2], "AUC": round(sum(r["auc"] for r in rs) / n, 3),
            "AUC_mesmo_comp": round(sum(am) / len(am), 3) if am else None,
            "busca10_correto": sum(r["aceito_correto"] for r in rs), "busca10_exec_medio": round(sum(r["exec"] for r in rs) / n, 2),
            "busca10_falso_aceite": sum(r["aceitou"] and not r["aceito_correto"] for r in rs), "seg_medio": round(sum(r["seg"] for r in rs) / n, 3)}


def _boot(a, b, part):
    from . import e18_cli as C18
    ra = [dict(r, particao=r["particao"]) for k, r in a.items() if r["particao"] == part]
    rb = [r for k, r in b.items() if r["particao"] == part]
    return C18.bootstrap(ra, rb, estrato="celula" if part.startswith("ood") else "estrutura", metrica="rr")


def cmd_analisar(a):
    pools = {}
    for p in PARTICOES:
        for l in ler(os.path.join(POOLS, p + ".jsonl")):
            pools[p + "|" + l["id"]] = l
    ts = _tarefas()
    disp = [n for n in PONTUADORES if os.path.exists(os.path.join(PONT, n + ".json"))]
    M = {n: _metricas(n, pools, ts) for n in disp}
    Mm = {n: _metricas(n, pools, ts, media=True) for n in disp if n.startswith("P-s") or n.startswith("aleatorio")}
    R = {"tabela": {}, "gates": {}, "comparacoes": {}, "por_nivel": {}, "por_celula": {}, "por_classe": {}, "media_por_token": {}}
    for n in disp:
        for p in PARTICOES:
            rs = [r for r in M[n].values() if r["particao"] == p]
            if p == "val_frase":
                for v in ("par_original", "frase_nova"):
                    R["tabela"]["%s|val_frase:%s" % (n, v)] = _agrega([r for r in rs if r["variante"] == v])
            else:
                R["tabela"]["%s|%s" % (n, p)] = _agrega(rs)
        for p in ("val_id", "ood_dev"):
            rs = [r for r in M[n].values() if r["particao"] == p]
            if p == "val_id":
                R["por_nivel"][n] = {lv: _agrega([r for r in rs if r["nivel"] == lv])["MRR"] for lv in sorted({r["nivel"] for r in rs})}
            else:
                R["por_celula"][n] = {c: _agrega([r for r in rs if r["celula"] == c])["MRR"] for c in sorted({r["celula"] for r in rs})}
            cl = {}
            for r in rs:
                for c, v in r["por_classe"].items():
                    cl.setdefault(c, []).append(v)
            R["por_classe"]["%s|%s" % (n, p)] = {c: round(sum(v) / len(v), 3) for c, v in sorted(cl.items())}
    for n, mm in Mm.items():
        for p in ("val_id", "ood_dev"):
            ag = _agrega([r for r in mm.values() if r["particao"] == p])
            if ag:
                R["media_por_token"]["%s|%s" % (n, p)] = ag["MRR"]
    # gates (E19.md §5)
    for s in (1, 2):
        P = "P-s%d" % s
        if P not in M:
            continue
        bases = BASELINES + ["aleatorio-s%d" % s]
        g = {}
        for part, gate in (("val_id", "G-R1"), ("ood_dev", "G-R2")):
            cmp_ = {b: _boot(M[P], M[b], part) for b in bases if b in M}
            R["comparacoes"]["%s|%s" % (P, part)] = cmp_
            ok = len(cmp_) == len(bases) and all(c and c["ic95"][0] > 0 for c in cmp_.values())
            if part == "ood_dev" and ok:
                melhor = {c: max(R["por_celula"][b][c] for b in bases) for c in R["por_celula"][P]}
                ok = all(R["por_celula"][P][c] > melhor[c] for c in melhor)
            g[gate] = ok
            # G-R3: robustez de comprimento
            mm = R["media_por_token"]["%s|%s" % (P, part)]
            melhor_mrr = max(R["tabela"]["%s|%s" % (b, part)]["MRR"] for b in bases if b in M)
            melhor_aucc = max(R["tabela"]["%s|%s" % (b, part)]["AUC_mesmo_comp"] or 0 for b in bases if b in M)
            g["G-R3|" + part] = mm > melhor_mrr and (R["tabela"]["%s|%s" % (P, part)]["AUC_mesmo_comp"] or 0) > melhor_aucc
            # G-R4: usa o contrato (P > P incondicional)
            inc = "P-s%d-incond" % s
            if inc in M:
                c = _boot(M[P], M[inc], part); R["comparacoes"]["%s|%s|incond" % (P, part)] = c
                g["G-R4|" + part] = bool(c and c["ic95"][0] > 0)
        for ab, part in (("sem_exemplos", "val_lacuna"), ("sem_exemplos", "ood_dev_lacuna"), ("sem_pedido", "val_id"), ("sem_pedido", "ood_dev")):
            nm = "P-s%d-%s" % (s, ab)
            if nm in M:
                R["comparacoes"]["%s|%s|%s" % (P, part, ab)] = _boot(M[P], M[nm], part)
        R["gates"][P] = g
    R["decisao_etapa1"] = ("PASSA: registrar etapa 2" if R["gates"] and len(R["gates"]) == 2 and all(all(g.values()) and len(g) == 6 for g in R["gates"].values())
                           else "PARA: o prior não ordena consistentemente acima das linhas de base (E19.md §6)")
    json.dump(R, open(os.path.join(BASE, "analise_etapa1.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({"gates": R["gates"], "decisao": R["decisao_etapa1"]}, indent=1))


def main():
    ap = argparse.ArgumentParser(prog="e19")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("pools"); sp.add_parser("analisar")
    p = sp.add_parser("pontuar"); p.add_argument("--pontuador", required=True, choices=PONTUADORES); p.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    {"pools": cmd_pools, "pontuar": cmd_pontuar, "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

"""E20 (E20.md): controle de busca sem modelo × pontuação por peça.

  python -m lia_neural.e20_cli dados_val                 # val_in (novas tarefas das células de treino) + dev (E18 ood_dev, consumido)
  python -m lia_neural.e20_cli treinar --semente S       # pontuador por peça, só com o treino
  python -m lia_neural.e20_cli avaliar --particao P      # fluxo comum + C0 + todos os ordenadores + busca
  python -m lia_neural.e20_cli analisar --fase val|teste
  python -m lia_neural.e20_cli dados_teste               # SÓ depois do congelamento e com G2 aprovado
"""
import argparse, hashlib, json, os, random, resource, time

BASE = os.path.expanduser("~/.lia/modelo-proprio/e20")
E18 = os.path.expanduser("~/.lia/modelo-proprio/e18")
DADOS18 = os.path.join(E18, "dados-v1")
DADOS = os.path.join(BASE, "dados")
CKPT18 = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
N_VAL_CEL, N_VAL_LAC = 20, 5
N_TESTE_FAM, N_TESTE_LAC = 40, 10
ORCAMENTOS = (10, 50)
C0_LIMITE, C0_TEMPO = 500, 20.0
SISTEMAS_FLUXO = (["uniforme", "centro"] + ["C2-s%d" % s for s in (1, 2)] + ["D-s%d" % s for s in (1, 2)] + ["P-s%d" % s for s in (1, 2)]
                  + ["P-s%d-sem_ex" % s for s in (1, 2)] + ["D-s%d-sem_ex" % s for s in (1, 2)] + ["Pestrut-s%d" % s for s in (1, 2)]
                  + ["expr-s%d" % s for s in (1, 2)])


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def ler(p):
    return [json.loads(l) for l in open(p)]


def _gravar(nome, ts):
    os.makedirs(DADOS, exist_ok=True)
    p = os.path.join(DADOS, nome + ".jsonl")
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    with open(p, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    os.chmod(p, 0o444)
    return {"tarefas": len(ts), "sha256": _sha(p)}


def cmd_dados_val(a):
    from . import e18_tarefas as T, e17_tarefas as T17
    r = random.Random(20201)
    vistos = set()
    for p in ("treino", "val_id", "val_lacuna", "val_frase", "ood_dev", "ood_dev_lacuna", "ood_dev_frase", "val_ids_novos", "manual"):
        vistos |= {" ".join(t["tokens"]) for t in ler(os.path.join(DADOS18, p + ".jsonl"))}
    man = {"particoes": {}}
    for nome, lac, n in (("val_in", False, N_VAL_CEL), ("val_in_lacuna", True, N_VAL_LAC)):
        ts = []
        for cel in T.CELULAS_TREINO:
            k, tent = 0, 0
            while k < n:
                tent += 1
                if tent > n * 400:
                    raise SystemExit("geração insuficiente %s %s" % (nome, cel))
                t, m = T.criar_tarefa(r, 7, r.choice([0, 1]), T17.NOMES_A, celula=cel, lacuna=lac, vistos=vistos, destino="treino")
                if t:
                    vistos.add(" ".join(t["tokens"])); t["particao"] = nome; ts.append(t); k += 1
        man["particoes"][nome] = _gravar(nome, ts)
    for nome, orig in (("dev_ood", "ood_dev"), ("dev_ood_lacuna", "ood_dev_lacuna")):
        ts = [dict(t, particao=nome) for t in ler(os.path.join(DADOS18, orig + ".jsonl"))]
        man["particoes"][nome] = dict(_gravar(nome, ts), origem=orig + " (E18, consumido: só diagnóstico)")
    json.dump(man, open(os.path.join(DADOS, "manifesto_val.json"), "w"), indent=1)
    print(json.dumps(man, indent=1))


def cmd_dados_teste(a):
    from . import e20_tarefas as E
    av = os.path.join(BASE, "analise_val.json")
    cg = os.path.join(BASE, "congelado.json")
    if not (os.path.exists(av) and os.path.exists(cg)):
        raise SystemExit("recusado: falta congelamento ou análise de validação")
    if not json.load(open(av)).get("G2_passa"):
        raise SystemExit("recusado: G2 não passou; o teste não é gerado (E20.md §6)")
    for arq, h in json.load(open(cg))["hashes"].items():
        if _sha(arq) != h:
            raise SystemExit("recusado: %s mudou depois do congelamento" % arq)
    r = random.Random(20202)
    vistos = set()
    for p in os.listdir(DADOS18):
        if p.endswith(".jsonl"):
            vistos |= {" ".join(t["tokens"]) for t in ler(os.path.join(DADOS18, p))}
    for p in ("val_in", "val_in_lacuna"):
        vistos |= {" ".join(t["tokens"]) for t in ler(os.path.join(DADOS, p + ".jsonl"))}
    man = {"particoes": {}, "familias": [E.nome_familia(c, m) for c, m in E.FAMILIAS_TESTE]}
    for nome, lac, n in (("teste", False, N_TESTE_FAM), ("teste_lacuna", True, N_TESTE_LAC)):
        ts = []
        for corpo, mods in E.FAMILIAS_TESTE:
            k, tent = 0, 0
            while k < n:
                tent += 1
                if tent > n * 2000:
                    raise SystemExit("geração insuficiente %s %s" % (nome, E.nome_familia(corpo, mods)))
                t, m = E.criar_tarefa_combo(r, corpo, mods, r.choice([0, 1]), vistos, lacuna=lac)
                if t:
                    vistos.add(" ".join(t["tokens"])); t["particao"] = nome; ts.append(t); k += 1
        man["particoes"][nome] = _gravar(nome, ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps(man, indent=1))


def cmd_treinar(a):
    import torch
    from . import e20_pecas as P
    torch.set_num_threads(a.threads)
    dst = os.path.join(BASE, "pecas-s%d" % a.semente)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    os.makedirs(dst)
    tr = ler(os.path.join(DADOS18, "treino.jsonl"))
    m, info = P.treinar(tr, a.semente, epocas=a.epocas, log=lambda s: print(s, flush=True))
    torch.save(m.state_dict(), os.path.join(dst, "modelo.pt"))
    info.update(semente=a.semente, epocas=a.epocas, sha256=_sha(os.path.join(dst, "modelo.pt")),
                rss_max_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    json.dump(info, open(os.path.join(dst, "treino.json"), "w"), indent=1)
    print(json.dumps(info))


def _centro(cands):
    from collections import Counter
    from . import e19_ranking as Rk
    cs = [Counter(c["tokens"]) for c in cands]
    return [sum(Rk.Copia.sim(x, y) for j, y in enumerate(cs) if j != i) / max(1, len(cs) - 1) for i, x in enumerate(cs)]


def avaliar_tarefa(t, mods, nb, pecas):
    """-> registro com, para cada sistema, busca@10/@50, MRR do 1º correto no fluxo, custos"""
    from . import e20_busca as S, e20_pecas as P
    reg = {"id": t["id"], "particao": t["particao"], "celula": t.get("celula"), "lacuna": t.get("lacuna"), "sistemas": {}}
    t0 = time.time()
    cands = S.fluxo(mods[1], t)
    reg["seg_fluxo"] = round(time.time() - t0, 2); reg["n_fluxo"] = len(cands)
    # rótulos (custo de avaliação, não de busca): visíveis para todos; equivalência só para quem passa
    t0 = time.time()
    vis = [S.passa_visiveis(t, c["tokens"]) for c in cands]
    cor = [v and S.correto(t, c["tokens"]) for v, c in zip(vis, cands)]
    reg["seg_rotulo"] = round(time.time() - t0, 2)
    reg["cobertura"] = any(cor); reg["ref_no_fluxo"] = any(c["tokens"] == t["tokens"] for c in cands)
    reg["n_vis_ok"] = sum(vis); reg["n_corretos"] = sum(cor)
    # pontuações
    t0 = time.time()
    lps = {}
    for s in (1, 2):
        lps[s] = S.logprobs_tokens(mods[s], t, cands)
        lps[(s, "se")] = S.logprobs_tokens(mods[s], t, cands, sem_exemplos=True)
    seg_lm = time.time() - t0
    from . import e20_tarefas as E
    bur = [S.posicoes_buracos(E.ESBOCOS[(c["esboco"][0], tuple(c["esboco"][1]))], c["tokens"]) for c in cands]
    expr = {k: [sum(lp[i] for i in b) for lp, b in zip(v, bur)] for k, v in lps.items()}
    tot = {k: [sum(lp) for lp in v] for k, v in lps.items()}
    esb = [(c["esboco"][0], tuple(c["esboco"][1])) for c in cands]
    sc = {"uniforme": [0.0] * len(cands), "centro": _centro(cands)}
    lnb, lnb_se = nb.logp(t), nb.logp(t, True)
    for s in (1, 2):
        lp, lp_se = P.logp_pecas(pecas[s], t), P.logp_pecas(pecas[s], t, True)
        sc["C2-s%d" % s] = tot[s]
        sc["expr-s%d" % s] = expr[s]
        sc["Pestrut-s%d" % s] = [P.score_estrutural(lp, e) for e in esb]
        sc["P-s%d" % s] = [P.score_estrutural(lp, e) + x for e, x in zip(esb, expr[s])]
        sc["P-s%d-sem_ex" % s] = [P.score_estrutural(lp_se, e) + x for e, x in zip(esb, expr[(s, "se")])]
        sc["D-s%d" % s] = [P.score_estrutural(lnb, e) + x for e, x in zip(esb, expr[s])]
        sc["D-s%d-sem_ex" % s] = [P.score_estrutural(lnb_se, e) + x for e, x in zip(esb, expr[(s, "se")])]
    reg["seg_pontuacao"] = round(time.time() - t0, 2); reg["seg_lm"] = round(seg_lm, 2)
    cache = {tuple(c["tokens"]): v for c, v in zip(cands, vis)}
    for nome, v in sc.items():
        rr = random.Random(_seed(t["id"], nome))
        ordem = sorted(range(len(cands)), key=lambda i: (-v[i], rr.random()))
        prim = next((k + 1 for k, i in enumerate(ordem) if cor[i]), None)
        x = {"mrr_cond": (1.0 / prim) if prim else None, "posto_1o_correto": prim}
        for orc in ORCAMENTOS:
            b = S.busca(v, cands, t, orc, semente=_seed(t["id"], nome), cache=cache)
            x["b%d" % orc] = b
        reg["sistemas"][nome] = x
    # C0: enumeração sem modelo, verificação nos visíveis, orçamento de execuções
    t0 = time.time(); n = 0; res = {}
    for toks, ch in S.enumerar_c0(t, C0_LIMITE, C0_TEMPO):
        n += 1
        if S.passa_visiveis(t, toks):
            ok = S.correto(t, toks)
            for orc in ORCAMENTOS + (C0_LIMITE,):
                if n <= orc and orc not in res:
                    res[orc] = {"execucoes": n, "aceitou": True, "sucesso": ok}
            break
    for orc in ORCAMENTOS + (C0_LIMITE,):
        res.setdefault(orc, {"execucoes": min(n, orc), "aceitou": False, "sucesso": False})
    reg["sistemas"]["C0"] = {("b%d" % o): res[o] for o in res}
    reg["sistemas"]["C0"]["programas_enumerados"] = n
    reg["seg_c0"] = round(time.time() - t0, 2)
    return reg


def _seed(*xs):
    return int(hashlib.sha256("|".join(map(str, xs)).encode()).hexdigest()[:12], 16)


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R, e19_ranking as Rk, e20_pecas as P
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    dst = os.path.join(BASE, "aval", a.particao + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    if a.particao.startswith("teste") and not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
        raise SystemExit("recusado: teste não gerado")
    ts = ler(os.path.join(DADOS, a.particao + ".jsonl"))[:a.limite or None]
    mods = {s: Rk._modelo(CKPT18[s]) for s in (1, 2)}
    pecas = {}
    for s in (1, 2):
        m = P.Pecas(); m.load_state_dict(torch.load(os.path.join(BASE, "pecas-s%d" % s, "modelo.pt"), weights_only=True)); m.eval(); pecas[s] = m
    nb = P.NB(ler(os.path.join(DADOS18, "treino.jsonl")))
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        regs.append(avaliar_tarefa(t, mods, nb, pecas))
        if (i + 1) % 10 == 0:
            print("%d/%d %.0fs" % (i + 1, len(ts), time.time() - t0), flush=True)
    out = {"particao": a.particao, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "registros": regs}
    if a.limite:
        dst = dst.replace(".json", "_smoke%d.json" % a.limite)
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise (pré-escrita; E20.md §6)
def _boot(regs, a, b, chave="b10", n=10000, semente=0):
    """diferença pareada de sucesso (pp), bootstrap estratificado por família/célula"""
    por = {}
    for r in regs:
        if a in r["sistemas"] and b in r["sistemas"]:
            por.setdefault(r["celula"], []).append(float(r["sistemas"][a][chave]["sucesso"]) - float(r["sistemas"][b][chave]["sucesso"]))
    N = sum(len(v) for v in por.values())
    if not N:
        return None
    rr = random.Random(semente); am = []
    for _ in range(n):
        s = 0.0
        for v in por.values():
            s += sum(v[rr.randrange(len(v))] for _ in v)
        am.append(100.0 * s / N)
    am.sort()
    tot = sum(sum(v) for v in por.values())
    return {"dif_pp": round(100.0 * tot / N, 1), "ic95": [round(am[int(0.025 * n)], 1), round(am[int(0.975 * n) - 1], 1)],
            "por_familia_pp": {k: round(100.0 * sum(v) / len(v), 1) for k, v in sorted(por.items())}}


def tabela(regs):
    sis = sorted({s for r in regs for s in r["sistemas"]})
    out = {}
    for s in sis:
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"n": len(rs)}
        for orc in ORCAMENTOS + ((C0_LIMITE,) if s == "C0" else ()):
            k = "b%d" % orc
            x["sucesso@%d" % orc] = sum(r["sistemas"][s][k]["sucesso"] for r in rs)
            x["falso_aceite@%d" % orc] = sum(r["sistemas"][s][k]["aceitou"] and not r["sistemas"][s][k]["sucesso"] for r in rs)
            x["exec_medio@%d" % orc] = round(sum(r["sistemas"][s][k]["execucoes"] for r in rs) / len(rs), 2)
        if s != "C0":
            mc = [r["sistemas"][s]["mrr_cond"] or 0.0 for r in rs if r["cobertura"]]
            x["MRR_cond"] = round(sum(mc) / len(mc), 3) if mc else None
        fams = sorted({r["celula"] for r in rs})
        x["por_familia@10"] = {f: "%d/%d" % (sum(r["sistemas"][s]["b10"]["sucesso"] for r in rs if r["celula"] == f), sum(1 for r in rs if r["celula"] == f)) for f in fams}
        out[s] = x
    cob = {"cobertura": sum(r["cobertura"] for r in regs), "ref_no_fluxo": sum(r["ref_no_fluxo"] for r in regs), "n": len(regs),
           "fluxo_medio": round(sum(r["n_fluxo"] for r in regs) / len(regs), 1),
           "seg_medio": {k: round(sum(r[k] for r in regs) / len(regs), 2) for k in ("seg_fluxo", "seg_lm", "seg_pontuacao", "seg_rotulo", "seg_c0")},
           "por_familia_cobertura": {f: "%d/%d" % (sum(r["cobertura"] for r in regs if r["celula"] == f), sum(1 for r in regs if r["celula"] == f)) for f in sorted({r["celula"] for r in regs})}}
    return out, cob


def cmd_analisar(a):
    R = {"fase": a.fase, "tabelas": {}, "cobertura": {}, "comparacoes": {}, "gates": {}}
    parts = ["val_in", "val_in_lacuna", "dev_ood", "dev_ood_lacuna"] if a.fase == "val" else ["teste", "teste_lacuna"]
    regs = {}
    for p in parts:
        f = os.path.join(BASE, "aval", p + ".json")
        if os.path.exists(f):
            regs[p] = json.load(open(f))["registros"]
            R["tabelas"][p], R["cobertura"][p] = tabela(regs[p])
    comps = [("P-s{s}", "C2-s{s}"), ("P-s{s}", "C0"), ("P-s{s}", "D-s{s}"), ("P-s{s}", "centro"), ("P-s{s}", "uniforme"),
             ("P-s{s}", "P-s{s}-sem_ex"), ("D-s{s}", "C0"), ("C2-s{s}", "C0"), ("D-s{s}", "D-s{s}-sem_ex"), ("P-s{s}", "expr-s{s}")]
    for p, rg in regs.items():
        for s in (1, 2):
            for x, y in comps:
                x2, y2 = x.format(s=s), y.format(s=s)
                R["comparacoes"]["%s|%s−%s" % (p, x2, y2)] = _boot(rg, x2, y2)
    if a.fase == "val" and "val_in" in regs:
        g2 = {s: R["comparacoes"]["val_in|P-s%d−C2-s%d" % (s, s)] for s in (1, 2)}
        R["gates"]["G2"] = {s: (v["ic95"][0] >= -5.0) for s, v in g2.items()}
        R["G2_passa"] = all(R["gates"]["G2"].values())
        json.dump({"G2_passa": R["G2_passa"], "G2": g2}, open(os.path.join(BASE, "analise_val.json"), "w"), indent=1)
    if a.fase == "teste" and "teste" in regs:
        g3 = {}
        for s in (1, 2):
            c0 = R["comparacoes"]["teste|P-s%d−C0" % s]; d = R["comparacoes"]["teste|P-s%d−D-s%d" % (s, s)]
            ce = R["comparacoes"]["teste|P-s%d−centro" % s]
            g3[s] = c0["ic95"][0] > 0 and d["ic95"][0] > 0 and ce["dif_pp"] >= 5.0 and ce["ic95"][0] > 0
        R["gates"]["G3"] = g3
        if "teste_lacuna" in regs:
            R["gates"]["G4"] = {s: (lambda c: c["dif_pp"] >= 3.0 and c["ic95"][0] > 0)(R["comparacoes"]["teste_lacuna|P-s%d−P-s%d-sem_ex" % (s, s)])
                                for s in (1, 2)}
    json.dump(R, open(os.path.join(BASE, "analise_%s.json" % a.fase), "w") if a.fase == "teste" else open(os.path.join(BASE, "analise_val_completa.json"), "w"),
              indent=1, ensure_ascii=False)
    print(json.dumps({"gates": R["gates"], "cobertura": R["cobertura"]}, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(prog="e20")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("dados_val"); sp.add_parser("dados_teste")
    p = sp.add_parser("treinar"); p.add_argument("--semente", type=int, required=True); p.add_argument("--epocas", type=int, default=6)
    p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--limite", type=int, default=0)
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["val", "teste"], required=True)
    a = ap.parse_args()
    {"dados_val": cmd_dados_val, "dados_teste": cmd_dados_teste, "treinar": cmd_treinar, "avaliar": cmd_avaliar,
     "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

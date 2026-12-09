"""E22 (docs/avaliacao/E22.md): cobertura do fluxo (feixe por buraco), composição das expressões e híbrido gerador+execução,
sem retreino (todos os modelos são os checkpoints congelados do E18, E20 e E21).

  python -m lia_neural.e22_cli dados_dev                     # dev_in, dev_ood (tarefas novas; famílias já descritas)
  python -m lia_neural.e22_cli avaliar --particao P [--parte i --partes n] [--limite k]
  python -m lia_neural.e22_cli analisar --fase dev|teste
  python -m lia_neural.e22_cli congelar                      # escolhas (λ, m, μ) + hashes; exige C1
  python -m lia_neural.e22_cli dados_teste                   # só com congelamento íntegro e C1: teste_in, teste_ood (forma nova)
"""
import argparse, glob, hashlib, json, os, random, resource, time

BASE = os.environ.get("LIA_E22_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e22")
E18 = os.path.expanduser("~/.lia/modelo-proprio/e18")
E20 = os.path.expanduser("~/.lia/modelo-proprio/e20")
E21 = os.path.expanduser("~/.lia/modelo-proprio/e21")
DADOS18 = os.path.join(E18, "dados-v1")
DADOS = os.path.join(BASE, "dados")
CKPT18 = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
N_DEV_IN, N_DEV_OOD, N_TESTE_IN, N_TESTE_OOD = 15, 8, 15, 36
SEM_DEV, SEM_TESTE = 22001, 22003
LAMBDAS = (0.0, 2.0, 8.0)
MS = (4, 8)
MUS = (0.0, 1.0)
R_RODADAS = 2
C1_MIN = 0.70
C2_MARGEM, C3_GANHO, C4_MARGEM, GC_MIN = -5.0, 5.0, -5.0, 0.30
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODIGO = ["lia_neural/e22_tarefas.py", "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py", "lia_neural/e22_cli.py",
          "../testes/modelo_proprio/teste_e22.py", "../docs/avaliacao/E22_resource_budget.md"]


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


def _vistos():
    v = set()
    for d in (DADOS18, os.path.join(E20, "dados"), os.path.join(E21, "dados"), DADOS):
        for p in glob.glob(os.path.join(d, "*.jsonl")):
            v |= {" ".join(t["tokens"]) for t in ler(p)}
    return v


def _gerar(r, f, forma, n, vistos, nome, max_tent=None):
    from . import e22_tarefas as F
    ts, tent = [], 0
    max_tent = max_tent or n * 3000
    while len(ts) < n and tent < max_tent:
        tent += 1
        t, m = F.criar(r, f, forma, r.choice([0, 1]), vistos)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["familia_e22"] = F.nome(f, forma); t["forma"] = forma
            ts.append(t)
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(f, forma), len(ts), n))
    return ts, tent


def cmd_dados_dev(a):
    from . import e22_tarefas as F
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    man = {"particoes": {}, "familias": {}}
    for nome, fams, n in (("dev_in", F.FAM_DEV_IN, N_DEV_IN), ("dev_ood", F.FAM_DEV_OOD, N_DEV_OOD)):
        ts = []
        for f in fams:
            x, tent = _gerar(r, f, "normal", n, vistos, nome)
            man["familias"][F.nome(f)] = {"tarefas": len(x), "tentativas": tent}
            ts += x
        man["particoes"][nome] = _gravar(nome, ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps(man["particoes"], indent=1))


def _congelamento_ok():
    cg = os.path.join(BASE, "congelado.json")
    if not os.path.exists(cg):
        return "falta congelamento"
    c = json.load(open(cg))
    if not c.get("C1_passa"):
        return "C1 não passou: o teste não é gerado (E22.md §6)"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e22_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    man = {"particoes": {}, "familias": {}}
    ts = []
    for f in F.FAM_TESTE_IN:
        x, tent = _gerar(r, f, "normal", N_TESTE_IN, vistos, "teste_in")
        man["familias"]["teste_in|" + F.nome(f)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["teste_in"] = _gravar("teste_in", ts)
    ts = []
    for f, forma in F.FAM_TESTE_OOD:
        x, tent = _gerar(r, f, forma, N_TESTE_OOD, vistos, "teste_ood")
        man["familias"]["teste_ood|" + F.nome(f, forma)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["teste_ood"] = _gravar("teste_ood", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps(man["particoes"], indent=1))


# ------------------------------------------------------------------ sistemas
def _carregar(congelado=None):
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q
    gens = {s: Rk._modelo(CKPT18[s]) for s in (1, 2)}

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m

    def net(p):
        m = Q.ExprNet(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    mods = {
        "gens": gens,
        "e20p": {s: pecas(os.path.join(E20, "pecas-s%d" % s, "modelo.pt")) for s in (1, 2)},
        "divp": {s: pecas(os.path.join(E21, "divp-s%d" % s, "modelo.pt")) for s in (1, 2)},
        "nets": {s: net(os.path.join(E21, "expr-e18-s%d" % s, "modelo.pt")) for s in (1, 2)},
        "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
        "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(E21, "cont.json")))["N0"], lam=0.0)),
    }
    return mods


def avaliar_tarefa(t, mods, cg=None):
    """cg: escolhas congeladas (teste) ou None (dev: grade inteira)"""
    from . import e20_busca as S20, e20_tarefas as E, e21_buracos as H, e22_busca as B, e22_fluxo as F
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["familia_e22"], "forma": t.get("forma", "normal"),
           "sistemas": {}, "fixo": {}, "diag_ref": {}}
    fl = F.Fluxo(mods["gens"][1], t)
    ex = B.Executor(t)
    pont = B.Pontuadores(fl)
    ch_ref = E.esboco_de_tokens(t["tokens"])
    t1 = time.time()
    reg["cob"] = F.cobertura(fl, "cands")
    reg["cob_f1"] = F.cobertura(fl, "f1")
    f = fl.de(ch_ref) if ch_ref is not None else None
    if f is not None:                       # posição da referência em F2 (curva de cobertura por largura do feixe)
        ref = H.buracos(f["sk"], t["tokens"])
        reg["pos_ref"] = [f["cands"][i].index(e) if e in f["cands"][i] else None for i, e in enumerate(ref)]
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e22-ordem", t["id"]))
    lams = LAMBDAS if cg is None else [cg["lambda"]]
    ms = MS if cg is None else [cg["m"]]
    mus = MUS if cg is None else [cg["mu"]]
    mx = MS if cg is None else [cg["m_expr"]]
    lam_n = LAMBDAS if cg is None else [cg["lambda_n"]]
    m_n = MS if cg is None else [cg["m_n"]]

    def rodar(nome, fn, onde="sistemas"):
        t2 = time.time()
        x = fn()
        x["seg"] = round(time.time() - t2, 2)
        reg[onde][nome] = x

    for s in (1, 2):
        g, net = mods["gens"][s], mods["nets"][s]
        ordem, base = B.ordem_esbocos(t, ("pecas", mods["e20p"][s]), rr)
        ordem1, base1 = B.ordem_esbocos(t, ("pecas", mods["divp"][s]), rr)
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, pont, ordem, base, "gen", g, semente="A0-s%d" % s))
        rodar("A0F1-s%d" % s, lambda: B.estatica(fl, ex, pont, ordem, base, "gen", g, lista="f1", semente="A0F1-s%d" % s))
        rodar("A1-s%d" % s, lambda: B.estatica(fl, ex, pont, ordem1, base1, "gen", g, semente="A1-s%d" % s))
        if cg is None:
            rodar("A0S1-s%d" % s, lambda: B.estatica(fl, ex, pont, ordem, base, "gen", g, S=1, semente="A0S1-s%d" % s))
        for lam in lams:
            for m in ms:
                for mu in mus:
                    if lam == 0 and mu:
                        continue
                    nome = "H-s%d-l%g-m%d%s" % (s, lam, m, "-mu%g" % mu if mu else "")
                    rodar(nome, lambda: B.iterativa(fl, ex, pont, ordem, base, ("gen", g), lam, m, R_RODADAS, mu=mu, net=net,
                                                    semente=nome))
        for m in mx:
            nome = "X-s%d-m%d" % (s, m)
            rodar(nome, lambda: B.iterativa(fl, ex, pont, ordem, base, ("expr0", net), 0.0, m, R_RODADAS, modo="expr", net=net,
                                            semente=nome))

        for m in ms:
            nome = "XG-s%d-m%d" % (s, m)
            rodar(nome, lambda: B.iterativa(fl, ex, pont, ordem, base, ("gen", g), 0.0, m, R_RODADAS, modo="expr", net=net, semente=nome))
        # esqueleto fornecido (esboço da referência; sem escolha estrutural)
        if ch_ref is not None and fl.de(ch_ref) is not None:
            rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, pont, ordem, base, "gen", g, fixo=ch_ref, semente="fA0-s%d" % s), "fixo")
            for m in mx:
                rodar("X-s%d-m%d" % (s, m), lambda: B.iterativa(fl, ex, pont, ordem, base, ("expr0", net), 0.0, m, R_RODADAS, fixo=ch_ref,
                                                               modo="expr", net=net, semente="fX-s%d" % s), "fixo")

            for m in ms:
                rodar("XG-s%d-m%d" % (s, m), lambda: B.iterativa(fl, ex, pont, ordem, base, ("gen", g), 0.0, m, R_RODADAS, fixo=ch_ref,
                                                                modo="expr", net=net, semente="fXG-s%d" % s), "fixo")
            for lam in lams:
                for m in ms:
                    nome = "H-s%d-l%g-m%d" % (s, lam, m)
                    rodar(nome, lambda: B.iterativa(fl, ex, pont, ordem, base, ("gen", g), lam, m, R_RODADAS, fixo=ch_ref, semente="f" + nome),
                          "fixo")
            t2 = time.time()
            reg["diag_ref"]["gen-s%d" % s] = B.diag_ref(fl, ex, pont, "gen", g)
            reg["diag_ref"]["expr-s%d" % s] = B.diag_ref(fl, ex, pont, "expr", net)
            reg["diag_ref"]["seg-s%d" % s] = round(time.time() - t2, 2)
    # contagem (N0: NB do E18 + contagem por papel) — estática e com sondagens
    ordem_n, base_n = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    rodar("N0", lambda: B.estatica(fl, ex, pont, ordem_n, base_n, "cont", mods["cont"], semente="N0"))
    for lam in lam_n:
        for m in m_n:
            nome = "NH-l%g-m%d" % (lam, m)
            rodar(nome, lambda: B.iterativa(fl, ex, pont, ordem_n, base_n, ("cont", mods["cont"]), lam, m, R_RODADAS, semente=nome))
    ordem1, base1 = B.ordem_esbocos(t, ("pecas", mods["e20p"][1]), rr)
    rodar("centro", lambda: B.estatica(fl, ex, pont, ordem1, base1, "centro", None, semente="centro"))
    rodar("uniforme", lambda: B.estatica(fl, ex, pont, ordem1, {k: 0.0 for k in base1}, "uniforme", None, semente="uniforme"))
    # C0 (enumeração do E20, sem modelo: 500 programas / 20 s)
    t2 = time.time(); n = 0; ac = None
    for toks, _ch in S20.enumerar_c0(t, 500, 20.0):
        n += 1
        if S20.passa_visiveis(t, toks):
            ac = (n, toks)
            break
    ok = bool(ac) and B.correto(t, ac[1])
    reg["sistemas"]["C0"] = {"b%d" % o: {"aceitou": bool(ac and ac[0] <= o), "sucesso": bool(ac and ac[0] <= o and ok),
                                         "execucoes": ac[0] if ac and ac[0] <= o else min(n, o)} for o in B.ORCAMENTOS}
    reg["sistemas"]["C0"]["seg"] = round(time.time() - t2, 2)
    reg["sistemas"]["C0"]["top1"] = None
    reg["seg_total"] = round(time.time() - t0, 2)
    reg["n_esbocos_materializados"] = sum(1 for v in fl.esb.values() if v is not None)
    return reg


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    suf = "" if a.partes == 1 else ".parte%d" % a.parte
    dst = os.path.join(BASE, "aval", a.particao + suf + (".smoke%d" % a.limite if a.limite else "") + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    teste = a.particao.startswith("teste")
    cg = None
    if teste:
        if not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
            raise SystemExit("recusado: teste não gerado")
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
        cg = json.load(open(os.path.join(BASE, "congelado.json")))["escolhas"]
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar()
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        if "familia_e22" not in t:
            t["familia_e22"] = t.get("familia_e21", t.get("celula"))
        regs.append(avaliar_tarefa(t, mods, cg))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "escolhas": cg, "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise
def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def _boot_itens(itens, n=10000, semente=0):
    por = {}
    for f, d in itens:
        por.setdefault(f, []).append(d)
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
    return {"dif_pp": round(100.0 * sum(sum(v) for v in por.values()) / N, 1),
            "ic95": [round(am[int(0.025 * n)], 1), round(am[int(0.975 * n) - 1], 1)], "n": N}


def _suc(r, s, onde="sistemas", k="b300"):
    return float(r[onde][s][k]["sucesso"])


def comparar(regs, a, b, onde="sistemas", k="b300"):
    it = [(r["celula"], _suc(r, a, onde, k) - _suc(r, b, onde, k)) for r in regs if a in r[onde] and b in r[onde]]
    return _boot_itens(it)


def _falhas(regs, s, onde="sistemas", k="b300"):
    """decomposição: sucesso | falso aceite | presente e não achado | ausente do fluxo (cob_eq falso, sem aceite)"""
    out = {"sucesso": 0, "falso_aceite": 0, "presente_nao_achado": 0, "ausente": 0}
    for r in regs:
        x = r[onde].get(s)
        if x is None:
            continue
        if x[k]["sucesso"]:
            out["sucesso"] += 1
        elif x[k]["aceitou"]:
            out["falso_aceite"] += 1
        elif r["cob"]["cob_eq"]:
            out["presente_nao_achado"] += 1
        else:
            out["ausente"] += 1
    return out


def tabela(regs, onde="sistemas"):
    out = {}
    for s in sorted({s for r in regs for s in r[onde]}):
        x = {"sucesso@%d" % o: sum(r[onde][s]["b%d" % o]["sucesso"] for r in regs if s in r[onde]) for o in (10, 50, 100, 300)}
        x["falhas@300"] = _falhas(regs, s, onde)
        x["exec_medio@300"] = round(sum(r[onde][s]["b300"]["execucoes"] for r in regs if s in r[onde]) / len(regs), 1)
        if s != "C0":
            x["top1_estrut"] = sum(1 for r in regs if s in r[onde] and r[onde][s]["top1"] == r["cob"].get("esboco_ref"))
        x["seg_medio"] = round(sum(r[onde][s]["seg"] for r in regs if s in r[onde]) / len(regs), 2)
        x["por_familia@300"] = {f: "%d/%d" % (sum(r[onde][s]["b300"]["sucesso"] for r in regs if r["celula"] == f and s in r[onde]),
                                              sum(1 for r in regs if r["celula"] == f)) for f in sorted({r["celula"] for r in regs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    n = len(regs)
    fam = {}
    for r in regs:
        x = fam.setdefault(r["celula"], [0, 0, 0, 0])
        x[0] += 1; x[1] += r["cob"]["cob_eq"]; x[2] += r["cob"]["cob_exata"]; x[3] += r["cob_f1"]["cob_eq"]
    curva = {}
    for k in (8, 16, 32, 64, 128, 256):
        curva[k] = sum(1 for r in regs if r.get("pos_ref") and all(p is not None and p < k for p in r["pos_ref"]))
    return {"n": n, "cob_eq_F2": sum(r["cob"]["cob_eq"] for r in regs), "cob_exata_F2": sum(r["cob"]["cob_exata"] for r in regs),
            "cob_eq_F1": sum(r["cob_f1"]["cob_eq"] for r in regs), "cob_exata_F1": sum(r["cob_f1"]["cob_exata"] for r in regs),
            "frac_eq_F2": round(sum(r["cob"]["cob_eq"] for r in regs) / max(1, n), 3),
            "curva_exata_topk_F2": curva,
            "por_familia [n, eq_F2, exata_F2, eq_F1]": fam,
            "seg_medio_total": round(sum(r["seg_total"] for r in regs) / max(1, n), 1),
            "seg_max_total": max((r["seg_total"] for r in regs), default=0)}


def _escolher(regs, prefixos, chave):
    """escolhe a variante com mais sucessos@300 somando as duas sementes; empate: menor λ, menor m, μ = 0"""
    tot = {}
    for r in regs:
        for nome, x in r["sistemas"].items():
            for p in prefixos:
                if nome.startswith(p):
                    tot[chave(nome)] = tot.get(chave(nome), 0) + x["b300"]["sucesso"]
    return tot


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        rin, rood = _ler_aval("dev_in"), _ler_aval("dev_ood")
        if not rin or not rood:
            raise SystemExit("faltam avaliações de dev")
        todos = rin + rood
        R["cobertura"] = {"dev_in": cobertura_tab(rin), "dev_ood": cobertura_tab(rood)}
        R["tabelas"] = {"dev_in": tabela(rin), "dev_ood": tabela(rood)}
        R["fixo"] = {"dev_in": tabela(rin, "fixo"), "dev_ood": tabela(rood, "fixo")}
        R["diag_ref"] = {}
        for p, rg in (("dev_in", rin), ("dev_ood", rood)):
            d = {}
            for k in ("gen-s1", "gen-s2", "expr-s1", "expr-s2"):
                xs = [r["diag_ref"][k] for r in rg if r["diag_ref"].get(k)]
                d[k] = {"buracos_certos": "%d/%d" % (sum(x["buracos_certos"] for x in xs), sum(x["buracos"] for x in xs)),
                        "composto_ok": "%d/%d" % (sum(x["composto_ok"] for x in xs), len(xs))}
            R["diag_ref"][p] = d
        c1 = R["cobertura"]["dev_ood"]["frac_eq_F2"]
        R["C1"] = {"cob_eq_dev_ood": c1, "minimo": C1_MIN, "passa": c1 >= C1_MIN}

        def chave_h(n):
            p = n.split("-")
            return "-".join(p[2:])
        th = {}
        for r in todos:
            for nome, x in r["sistemas"].items():
                if nome.startswith("H-s"):
                    th[chave_h(nome)] = th.get(chave_h(nome), 0) + x["b300"]["sucesso"]
        tx = {}
        for r in todos:
            for nome, x in r["sistemas"].items():
                if nome.startswith("X-s"):
                    k = nome.split("-")[2]
                    tx[k] = tx.get(k, 0) + x["b300"]["sucesso"]
        m_expr = int(max(sorted(tx), key=lambda k: (tx[k], -int(k[1:])))[1:])
        c2 = {s: comparar(todos, "X-s%d-m%d" % (s, m_expr), "A0-s%d" % s) for s in (1, 2)}
        R["C2"] = {"m_expr": m_expr, "X−A0": c2, "margem": C2_MARGEM, "passa": all(v["ic95"][0] >= C2_MARGEM for v in c2.values())}

        def ordk(k):
            lam = float(k.split("-")[0][1:]); m = int(k.split("-")[1][1:]); mu = float(k.split("mu")[1]) if "mu" in k else 0.0
            return lam, m, mu
        validos = {k: v for k, v in th.items() if R["C2"]["passa"] or "mu" not in k}
        melhor = max(sorted(validos), key=lambda k: (validos[k], -ordk(k)[0], -ordk(k)[1], -ordk(k)[2]))
        lam, m, mu = ordk(melhor)
        tn = {}
        for r in todos:
            for nome, x in r["sistemas"].items():
                if nome.startswith("NH-"):
                    tn[nome[3:]] = tn.get(nome[3:], 0) + x["b300"]["sucesso"]
        mn = max(sorted(tn), key=lambda k: (tn[k], -float(k.split("-")[0][1:]), -int(k.split("-")[1][1:])))
        R["escolhas"] = {"lambda": lam, "m": m, "mu": mu, "m_expr": m_expr, "lambda_n": float(mn.split("-")[0][1:]),
                         "m_n": int(mn.split("-")[1][1:]), "totais_H": th, "totais_X": tx, "totais_NH": tn}
        hs = {s: "H-s%d-l%g-m%d%s" % (s, lam, m, "-mu%g" % mu if mu else "") for s in (1, 2)}
        R["comparacoes"] = {}
        for p, rg in (("dev_in", rin), ("dev_ood", rood)):
            for s in (1, 2):
                for x, y in ((hs[s], "A0-s%d" % s), ("A0-s%d" % s, "A0F1-s%d" % s), ("A1-s%d" % s, "A0-s%d" % s),
                             ("X-s%d-m%d" % (s, m_expr), "A0-s%d" % s), ("XG-s%d-m%d" % (s, m), hs[s]), (hs[s], "NH-l%g-m%d" % (R["escolhas"]["lambda_n"], R["escolhas"]["m_n"])),
                             ("A0-s%d" % s, "N0"), (hs[s], "H-s%d-l0-m%d" % (s, m)), ("A0-s%d" % s, "A0S1-s%d" % s)):
                    R["comparacoes"]["%s|%s−%s" % (p, x, y)] = comparar(rg, x, y)
        json.dump({"C1": R["C1"], "C2": R["C2"], "escolhas": R["escolhas"]}, open(os.path.join(BASE, "analise_dev.json"), "w"), indent=1)
        nome = "analise_dev_completa.json"
    else:
        cg = json.load(open(os.path.join(BASE, "congelado.json")))
        e = cg["escolhas"]
        rin, rood = _ler_aval("teste_in"), _ler_aval("teste_ood")
        R["cobertura"] = {"teste_in": cobertura_tab(rin), "teste_ood": cobertura_tab(rood)}
        R["tabelas"] = {"teste_in": tabela(rin), "teste_ood": tabela(rood)}
        R["fixo"] = {"teste_in": tabela(rin, "fixo"), "teste_ood": tabela(rood, "fixo")}
        R["diag_ref"] = {}
        for p, rg in (("teste_in", rin), ("teste_ood", rood)):
            d = {}
            for k in ("gen-s1", "gen-s2", "expr-s1", "expr-s2"):
                xs = [r["diag_ref"][k] for r in rg if r["diag_ref"].get(k)]
                d[k] = {"buracos_certos": "%d/%d" % (sum(x["buracos_certos"] for x in xs), sum(x["buracos"] for x in xs)),
                        "composto_ok": "%d/%d" % (sum(x["composto_ok"] for x in xs), len(xs))}
            R["diag_ref"][p] = d
        hs = {s: "H-s%d-l%g-m%d%s" % (s, e["lambda"], e["m"], "-mu%g" % e["mu"] if e["mu"] else "") for s in (1, 2)}
        c3 = {s: comparar(rood, hs[s], "A0-s%d" % s) for s in (1, 2)}
        c4 = {s: comparar(rin, hs[s], "A0-s%d" % s) for s in (1, 2)}
        cob_ood = R["cobertura"]["teste_ood"]["frac_eq_F2"]
        R["GC"] = {"cob_eq_teste_ood": cob_ood, "minimo": GC_MIN, "limitado_por_cobertura": cob_ood < GC_MIN}
        R["C3"] = {"H−A0": c3, "passa": all(v["dif_pp"] >= C3_GANHO and v["ic95"][0] > 0 for v in c3.values())}
        R["C4"] = {"H−A0": c4, "passa": all(v["ic95"][0] >= C4_MARGEM for v in c4.values())}
        R["comparacoes"] = {}
        for p, rg in (("teste_in", rin), ("teste_ood", rood)):
            for s in (1, 2):
                for x, y in ((hs[s], "A0-s%d" % s), ("A0-s%d" % s, "A0F1-s%d" % s), ("A1-s%d" % s, "A0-s%d" % s),
                             ("X-s%d-m%d" % (s, e["m_expr"]), "A0-s%d" % s), ("XG-s%d-m%d" % (s, e["m"]), hs[s]), (hs[s], "NH-l%g-m%d" % (e["lambda_n"], e["m_n"])),
                             ("A0-s%d" % s, "N0"), (hs[s], "centro"), (hs[s], "C0")):
                    R["comparacoes"]["%s|%s−%s" % (p, x, y)] = comparar(rg, x, y)
        ordem = [("C3", R["C3"]["passa"]), ("C4", R["C4"]["passa"])]
        R["primeiro_reprovado"] = next((g for g, ok in ordem if not ok), None)
        nome = "analise_teste.json"
    json.dump(R, open(os.path.join(BASE, nome), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: R[k] for k in R if k in ("C1", "C2", "C3", "C4", "GC", "escolhas", "cobertura", "primeiro_reprovado")},
                     indent=1, ensure_ascii=False)[:6000])


def cmd_congelar(a):
    av = json.load(open(os.path.join(BASE, "analise_dev.json")))
    dst = os.path.join(BASE, "congelado.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: congelamento existe")
    if not av["C1"]["passa"]:
        raise SystemExit("recusado: C1 não passou (cobertura do dev_ood %.3f < %.2f); o teste não é gerado" % (av["C1"]["cob_eq_dev_ood"], C1_MIN))
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2]] + \
        [os.path.join(E20, "pecas-s%d" % s, "modelo.pt") for s in (1, 2)] + [os.path.join(E21, "divp-s%d" % s, "modelo.pt") for s in (1, 2)] + \
        [os.path.join(E21, "expr-e18-s%d" % s, "modelo.pt") for s in (1, 2)] + [os.path.join(E21, "cont.json")] + \
        [os.path.join(DADOS, "dev_in.jsonl"), os.path.join(DADOS, "dev_ood.jsonl"), os.path.join(BASE, "analise_dev.json")]
    e = {k: v for k, v in av["escolhas"].items() if not k.startswith("totais")}
    json.dump({"C1_passa": True, "escolhas": e, "C2": av["C2"]["passa"], "hashes": {p: _sha(p) for p in arqs}}, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps(e, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke/desenvolvimento: avaliar tarefas de outro arquivo (ex.: val do E21)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    {"dados_dev": cmd_dados_dev, "dados_teste": cmd_dados_teste, "congelar": cmd_congelar, "avaliar": cmd_avaliar,
     "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

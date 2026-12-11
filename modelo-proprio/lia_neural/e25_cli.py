"""E25 (docs/avaliacao/E25.md): normalização segura (deduplicação) e auto-treino verificado (RFT) contra controle SFT,
em braços separados, com gates comportamentais.

  python -m lia_neural.e25_cli dados_pool                                   # pool (RFT/SFT) e pool_val
  python -m lia_neural.e25_cli amostrar --gerador e24|r1 --semente S --conjunto pool|pool_val [--parte i --partes n]
  python -m lia_neural.e25_cli treinar --braco R|S --rodada 1|2 --semente S
  python -m lia_neural.e25_cli rodada2                                      # critério pré-registrado no pool_val
  python -m lia_neural.e25_cli dados_dev                                    # dev_in, dev_ood (guarda_acum, upd_chamada)
  python -m lia_neural.e25_cli avaliar --particao P [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e25_cli analisar --fase dev|teste
  python -m lia_neural.e25_cli congelar                                     # exige C2
  python -m lia_neural.e25_cli dados_teste                                  # só com congelamento íntegro
"""
import argparse, glob, hashlib, json, os, random, resource, time

from . import e24_cli as C24

BASE = os.environ.get("LIA_E25_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e25")
DADOS = os.path.join(BASE, "dados")
AMOSTRAS = os.path.join(BASE, "amostras")
HOME = C24.HOME
E24 = os.path.join(HOME, "e24")
CKPT18, GEN24, DADOS18 = C24.CKPT18, C24.GEN24, C24.DADOS18
N_POOL_FAM, N_POOL_VAL_FAM, N_DEV_IN, N_TESTE_IN, N_TESTE_OOD = 50, 6, 10, 10, 36
SEM_POOL, SEM_DEV, SEM_TESTE = 25000, 25001, 25003
MINUTOS = 30
LAMBDA_H, M_H, R_H = C24.LAMBDA_H, C24.M_H, C24.R_H
C1_DIF, C2_DIF, C3_GANHO, C4_MARGEM, RODADA2_GANHO = 2.0, 3.0, 5.0, -5.0, 0.03
GERS = ("E24", "R", "S")
REPO = C24.REPO
CODIGO = ["lia_neural/e25_tarefas.py", "lia_neural/e25_norm.py", "lia_neural/e25_rft.py", "lia_neural/e25_fluxo.py",
          "lia_neural/e25_cli.py", "lia_neural/e24_tarefas.py", "lia_neural/e24_gramatica.py", "lia_neural/e24_fluxo.py",
          "lia_neural/e24_treino.py", "lia_neural/e24_cli.py", "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py",
          "../testes/modelo_proprio/teste_e25.py", "../docs/avaliacao/E25_resource_budget.md"]

ler, _sha, wilson, comparar = C24.ler, C24._sha, C24.wilson, C24.comparar


def ger_path(braco, rodada, s):
    return os.path.join(BASE, "%s%d-s%d" % (braco, rodada, s), "modelo.pt")


def rodada_final():
    p = os.path.join(BASE, "rodada2.json")
    if not os.path.exists(p):
        return None
    return 2 if json.load(open(p))["passa"] else 1


def gerador(nome, s):
    if nome == "E24":
        return GEN24[s]
    rf = rodada_final()
    if rf is None:
        raise SystemExit("recusado: critério da rodada 2 não calculado")
    return ger_path(nome, rf, s)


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


def _anteriores():
    return C24._anteriores(True) + sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))


def _vistos():
    return {" ".join(t["tokens"]) for p in _anteriores() for t in ler(p)}


def _novidade(ts, excluir=()):
    from . import e25_tarefas as F
    sigs = {}
    for t in ts:
        sigs.setdefault(t["familia_e25"], set()).add(F.assinatura(t["tokens"]))
    cont = {f: 0 for f in sigs}
    for p in _anteriores():
        if os.path.basename(p) in excluir:
            continue
        for t in ler(p):
            s = F.assinatura(t["tokens"])
            for f, ss in sigs.items():
                if s in ss:
                    cont[f] += 1
    return cont


def _gerar(r, f, formas, n, vistos, nome, pm, pm_ret):
    from . import e25_tarefas as F
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = F.criar(r, f, formas, r.choice([0, 1]), vistos, pm, pm_ret)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["familia_e25"] = F.nome(f, formas); t["formas"] = list(formas)
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(f, formas), len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot}


def cmd_dados_pool(a):
    from . import e25_tarefas as F
    r = random.Random(SEM_POOL)
    vistos = _vistos()
    pm, pm_ret = C24._pm()
    man = {"particoes": {}, "familias": {}}
    po, va = [], []
    for f, formas in F.FAM_POOL:
        x, info = _gerar(r, f, formas, N_POOL_FAM + N_POOL_VAL_FAM, vistos, "pool", pm, pm_ret)
        for t in x[N_POOL_FAM:]:
            t["particao"] = "pool_val"
        po += x[:N_POOL_FAM]; va += x[N_POOL_FAM:]
        man["familias"][F.nome(f, formas)] = info
    man["particoes"]["pool"] = _gravar("pool", po)
    man["particoes"]["pool_val"] = _gravar("pool_val", va)
    json.dump(man, open(os.path.join(DADOS, "manifesto_pool.json"), "w"), indent=1)
    print(json.dumps(man["particoes"], indent=1))


# ------------------------------------------------------------------ RFT
def _arq_amostras(ger, s, conj, parte=None):
    base = os.path.join(AMOSTRAS, "%s-s%d-%s" % (ger, s, conj))
    return base + (".parte%d.jsonl" % parte if parte is not None else "")


def ler_amostras(ger, s, conj):
    fs = sorted(glob.glob(_arq_amostras(ger, s, conj) + ".parte*.jsonl"))
    return [x for f in fs for x in ler(f)]


def cmd_amostrar(a):
    import torch
    from . import e19_ranking as Rk, e25_rft as RF
    torch.set_num_threads(a.threads)
    caminho = GEN24[a.semente] if a.gerador == "e24" else ger_path("R", 1, a.semente)
    if not os.path.exists(caminho):
        raise SystemExit("recusado: falta %s" % caminho)
    os.makedirs(AMOSTRAS, exist_ok=True)
    dst = _arq_amostras(a.gerador, a.semente, a.conjunto, a.parte)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    gen = Rk._modelo(caminho)
    ts = ler(os.path.join(DADOS, a.conjunto + ".jsonl"))[a.parte::a.partes]
    t0 = time.time()
    with open(dst + ".tmp", "w") as f:
        for i, t in enumerate(ts):
            x = RF.amostrar(gen, t, semente=a.semente)
            x["familia_e25"] = t["familia_e25"]
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
            if (i + 1) % 25 == 0:
                print("%d/%d %.0fs rss %d MB" % (i + 1, len(ts), time.time() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    os.rename(dst + ".tmp", dst)
    os.chmod(dst, 0o444)
    print(json.dumps({"arquivo": dst, "tarefas": len(ts), "segundos": round(time.time() - t0, 1)}))


def _pares(braco, ger_amostra, s):
    """pares (tarefa, alvo) do braço a partir das amostras do pool do gerador `ger_amostra` (semente s)"""
    from . import e25_rft as RF
    ts = {t["id"]: t for t in ler(os.path.join(DADOS, "pool.jsonl"))}
    am = ler_amostras(ger_amostra, s, "pool")
    if len(am) != len(ts):
        raise SystemExit("recusado: amostras incompletas (%d/%d)" % (len(am), len(ts)))
    out = []
    for x in am:
        t = ts[x["id"]]
        alvos = RF.alvos_r(t, x)
        out += [(t, al) for al in alvos] if braco == "R" else [(t, t["tokens"])] * len(alvos)
    return out


def cmd_treinar(a):
    from . import e18_modelo as M, e18_contrato as K, e24_treino as Tr, e25_rft as RF
    saida = os.path.dirname(ger_path(a.braco, a.rodada, a.semente))
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    if a.rodada == 1:
        inicial, amostra = GEN24[a.semente], "e24"
    else:
        if rodada_final() != 2:
            raise SystemExit("recusado: critério da rodada 2 não passou (ou não calculado)")
        inicial, amostra = ger_path(a.braco, 1, a.semente), "r1"
    pares = _pares(a.braco, amostra, a.semente)
    base = ler(os.path.join(DADOS18, "treino.jsonl")) + ler(os.path.join(E24, "dados", "treino_novo.jsonl"))
    ex_tr = M.exemplos_treino(base, a.semente) + RF.exemplos(pares, a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS18, "val_id.jsonl"))],
            "pool_val_ref": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "pool_val.jsonl"))]}
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"braco": a.braco, "rodada": a.rodada, "semente": a.semente, "pid": os.getpid(), "inicial": inicial,
                  "exemplos_base": len(ex_tr) - len(pares), "exemplos_pool": len(pares), "tarefas_pool": len({t["id"] for t, _ in pares})}))
    meta = Tr.continuar(saida, inicial, ex_tr, vals, semente=a.semente, minutos=a.minutos, threads=a.threads, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


def cmd_rodada2(a):
    """critério pré-registrado: rendimento por buraco no pool_val de R1 ≥ E24 + 3 pp nas duas sementes"""
    from . import e25_rft as RF
    dst = os.path.join(BASE, "rodada2.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    res = {}
    for s in (1, 2):
        e, r = ler_amostras("e24", s, "pool_val"), ler_amostras("r1", s, "pool_val")
        if not e or not r or len(e) != len(r):
            raise SystemExit("recusado: faltam amostras do pool_val (s%d)" % s)
        res[s] = {"e24": RF.rendimento(e), "r1": RF.rendimento(r)}
        res[s]["ganho"] = round(res[s]["r1"]["frac_buracos"] - res[s]["e24"]["frac_buracos"], 4)
    passa = all(res[s]["ganho"] >= RODADA2_GANHO for s in (1, 2))
    json.dump({"por_semente": res, "minimo": RODADA2_GANHO, "passa": passa}, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({"por_semente": res, "passa": passa}, indent=1))


# ------------------------------------------------------------------ dev / teste
def cmd_dados_dev(a):
    from . import e25_tarefas as F
    for g in ("R", "S"):
        for s in (1, 2):
            if not os.path.exists(gerador(g, s)):
                raise SystemExit("recusado: gerador %s s%d final não treinado" % (g, s))
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    pm, pm_ret = C24._pm()
    man = {"particoes": {}, "familias": {}}
    ts = []
    for f, formas in F.FAM_DEV_IN:
        x, info = _gerar(r, f, formas, N_DEV_IN, vistos, "dev_in", pm, pm_ret)
        man["familias"]["dev_in|" + F.nome(f, formas)] = info
        ts += x
    man["particoes"]["dev_in"] = _gravar("dev_in", ts)
    ts = []
    for (f, formas), n in F.FAM_DEV_OOD:
        x, info = _gerar(r, f, formas, n, vistos, "dev_ood", pm, pm_ret)
        man["familias"]["dev_ood|" + F.nome(f, formas)] = info
        ts += x
    man["novidade_dev_ood"] = _novidade(ts, excluir=("dev_ood.jsonl",))
    man["particoes"]["dev_ood"] = _gravar("dev_ood", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "novidade_dev_ood")}, indent=1))


def _congelamento_ok():
    cg = os.path.join(BASE, "congelado.json")
    if not os.path.exists(cg):
        return "falta congelamento"
    c = json.load(open(cg))
    if not c.get("C2_passa"):
        return "C2 não passou: o holdout não é gerado (E25.md §5)"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e25_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    pm, pm_ret = C24._pm()
    man = {"particoes": {}, "familias": {}}
    ts = []
    for f, formas in F.FAM_TESTE_IN:
        x, info = _gerar(r, f, formas, N_TESTE_IN, vistos, "teste_in", pm, pm_ret)
        man["familias"]["teste_in|" + F.nome(f, formas)] = info
        ts += x
    man["particoes"]["teste_in"] = _gravar("teste_in", ts)
    ts = []
    for f, formas in F.FAM_TESTE_OOD:
        x, info = _gerar(r, f, formas, N_TESTE_OOD, vistos, "teste_ood", pm, pm_ret)
        man["familias"]["teste_ood|" + F.nome(f, formas)] = info
        ts += x
    man["novidade_teste_ood"] = _novidade(ts, excluir=("teste_ood.jsonl",))
    man["particoes"]["teste_ood"] = _gravar("teste_ood", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "novidade_teste_ood")}, indent=1))


def _carregar():
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    return {"gens": {s: Rk._modelo(CKPT18[s]) for s in (1, 2)},
            "G": {g: {s: Rk._modelo(gerador(g, s)) for s in (1, 2)} for g in GERS},
            "divp": {s: pecas(os.path.join(C24.E21, "divp-s%d" % s, "modelo.pt")) for s in (1, 2)},
            "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
            "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(C24.E21, "cont.json")))["N0"], lam=0.0))}


def avaliar_tarefa(t, mods, cg=None):
    """cg: escolha congelada (holdout) ou None (dev). Sistemas por semente s: A0 (E18, F2, estática); para G em E24/R/S:
    SH4-G (F4 de G, híbrida do E22/E24) e SH4n-G (F4n); S4-E24 (estática, continuidade com o E24). Uma vez: centro, N0, C0."""
    from . import e20_busca as S20, e20_tarefas as E, e22_busca as B, e22_fluxo as F22, e25_fluxo as F
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["familia_e25"], "formas": t.get("formas", []), "sistemas": {}}
    fl = F22.Fluxo(mods["gens"][1], t)
    gers = GERS if cg is None else ("E24", "R")
    fG = {g: F.Fluxo(mods["G"][g][1], t) for g in gers}            # listas montadas com a semente 1 (convenção do E24)
    ex = B.Executor(t)
    p2 = B.Pontuadores(fl)
    ch_ref = E.esboco_de_tokens(t["tokens"])
    t1 = time.time()
    reg["cob"] = F22.cobertura(fl, "cands")                         # F2 do E18 (A0)
    for g in gers:
        reg["cob4_" + g] = F.cobertura_pos(fG[g], "f4")
        reg["cobF2_" + g] = F22.cobertura(fG[g], "cands")
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e25-ordem", t["id"]))
    ords = {s: B.ordem_esbocos(t, ("pecas", mods["divp"][s]), rr) for s in (1, 2)}
    on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    t1 = time.time()
    for g in gers:
        prep = []
        for o in [ords[s][0] for s in (1, 2)] + [on]:
            for ch in B._esbocos(fG[g], o, B.S_ESBOCOS, None):
                if ch not in prep:
                    fG[g].de4(ch); prep.append(ch)
        reg["n_dedup_" + g] = sum(sum(v.get("n_dedup", [0])) for v in fG[g].esb.values() if v is not None)
        reg["n_f4_" + g] = sum(sum(len(x) for x in v.get("f4", [])) for v in fG[g].esb.values() if v is not None)
    reg["seg_f4_prep"] = round(time.time() - t1, 2)
    vis = {(g, l): F.Vista(fG[g], l) for g in gers for l in ("f4", "f4n")}
    pts = {k: B.Pontuadores(v) for k, v in vis.items()}

    def rodar(nome, fn_):
        t2 = time.time()
        x = fn_()
        x["seg"] = round(time.time() - t2, 2)
        reg["sistemas"][nome] = x

    for s in (1, 2):
        g18 = mods["gens"][s]
        o1, b1 = ords[s]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, p2, o1, b1, "gen", g18, semente="A0-s%d" % s))
        for g in gers:
            m = mods["G"][g][s]
            for l, nm in (("f4", "SH4"), ("f4n", "SH4n")):
                if cg is not None and nm != cg["busca"]:
                    continue
                v, p = vis[(g, l)], pts[(g, l)]
                rodar("%s-%s-s%d" % (nm, g, s), lambda: B.iterativa(v, ex, p, o1, b1, ("gen", m), LAMBDA_H, M_H, R_H,
                                                                     semente="%s-%s-s%d" % (nm, g, s)))
        if cg is None:
            v, p, m = vis[("E24", "f4")], pts[("E24", "f4")], mods["G"]["E24"][s]
            rodar("S4-E24-s%d" % s, lambda: B.estatica(v, ex, p, o1, b1, "gen", m, semente="S4-E24-s%d" % s))
    o1, b1 = ords[1]
    v, p = vis[("E24", "f4")], pts[("E24", "f4")]
    rodar("centro", lambda: B.estatica(v, ex, p, o1, b1, "centro", None, semente="centro"))
    rodar("N0", lambda: B.estatica(v, ex, p, on, bn, "cont", mods["cont"], semente="N0"))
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
    cg = None
    if a.particao.startswith("teste"):
        if not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
            raise SystemExit("recusado: holdout não gerado")
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
        cg = json.load(open(os.path.join(BASE, "congelado.json")))["escolhas"]
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar()
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        if "familia_e25" not in t:
            t["familia_e25"] = t.get("familia_e24", t.get("familia_e23", t.get("celula")))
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


def _lista(s):
    for g in GERS:
        if s.endswith("-" + g) or ("-%s-" % g) in s:
            return "cob4_" + g
    return "cob" if s.startswith("A0") else "cob4_E24"


def _falhas(regs, s):
    out = {"sucesso": 0, "falso_aceite": 0, "presente_nao_achado": 0, "ausente": 0}
    for r in regs:
        x = r["sistemas"].get(s)
        if x is None:
            continue
        if x["b300"]["sucesso"]:
            out["sucesso"] += 1
        elif x["b300"]["aceitou"]:
            out["falso_aceite"] += 1
        elif r[_lista(s)]["cob_eq"]:
            out["presente_nao_achado"] += 1
        else:
            out["ausente"] += 1
    return out


def falsos_aceites(regs, s):
    return sum(1 for r in regs if s in r["sistemas"] and r["sistemas"][s]["b300"]["aceitou"] and not r["sistemas"][s]["b300"]["sucesso"])


def encontrabilidade(regs, s):
    lst = _lista(s)
    cob = [r for r in regs if r[lst]["cob_eq"] and s in r["sistemas"]]
    k = sum(r["sistemas"][s]["b300"]["sucesso"] for r in cob)
    return {"achadas": k, "cobertas": len(cob), "frac": round(k / max(1, len(cob)), 3), "ic95": wilson(k, len(cob)),
            "sucesso_fora_da_cobertura": sum(r["sistemas"][s]["b300"]["sucesso"] for r in regs if s in r["sistemas"] and not r[lst]["cob_eq"])}


def tabela(regs):
    out = {}
    for s in sorted({s for r in regs for s in r["sistemas"]}):
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"sucesso@%d" % o: sum(r["sistemas"][s]["b%d" % o]["sucesso"] for r in rs) for o in (10, 50, 100, 300)}
        x["n"] = len(rs)
        x["falhas@300"] = _falhas(regs, s)
        x["encontrabilidade"] = encontrabilidade(regs, s)
        x["exec_medio@300"] = round(sum(r["sistemas"][s]["b300"]["execucoes"] for r in rs) / max(1, len(rs)), 1)
        x["seg_medio"] = round(sum(r["sistemas"][s]["seg"] for r in rs) / max(1, len(rs)), 2)
        x["seg_max"] = max((r["sistemas"][s]["seg"] for r in rs), default=0)
        x["por_familia@300"] = {f: "%d/%d" % (sum(r["sistemas"][s]["b300"]["sucesso"] for r in rs if r["celula"] == f),
                                              sum(1 for r in rs if r["celula"] == f)) for f in sorted({r["celula"] for r in rs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    n = len(regs)
    out = {"n": n, "F2_E18": sum(r["cob"]["cob_eq"] for r in regs)}
    gers = [g for g in GERS if all(("cob4_" + g) in r for r in regs)]
    for g in gers:
        c4 = [r["cob4_" + g] for r in regs]
        k = sum(c["cob_eq"] for c in c4)
        ps = [max(c["pos"]) for c in c4 if c["cob_eq"]]
        orig = [o for c in c4 for o in c["origem"] if o]
        out[g] = {"F2": sum(r["cobF2_" + g]["cob_eq"] for r in regs), "F4": k, "F4_frac": round(k / max(1, n), 3), "F4_ic95": wilson(k, n),
                  "F4_exata": sum(c["cob_exata"] for c in c4),
                  "pior_posicao_mediana": sorted(ps)[len(ps) // 2] if ps else None,
                  "cobertas_top50": sum(1 for p in ps if p < 50), "cobertas_top300": sum(1 for p in ps if p < 300),
                  "origem_buracos": {"modelo": orig.count("modelo"), "gramatica": orig.count("gramatica")},
                  "dedup_retirados": sum(r.get("n_dedup_" + g, 0) for r in regs), "f4_total": sum(r.get("n_f4_" + g, 0) for r in regs),
                  "por_familia": {f: "%d/%d" % (sum(r["cob4_" + g]["cob_eq"] for r in regs if r["celula"] == f),
                                                sum(1 for r in regs if r["celula"] == f)) for f in sorted({r["celula"] for r in regs})}}
    out["seg_total_medio"] = round(sum(r["seg_total"] for r in regs) / max(1, n), 1)
    return out


def _sist(regs):
    return sorted({s for r in regs for s in r["sistemas"]})


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        rin, rood = _ler_aval("dev_in"), _ler_aval("dev_ood")
        if not rin or not rood:
            raise SystemExit("faltam avaliações de dev")
        R["cobertura"] = {"dev_in": cobertura_tab(rin), "dev_ood": cobertura_tab(rood)}
        c1 = {s: comparar(rood, "SH4n-E24-s%d" % s, "SH4-E24-s%d" % s) for s in (1, 2)}
        c1_ok = all(v["dif_pp"] >= C1_DIF and v["ic95"][0] > 0 for v in c1.values())
        R["C1"] = {"dif": c1, "minimo_pp": C1_DIF, "passa": c1_ok}
        b = "SH4n" if c1_ok else "SH4"
        c2 = {s: comparar(rood, "%s-R-s%d" % (b, s), "%s-E24-s%d" % (b, s)) for s in (1, 2)}
        fa = {s: {"R": falsos_aceites(rood, "%s-R-s%d" % (b, s)), "E24": falsos_aceites(rood, "%s-E24-s%d" % (b, s))} for s in (1, 2)}
        c2_ok = all(c2[s]["dif_pp"] >= C2_DIF and c2[s]["ic95"][0] > 0 and fa[s]["R"] <= fa[s]["E24"] for s in (1, 2))
        R["C2"] = {"busca": b, "dif": c2, "falsos_aceites": fa, "minimo_pp": C2_DIF, "passa": c2_ok,
                   "R_menos_S": {s: comparar(rood, "%s-R-s%d" % (b, s), "%s-S-s%d" % (b, s)) for s in (1, 2)},
                   "S_menos_E24": {s: comparar(rood, "%s-S-s%d" % (b, s), "%s-E24-s%d" % (b, s)) for s in (1, 2)}}
        R["escolhas"] = {"busca": b, "gerador": "R", "rodada": rodada_final()}
        R["tabelas"] = {"dev_in": tabela(rin), "dev_ood": tabela(rood)}
        R["comparacoes"] = {}
        for p, rg in (("dev_in", rin), ("dev_ood", rood)):
            for s in (1, 2):
                for u in ["%s-%s-s%d" % (x, g, s) for x in ("SH4", "SH4n") for g in GERS] + ["S4-E24-s%d" % s]:
                    for v in ("A0-s%d" % s, "centro", "N0", "C0"):
                        R["comparacoes"]["%s|%s−%s" % (p, u, v)] = comparar(rg, u, v)
        R["primeiro_reprovado"] = None if c2_ok else "C2"
        json.dump({k: R[k] for k in ("C1", "C2", "escolhas", "primeiro_reprovado")}, open(os.path.join(BASE, "analise_dev.json"), "w"),
                  indent=1, ensure_ascii=False)
        nome = "analise_dev_completa.json"
    else:
        cg = json.load(open(os.path.join(BASE, "congelado.json")))["escolhas"]
        x = "%s-R" % cg["busca"]
        rin, rood = _ler_aval("teste_in"), _ler_aval("teste_ood")
        R["cobertura"] = {"teste_in": cobertura_tab(rin), "teste_ood": cobertura_tab(rood)}
        R["tabelas"] = {"teste_in": tabela(rin), "teste_ood": tabela(rood)}
        c3 = {s: comparar(rood, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        c4 = {s: comparar(rin, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        R["C3"] = {"sistema": x, "dif": c3, "passa": all(v["dif_pp"] >= C3_GANHO and v["ic95"][0] > 0 for v in c3.values())}
        R["C4"] = {"sistema": x, "dif": c4, "passa": all(v["ic95"][0] >= C4_MARGEM for v in c4.values())}
        R["comparacoes"] = {"%s|%s−%s" % (p, u, v): comparar(rg, u, v) for p, rg in (("teste_in", rin), ("teste_ood", rood))
                            for s in (1, 2) for u in ("%s-s%d" % (x, s), "%s-E24-s%d" % (cg["busca"], s))
                            for v in ("A0-s%d" % s, "centro", "N0", "C0", "%s-E24-s%d" % (cg["busca"], s)) if u != v}
        R["primeiro_reprovado"] = next((g for g, ok in (("C3", R["C3"]["passa"]), ("C4", R["C4"]["passa"])) if not ok), None)
        nome = "analise_teste.json"
    json.dump(R, open(os.path.join(BASE, nome), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: R[k] for k in R if k in ("C1", "C2", "C3", "C4", "escolhas", "primeiro_reprovado")}, indent=1, ensure_ascii=False)[:8000])


def cmd_congelar(a):
    av = json.load(open(os.path.join(BASE, "analise_dev.json")))
    dst = os.path.join(BASE, "congelado.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: congelamento existe")
    if not av["C2"]["passa"]:
        raise SystemExit("recusado: C2 não passou; o holdout não é gerado")
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2], GEN24[1], GEN24[2]] + \
        [gerador(g, s) for g in ("R", "S") for s in (1, 2)] + \
        [os.path.join(C24.E21, "divp-s%d" % s, "modelo.pt") for s in (1, 2)] + \
        [os.path.join(C24.E21, "cont.json"), os.path.join(DADOS, "dev_in.jsonl"), os.path.join(DADOS, "dev_ood.jsonl"),
         os.path.join(DADOS, "pool.jsonl"), os.path.join(BASE, "rodada2.json"), os.path.join(BASE, "analise_dev.json")]
    json.dump({"C2_passa": True, "escolhas": av["escolhas"], "hashes": {p: _sha(p) for p in arqs}}, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps(av["escolhas"], indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_pool", "dados_dev", "dados_teste", "congelar", "rodada2"):
        sp.add_parser(n)
    p = sp.add_parser("amostrar"); p.add_argument("--gerador", choices=["e24", "r1"], required=True)
    p.add_argument("--semente", type=int, required=True); p.add_argument("--conjunto", choices=["pool", "pool_val"], required=True)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("treinar"); p.add_argument("--braco", choices=["R", "S"], required=True)
    p.add_argument("--rodada", type=int, choices=[1, 2], required=True); p.add_argument("--semente", type=int, required=True)
    p.add_argument("--minutos", type=float, default=MINUTOS); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()

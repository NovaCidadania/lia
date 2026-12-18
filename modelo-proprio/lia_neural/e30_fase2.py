"""E30 fases 2 e 3 (docs/avaliacao/E30.md §4): segundo laço (G2), capacidade do zero (G3), memória (G4), retenção (G5).

Ordem (registrada; cada comando recusa fora de ordem):
  dados2        cur30 / cur_val30 (células de TREINO de segundo laço + trios de mapa) e dev2 (células de DEV); exige o G1 aprovado
  laco          cabeça laço2 da ordenação de esboços (2 sementes), só em dado de treino
  treinar       CE30-s (continua o CE29-s), Z2M-s e Z10M-s (do zero, 2,28 M e ~10,7 M) — mesmos exemplos e mesma ordem por semente
  avaliar dev2  BASE e CE30, só registro (nenhuma escolha de checkpoint, filtro ou passos)
  congelar2     hashes de código, pesos, dados de treino/dev e análise do dev
  dados_teste2  holdout de segundo laço (teste2) e retenção nova (teste_in2), só depois do congelamento
  avaliar teste2 / teste_in2 (BASE, CE29, CE30, Z2M, Z10M)
  analisar2     uma vez
O módulo e30_cli (fase 1, congelado no G1) não é alterado.
"""
import argparse, glob, json, os, random, resource, time

from . import e29_cli as C29
from . import e27_cli as C27
from . import e30_cli as C30

HOME = C29.HOME
BASE = os.environ.get("LIA_E30_F2") or os.path.join(C30.BASE, "f2")
DADOS = os.path.join(BASE, "dados")
SEMENTES = C29.SEMENTES
REPO = C29.REPO
SEM_CUR30, SEM_DEV2, SEM_TESTE2 = 30100, 30002, 30003
N_CUR_CEL, N_VAL_CEL, N_DEV_CEL, N_TESTE_CEL, N_TESTE_IN = 100, 6, 6, 8, 6
N_EX_CUR30, N_EX_CUR29, N_EX_CUR27 = 6930, 3465, 3465
PASSOS_CE30 = 2000
PASSOS_G3 = 15000                      # fixado no adendo §4.5 pela vazão medida (P10M 0,436 passos/s com 4 threads), antes de treinar
BRACOS = ("CE30", "Z2M", "Z10M")
GER_DEV = ("BASE", "CE30")
GER_TESTE = ("BASE", "CE29", "CE30", "Z2M", "Z10M")
GER_COB = ("BASE", "CE29", "CE30")
G2_ABS, G2_GANHO, G3_GANHO, G5_MARGEM = 25.0, 5.0, 5.0, -5.0
CTX_ENTRADA = 348                      # e17_modelo.CTX − 100: a entrada é cortada aqui
CODIGO = ["lia_neural/e30_fase2.py", "lia_neural/e30_tarefas.py", "lia_neural/e30_laco.py", "lia_neural/e30_treino.py",
          "../testes/modelo_proprio/teste_e30_fase2.py", "../docs/avaliacao/E30_resource_budget.md"] + C30.CODIGO
ler, _sha, nm, suc, _boot = C29.ler, C29._sha, C29.nm, C29.suc, C29._boot


def ger_path(g, s):
    if g in ("BASE", "CE29"):
        return C29.ger_path(g, s)
    return os.path.join(BASE, "%s-s%d" % (g, s), "modelo.pt")


def laco_path(k):
    return os.path.join(BASE, "laco-s%d.pt" % k)


def _gravar_json(nome, x):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


def _json(nome):
    p = os.path.join(BASE, nome)
    return json.load(open(p)) if os.path.exists(p) else None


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


def _exige_g1():
    a = C30._json("analise_g1.json")
    if not a or not a["G1"]["passa"]:
        raise SystemExit("recusado: G1 não aprovado")


def _vistos():
    ps = sorted(glob.glob(os.path.join(C30.DADOS, "*.jsonl"))) + sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))
    return C29._vistos() | {" ".join(t["tokens"]) for p in ps for t in ler(p)}


def _gerar5(r, cel, n, vistos, nome):
    from . import e30_tarefas as X
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = X.criar(r, cel, r.choice([0, 1]), vistos)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["grupo"] = t["variante"] = cel[4]
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, X.nome(cel), len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot,
                "abstratas": len({X.C26.abstrata(t["tokens"]) for t in ts})}


def _gerar4(r, cel, n, vistos, nome):
    """trios de mapa (um laço; consumidos no G1 como holdout, agora treino com instâncias novas): gerador do E26"""
    from . import e26_tarefas as F
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = F.criar(r, cel, r.choice([0, 1]), vistos)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["grupo"] = "trio1"; t["variante"] = "-"; t["celula_e30"] = F.nome(cel) + "|l=-"; t["laco"] = "-"
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(cel), len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot, "abstratas": len({F.abstrata(t["tokens"]) for t in ts})}


def _dup(ts, antes):
    return sum(" ".join(t["tokens"]) in antes for t in ts)


# ------------------------------------------------------------------ dados
def cmd_dados2(a):
    from . import e26_tarefas as F, e30_tarefas as X
    _exige_g1()
    if os.path.exists(os.path.join(DADOS, "manifesto2.json")):
        raise SystemExit("recusado: dados2 já gerados")
    X.instalar_esbocos()
    antes = _vistos()
    vistos = set(antes)
    div = X.divisao()
    r = random.Random(SEM_CUR30)
    cur, val, man = [], [], {"divisao": {k: [X.nome(c) for c in v] for k, v in div.items()}, "grupos": {}}
    for c in div["treino"]:
        x, info = _gerar5(r, c, N_CUR_CEL + N_VAL_CEL, vistos, "cur30")
        for t in x[N_CUR_CEL:]:
            t["particao"] = "cur_val30"
        cur += x[:N_CUR_CEL]; val += x[N_CUR_CEL:]; man["grupos"][X.nome(c)] = info
    for c in [c for c in F.CEL_TESTE if c[0] == "mapa"]:
        x, info = _gerar4(r, c, N_CUR_CEL + N_VAL_CEL, vistos, "cur30")
        for t in x[N_CUR_CEL:]:
            t["particao"] = "cur_val30"
        cur += x[:N_CUR_CEL]; val += x[N_CUR_CEL:]; man["grupos"][F.nome(c) + "|l=-"] = info
    rd = random.Random(SEM_DEV2)
    dev = []
    for c in div["dev"]:
        x, info = _gerar5(rd, c, N_DEV_CEL, vistos, "dev2")
        dev += x; man["grupos"]["dev2|" + X.nome(c)] = info
    abs_tr = {F.abstrata(t["tokens"]) for t in cur + val}
    man["abstratas_dev_no_treino"] = sum(F.abstrata(t["tokens"]) in abs_tr for t in dev)
    man["duplicatas_com_anteriores"] = {"cur30": _dup(cur, antes), "cur_val30": _dup(val, antes), "dev2": _dup(dev, antes)}
    man["particoes"] = {"cur30": _gravar("cur30", cur), "cur_val30": _gravar("cur_val30", val), "dev2": _gravar("dev2", dev)}
    json.dump(man, open(os.path.join(DADOS, "manifesto2.json"), "w"), indent=1, ensure_ascii=False)
    os.chmod(os.path.join(DADOS, "manifesto2.json"), 0o444)
    print(json.dumps({k: man[k] for k in ("particoes", "duplicatas_com_anteriores", "abstratas_dev_no_treino")}, indent=1))


def _tarefas_treino():
    """tarefas de TREINO (as mesmas do replay e do currículo 2.0)"""
    ps = [p for p in C29._treino() if "cur_val" not in p] + [os.path.join(DADOS, "cur30.jsonl")]
    return [t for p in ps for t in ler(p)]


def cmd_laco(a):
    import torch
    from . import e30_laco as L, e30_tarefas as X
    torch.set_num_threads(a.threads)
    X.instalar_esbocos()
    p = laco_path(a.semente)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    ts = _tarefas_treino()
    m, meta = L.treinar(ts, 30500 + a.semente)
    meta["fontes"] = {q: _sha(q) for q in [p for p in C29._treino() if "cur_val" not in p] + [os.path.join(DADOS, "cur30.jsonl")]}
    L.salvar(m, p, meta)
    print(json.dumps({k: v for k, v in meta.items() if k != "fontes"}))


def exemplos(s):
    """os exemplos de treino da semente s (iguais nos três braços): replay do E29 + currículo 2.0"""
    from . import e18_modelo as M, e25_rft as RF
    cur30 = ler(os.path.join(DADOS, "cur30.jsonl"))
    cur29 = ler(os.path.join(C30.E29, "dados", "cur29.jsonl"))
    cur27 = ler(os.path.join(C29.E27, "dados", "curriculo.jsonl"))
    pares = C27.pares_curriculo(cur30, 30100 + s, N_EX_CUR30) + C27.pares_curriculo(cur29, 29100 + s, N_EX_CUR29) + \
        C27.pares_curriculo(cur27, 29200 + s, N_EX_CUR27)
    base = ler(os.path.join(C29.DADOS18, "treino.jsonl")) + ler(os.path.join(HOME, "e24", "dados", "treino_novo.jsonl"))
    pool = ler(os.path.join(HOME, "e25", "dados", "pool.jsonl"))
    return M.exemplos_treino(base, s) + RF.exemplos([(t, t["tokens"]) for t in pool], 1000 + s) + RF.exemplos(pares, s), len(pares)


def cmd_treinar(a):
    import torch
    from . import e17_modelo as M17, e18_modelo as M, e18_contrato as K, e29_treino as T29, e30_treino as TZ
    from . import e16_runtime as R
    R.instalar_sigterm()
    if not os.path.exists(os.path.join(DADOS, "manifesto2.json")):
        raise SystemExit("recusado: dados2 não gerados")
    if _json("congelado2.json"):
        raise SystemExit("recusado: já congelado")
    passos = PASSOS_CE30 if a.braco == "CE30" else PASSOS_G3
    if passos is None:
        raise SystemExit("recusado: passos do G3 não fixados")
    saida = os.path.dirname(ger_path(a.braco, a.semente))
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    ex_tr, n_cur = exemplos(a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(C29.DADOS18, "val_id.jsonl"))],
            "cur_val30_ref": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "cur_val30.jsonl"))]}
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def Lg(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    Lg(json.dumps({"braco": a.braco, "semente": a.semente, "pid": os.getpid(), "exemplos": len(ex_tr), "exemplos_curriculo": n_cur,
                   "passos": passos, "threads": a.threads}))
    if a.braco == "CE30":
        meta = T29.continuar(saida, C29.ger_path("CE29", a.semente), ex_tr, vals, semente=30000 + a.semente, passos=passos,
                             threads=a.threads, log=Lg)
    else:
        cfg = TZ.CONFIGS["P2M" if a.braco == "Z2M" else "P10M"]
        meta = TZ.do_zero(saida, cfg, ex_tr, vals, semente=30000 + a.semente, passos=passos, threads=a.threads, log=Lg)
    Lg(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


# ------------------------------------------------------------------ avaliação
def _carregar(geradores):
    from . import e19_ranking as Rk, e30_laco as L
    mods = C27._carregar([])
    mods["G"] = {g: {s: Rk._modelo(ger_path(g, s)) for s in SEMENTES} for g in geradores}
    mods["laco"] = {k: L.carregar(laco_path(k)) for k in (1, 2)}
    return mods


def avaliar_tarefa(t, mods, geradores, cob):
    """como e29_cli.avaliar_tarefa, com os esboços de dois laços instalados e a ordem de esboços com a cabeça laço2
    (divp-k + laço2-k); A0-s, centro, N0 e C0 iguais (N0 usa o NB antigo: empates entre as versões de um/dois laços)"""
    from . import e18_modelo as M, e18_contrato as K, e20_busca as S20, e22_busca as B, e22_fluxo as F22, e25_fluxo as F, \
        e28_busca as Z, e30_laco as L
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t.get("celula_e30") or t["celula"], "variante": t.get("variante"),
           "laco": t.get("laco"), "sistemas": {}, "aceitos": {}, "execucoes_reais": {}}
    ctx0 = M.CTX
    try:
        M.CTX = 10 ** 6
        ids_sem_corte = len(M.codificar(K.contrato_de(t, "parser"), t, None)) - 1
    finally:
        M.CTX = ctx0
    reg["entrada_tokens"] = ids_sem_corte
    reg["entrada_cortada"] = ids_sem_corte > CTX_ENTRADA
    fl = F22.Fluxo(mods["e18"][1], t)
    listas = {"%s-s%d" % (g, s): F.Fluxo(mods["G"][g][s], t) for g in geradores for s in SEMENTES}
    t1 = time.time()
    if cob:
        for k, v in listas.items():
            if k.rsplit("-s", 1)[0] in GER_COB:
                reg["cob4_" + k] = F.cobertura_pos(v, "f4")
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
    ords = {k: L.ordem_esbocos(t, mods["divp"][k], mods["laco"][k], rr) for k in (1, 2)}
    on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    reg["top1_esboco"] = {k: [ords[k][0][0][0], list(ords[k][0][0][1])] for k in (1, 2)}
    t1 = time.time()
    for k, v in listas.items():
        prep = []
        for o in [ords[1][0], ords[2][0], on]:
            for ch in B._esbocos(v, o, B.S_ESBOCOS, None):
                if ch not in prep:
                    v.de4(ch); prep.append(ch)
    reg["seg_f4_prep"] = round(time.time() - t1, 2)
    vis = {k: F.Vista(v, "f4") for k, v in listas.items()}
    pts = {k: B.Pontuadores(v) for k, v in vis.items()}

    def rodar(nome, fn_):
        t2 = time.time()
        x = fn_()
        x["seg"] = round(time.time() - t2, 2)
        reg["sistemas"][nome] = x

    ex0 = B.Executor(t)
    for s in SEMENTES:
        o1, b1 = ords[C29.A[s]]
        g18 = mods["e18"][C29.A[s]]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex0, B.Pontuadores(fl), o1, b1, "gen", g18, semente="A0-s%d" % s))
        for g in geradores:
            k = "%s-s%d" % (g, s)
            ex = B.Executor(t)
            t2 = time.time()
            x, aceitos, _seq = Z.sh4(vis[k], ex, pts[k], o1, b1, ("gen", mods["G"][g][s]), C29.LAMBDA_H, C29.M_H, C29.R_H,
                                     semente="SH4-" + k)
            x["seg"] = round(time.time() - t2, 2)
            ok = [bool(B.correto(t, toks)) for _n, toks in aceitos]
            x["aceitos"] = [[n, o] for (n, _toks), o in zip(aceitos, ok)]
            x["proposto_correto"] = {"b%d" % o: any(o_ for (n, o_) in x["aceitos"] if n <= o) for o in B.ORCAMENTOS}
            reg["sistemas"]["SH4-" + k] = x
            reg["execucoes_reais"]["SH4-" + k] = len(ex.cache)
    o1, b1 = ords[1]
    exc = B.Executor(t)
    rodar("centro", lambda: B.estatica(vis["BASE-s1"], exc, pts["BASE-s1"], o1, b1, "centro", None, semente="centro"))
    exn = B.Executor(t)
    rodar("N0", lambda: B.estatica(vis["BASE-s1"], exn, pts["BASE-s1"], on, bn, "cont", mods["cont"], semente="N0"))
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
    reg["seg_total"] = round(time.time() - t0, 2)
    return reg


def arquivos_congelados():
    return [os.path.join(REPO, c) for c in CODIGO] + [ger_path(g, s) for g in GER_TESTE for s in SEMENTES] + \
        [laco_path(k) for k in (1, 2)] + [os.path.join(DADOS, p + ".jsonl") for p in ("cur30", "cur_val30", "dev2")] + \
        [os.path.join(BASE, "analise_dev2.json"), os.path.join(C30.BASE, "analise_g1.json")]


def _congelamento_ok():
    c = _json("congelado2.json")
    if not c:
        return "falta congelamento"
    for arq, h in c["hashes"].items():
        if not os.path.exists(arq) or _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R, e30_tarefas as X
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    X.instalar_esbocos()
    if a.particao == "dev2":
        ger, cob = GER_DEV, False
    else:
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
        ger, cob = GER_TESTE, a.particao == "teste2"
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    suf = "" if a.partes == 1 else ".parte%d" % a.parte
    dst = os.path.join(BASE, "aval", a.particao + suf + (".smoke%d" % a.limite if a.limite else "") + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    src = os.path.join(DADOS, a.particao + ".jsonl")
    if not os.path.exists(src):
        raise SystemExit("recusado: partição %s não gerada" % a.particao)
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar(ger)
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        regs.append(avaliar_tarefa(dict(t), mods, ger, cob))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "geradores": list(ger),
           "segundos": round(time.time() - t0, 1), "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
           "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def dif_c(regs, ga, gb):
    """ga − gb: agregado = média das 3 sementes por tarefa; bootstrap pareado estratificado por célula"""
    a_, b_ = nm(ga), nm(gb)
    ag = _boot([(r["celula"], sum(suc(r, a_(s)) - suc(r, b_(s)) for s in SEMENTES) / len(SEMENTES)) for r in regs])
    ps = {s: _boot([(r["celula"], suc(r, a_(s)) - suc(r, b_(s))) for r in regs]) for s in SEMENTES}
    return {"agregado": ag, "por_semente": ps}


def taxa(regs, g):
    """sucesso@300 agregado (média das sementes por tarefa) com IC95 bootstrap estratificado por célula"""
    return _boot([(r["celula"], sum(suc(r, nm(g)(s)) for s in SEMENTES) / len(SEMENTES)) for r in regs])


def gates(rt, ri):
    d2 = dif_c(rt, "CE30", "CE29")
    abs2 = taxa(rt, "CE30")
    d3 = dif_c(rt, "Z10M", "Z2M")
    g5 = {}
    for nome, (ga, gb) in {"CE30−CE29": ("CE30", "CE29"), "CE30−BASE": ("CE30", "BASE"), "Z10M−Z2M": ("Z10M", "Z2M")}.items():
        fam = {}
        for c in sorted({r["celula"] for r in ri}):
            rs = [r for r in ri if r["celula"] == c]
            fam[c] = C29.pool(rs, lambda r, s, ga=ga, gb=gb: suc(r, nm(ga)(s)) - suc(r, nm(gb)(s)))
        g5[nome] = {"por_familia": fam, "sem_queda": all(v["ic95"][0] >= G5_MARGEM for v in fam.values())}
    return {"G2": {"CE30_sucesso": abs2, "CE30_menos_CE29": d2,
                   "passa": abs2["dif_pp"] >= G2_ABS and d2["agregado"]["dif_pp"] >= G2_GANHO and d2["agregado"]["ic95"][0] > 0},
            "G3": {"Z10M_menos_Z2M": d3, "passa": d3["agregado"]["dif_pp"] >= G3_GANHO and d3["agregado"]["ic95"][0] > 0},
            "G5": g5}


def cmd_analisar_dev(a):
    rd = _ler_aval("dev2")
    n = len(ler(os.path.join(DADOS, "dev2.jsonl")))
    if not rd or len(rd) != n:
        raise SystemExit("recusado: avaliação do dev incompleta")
    R = {"tabela": C29.tabela(rd), "CE30_menos_BASE": dif_c(rd, "CE30", "BASE"),
         "por_laco": {l: dif_c([r for r in rd if r["laco"] == l], "CE30", "BASE") for l in sorted({r["laco"] for r in rd})},
         "entrada_cortada": sum(r["entrada_cortada"] for r in rd), "entrada_max": max(r["entrada_tokens"] for r in rd)}
    _gravar_json("analise_dev2.json", R)
    print(json.dumps({k: R[k] for k in ("CE30_menos_BASE", "entrada_cortada", "entrada_max")}, indent=1, ensure_ascii=False))


def cmd_congelar2(a):
    if _json("congelado2.json"):
        raise SystemExit("recusado: já congelado")
    arqs = arquivos_congelados()
    falta = [p for p in arqs if not os.path.exists(p)]
    if falta:
        raise SystemExit("recusado: faltam %s" % falta)
    if os.path.exists(os.path.join(DADOS, "teste2.jsonl")):
        raise SystemExit("recusado: holdout já gerado antes do congelamento")
    _gravar_json("congelado2.json", {"hashes": {p: _sha(p) for p in arqs}})
    print("congelado: %d arquivos" % len(arqs))


def cmd_dados_teste2(a):
    from . import e26_tarefas as F, e30_tarefas as X
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    if os.path.exists(os.path.join(DADOS, "manifesto_teste2.json")):
        raise SystemExit("recusado: holdout já gerado")
    X.instalar_esbocos()
    antes = _vistos()
    vistos = set(antes)
    r = random.Random(SEM_TESTE2)
    te, man = [], {"grupos": {}}
    for c in X.divisao()["teste"]:
        x, info = _gerar5(r, c, N_TESTE_CEL, vistos, "teste2")
        te += x; man["grupos"][X.nome(c)] = info
    ti = []
    for f in F.FAM_RET:
        x, info = C29._gerar_in(r, f, N_TESTE_IN, vistos, "teste_in2")
        ti += x; man["grupos"]["in|" + F.nome_familia(*f) if isinstance(f, tuple) else str(f)] = info
    abs_tr = {F.abstrata(t["tokens"]) for p in ("cur30", "cur_val30", "dev2") for t in ler(os.path.join(DADOS, p + ".jsonl"))}
    man["abstratas_teste2_no_treino_ou_dev"] = sum(F.abstrata(t["tokens"]) in abs_tr for t in te)
    man["duplicatas_com_anteriores"] = {"teste2": _dup(te, antes), "teste_in2": _dup(ti, antes)}
    man["particoes"] = {"teste2": _gravar("teste2", te), "teste_in2": _gravar("teste_in2", ti)}
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste2.json"), "w"), indent=1, ensure_ascii=False)
    os.chmod(os.path.join(DADOS, "manifesto_teste2.json"), 0o444)
    print(json.dumps({k: man[k] for k in ("particoes", "duplicatas_com_anteriores", "abstratas_teste2_no_treino_ou_dev")}, indent=1))


def cmd_analisar2(a):
    rt, ri = _ler_aval("teste2"), _ler_aval("teste_in2")
    nt = len(ler(os.path.join(DADOS, "teste2.jsonl"))); ni = len(ler(os.path.join(DADOS, "teste_in2.jsonl")))
    if not rt or not ri or len(rt) != nt or len(ri) != ni:
        raise SystemExit("recusado: avaliação incompleta")
    R = gates(rt, ri)
    R["tabelas"] = {"teste2": C29.tabela(rt), "teste_in2": C29.tabela(ri)}
    R["por_laco"] = {l: {"CE30−CE29": dif_c([r for r in rt if r["laco"] == l], "CE30", "CE29"),
                         "Z10M−Z2M": dif_c([r for r in rt if r["laco"] == l], "Z10M", "Z2M")} for l in sorted({r["laco"] for r in rt})}
    R["por_celula"] = {c: {"CE30−CE29": dif_c([r for r in rt if r["celula"] == c], "CE30", "CE29")} for c in sorted({r["celula"] for r in rt})}
    R["comparacoes"] = {}
    for p, rg in (("teste2", rt), ("teste_in2", ri)):
        x = {"CE30−BASE": C29.dif(rg, "CE30", "BASE"), "CE29−BASE": C29.dif(rg, "CE29", "BASE"), "Z2M−BASE": C29.dif(rg, "Z2M", "BASE")}
        for g in GER_TESTE:
            x["%s−A0" % g] = C29.dif(rg, g, "A0")
            for c in ("centro", "N0", "C0"):
                x["%s−%s" % (g, c)] = C29.pool(rg, lambda r, s, g=g, c=c: suc(r, nm(g)(s)) - suc(r, c))
        R["comparacoes"][p] = x
    R["fa"] = {p: {"por_tarefa": {"CE30−CE29": {s: C29.comparar_fa(rg, nm("CE30")(s), nm("CE29")(s)) for s in SEMENTES},
                                  "Z10M−Z2M": {s: C29.comparar_fa(rg, nm("Z10M")(s), nm("Z2M")(s)) for s in SEMENTES}},
                   "entre_aceitos": {g: C29.fa_entre(rg, nm(g)) for g in GER_TESTE}} for p, rg in (("teste2", rt), ("teste_in2", ri))}
    R["contexto"] = {"entrada_cortada": sum(r["entrada_cortada"] for r in rt), "entrada_max": max(r["entrada_tokens"] for r in rt),
                     "limite": CTX_ENTRADA}
    R["top1_esboco_laco_certo"] = {k: sum(("laco_" + r["laco"]) in r["top1_esboco"][k][1] for r in rt) for k in ("1", "2")}
    R["diag_posicao_oracle"] = C29.diag_pos(rt)
    _gravar_json("analise2.json", R)
    print(json.dumps({k: R[k] for k in ("G2", "G3", "contexto")}, indent=1, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(prog="e30_fase2")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("dados2"); sub.add_parser("congelar2"); sub.add_parser("dados_teste2"); sub.add_parser("analisar_dev")
    sub.add_parser("analisar2")
    q = sub.add_parser("laco"); q.add_argument("--semente", type=int, required=True, choices=(1, 2)); q.add_argument("--threads", type=int, default=2)
    q = sub.add_parser("treinar"); q.add_argument("--braco", required=True, choices=BRACOS)
    q.add_argument("--semente", type=int, required=True, choices=SEMENTES); q.add_argument("--threads", type=int, default=2)
    q = sub.add_parser("avaliar"); q.add_argument("--particao", required=True, choices=("dev2", "teste2", "teste_in2"))
    q.add_argument("--parte", type=int, default=0); q.add_argument("--partes", type=int, default=1)
    q.add_argument("--limite", type=int, default=0); q.add_argument("--threads", type=int, default=2)
    a = p.parse_args()
    {"dados2": cmd_dados2, "laco": cmd_laco, "treinar": cmd_treinar, "avaliar": cmd_avaliar, "analisar_dev": cmd_analisar_dev,
     "congelar2": cmd_congelar2, "dados_teste2": cmd_dados_teste2, "analisar2": cmd_analisar2}[a.cmd](a)


if __name__ == "__main__":
    main()

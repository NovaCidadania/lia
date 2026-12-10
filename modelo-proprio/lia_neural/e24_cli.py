"""E24 (docs/avaliacao/E24.md): gramática G24 + continuação do treino do gerador + três buscas, com gates C1–C5.

  python -m lia_neural.e24_cli dados_treino                  # treino_novo, val_novo (estruturas básicas, cada uma sozinha)
  python -m lia_neural.e24_cli treinar --semente S           # continuação do E18 P-sS -> e24/gen-sS
  python -m lia_neural.e24_cli dados_dev                     # dev_in, dev_ood (composições novas)
  python -m lia_neural.e24_cli avaliar --particao P [--parte i --partes n] [--limite k]
  python -m lia_neural.e24_cli analisar --fase dev|teste
  python -m lia_neural.e24_cli congelar                      # exige C1, C2 e C3; escolhe a busca
  python -m lia_neural.e24_cli dados_teste                   # só com congelamento íntegro: teste_in, teste_ood (holdout)
"""
import argparse, glob, hashlib, json, os, random, resource, time

BASE = os.environ.get("LIA_E24_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e24")
HOME = os.path.expanduser("~/.lia/modelo-proprio")
E18, E20, E21, E22, E23 = (os.path.join(HOME, "e%d" % n) for n in (18, 20, 21, 22, 23))
DADOS18 = os.path.join(E18, "dados-v1")
DADOS = os.path.join(BASE, "dados")
CKPT18 = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
GEN24 = {s: os.path.join(BASE, "gen-s%d" % s, "modelo.pt") for s in (1, 2)}
N_TREINO_FAM, N_VAL_NOVO_FAM = 600, 20
N_DEV_IN, N_TESTE_IN, N_TESTE_OOD = 10, 10, 36
SEM_TREINO, SEM_DEV, SEM_TESTE = 24000, 24001, 24003
MINUTOS = 30
LAMBDA_H, M_H, R_H = 8.0, 4, 2
C1_MIN, C2_ACUM, C2_CRIT, C3_MIN = 0.70, 0.50, 0.25, 0.50
C4_GANHO, C5_MARGEM, GC_MIN = 5.0, -5.0, 0.30
BUSCAS = ("S4", "SH4", "BG", "RR", "SC")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODIGO = ["lia_neural/e24_tarefas.py", "lia_neural/e24_gramatica.py", "lia_neural/e24_fluxo.py", "lia_neural/e24_busca.py",
          "lia_neural/e24_treino.py", "lia_neural/e24_cli.py", "lia_neural/e23_gramatica.py", "lia_neural/e23_tarefas.py",
          "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py", "../testes/modelo_proprio/teste_e24.py",
          "../docs/avaliacao/E24_resource_budget.md"]
# lista de cada sistema para a decomposição das falhas (cobertura equivalente da SUA lista; BG não usa lista: F4 como referência)
LISTA = {"A0": "cob", "A1": "cob", "N": "cobN", "S4": "cob4", "SH4": "cob4", "BG": "cob4", "RR": "cob4", "SC": "cob4",
         "centro": "cob4", "N0": "cob4", "C0": "cob4"}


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


def _anteriores(incluir_e24=True):
    ps = []
    for d in (DADOS18, os.path.join(E20, "dados"), os.path.join(E21, "dados"), os.path.join(E22, "dados"), os.path.join(E23, "dados")):
        ps += sorted(glob.glob(os.path.join(d, "*.jsonl")))
    if incluir_e24:
        ps += sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))
    return ps


def _vistos():
    return {" ".join(t["tokens"]) for p in _anteriores() for t in ler(p)}


def _pm():
    """profundidade normal do corpo (a do E23, medida nos dados anteriores ao E23) e do retorno aritmético (medida aqui)"""
    m = json.load(open(os.path.join(E23, "dados", "manifesto_dev.json")))["prof_max_normal"]
    pm = {(k.split("|")[0], k.split("|")[1] == "True"): v for k, v in m.items()}
    mf = os.path.join(DADOS, "manifesto_treino.json")
    if os.path.exists(mf):
        return pm, json.load(open(mf))["pm_ret"]
    from . import e24_tarefas as F
    pr = 0
    for p in _anteriores(False):
        for t in ler(p):
            tr = F.tracos(t["tokens"])
            if tr and tr["ret_arit"] and tr["prof_ret"] is not None:
                pr = max(pr, tr["prof_ret"])
    return pm, pr


def _novidade(ts, excluir=()):
    """quantas tarefas ANTERIORES (E18–E23 e partições do E24 já gravadas, menos `excluir`) têm a assinatura estrutural de
    cada família de `ts`"""
    from . import e24_tarefas as F
    sigs = {}
    for t in ts:
        sigs.setdefault(t["familia_e24"], set()).add(F.assinatura(t["tokens"]))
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


def _gerar(r, f, formas, n, vistos, nome, pm, pm_ret, max_tent=None):
    from . import e24_tarefas as F
    ts, tent, mot = [], 0, {}
    max_tent = max_tent or n * 3000
    while len(ts) < n and tent < max_tent:
        tent += 1
        t, m = F.criar(r, f, formas, r.choice([0, 1]), vistos, pm, pm_ret)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["familia_e24"] = F.nome(f, formas); t["formas"] = list(formas)
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(f, formas), len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot}


def cmd_dados_treino(a):
    from . import e24_tarefas as F
    r = random.Random(SEM_TREINO)
    vistos = _vistos()
    pm, pm_ret = _pm()
    man = {"particoes": {}, "familias": {}, "pm_ret": pm_ret, "prof_max_normal": {"%s|%s" % k: v for k, v in sorted(pm.items())}}
    tr, va = [], []
    for f, formas in F.FAM_TREINO:
        x, info = _gerar(r, f, formas, N_TREINO_FAM + N_VAL_NOVO_FAM, vistos, "treino_novo", pm, pm_ret)
        for t in x[N_TREINO_FAM:]:
            t["particao"] = "val_novo"
        tr += x[:N_TREINO_FAM]; va += x[N_TREINO_FAM:]
        man["familias"][F.nome(f, formas)] = info
    man["particoes"]["treino_novo"] = _gravar("treino_novo", tr)
    man["particoes"]["val_novo"] = _gravar("val_novo", va)
    json.dump(man, open(os.path.join(DADOS, "manifesto_treino.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "pm_ret")}, indent=1))


def cmd_treinar(a):
    from . import e18_modelo as M, e18_contrato as K, e24_treino as Tr
    saida = os.path.dirname(GEN24[a.semente])
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    tarefas = ler(os.path.join(DADOS18, "treino.jsonl")) + ler(os.path.join(DADOS, "treino_novo.jsonl"))
    ex_tr = M.exemplos_treino(tarefas, a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS18, "val_id.jsonl"))],
            "val_novo": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "val_novo.jsonl"))]}
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"exemplos_treino": len(ex_tr), "semente": a.semente, "pid": os.getpid(), "minutos": a.minutos, "inicial": CKPT18[a.semente]}))
    meta = Tr.continuar(saida, CKPT18[a.semente], ex_tr, vals, semente=a.semente, minutos=a.minutos, threads=a.threads, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


def cmd_dados_dev(a):
    from . import e24_tarefas as F
    for s in (1, 2):
        if not os.path.exists(GEN24[s]):
            raise SystemExit("recusado: gerador E24 s%d não treinado" % s)
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    pm, pm_ret = _pm()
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
    if not (c.get("C1_passa") and c.get("C2_passa") and c.get("C3_passa")):
        return "C1/C2/C3 não passaram: o holdout não é gerado (E24.md §5)"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e24_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    pm, pm_ret = _pm()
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


# ------------------------------------------------------------------ sistemas
def _carregar():
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    return {"gens": {s: Rk._modelo(CKPT18[s]) for s in (1, 2)},
            "novos": {s: Rk._modelo(GEN24[s]) for s in (1, 2)},
            "e20p": {s: pecas(os.path.join(E20, "pecas-s%d" % s, "modelo.pt")) for s in (1, 2)},
            "divp": {s: pecas(os.path.join(E21, "divp-s%d" % s, "modelo.pt")) for s in (1, 2)},
            "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
            "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(E21, "cont.json")))["N0"], lam=0.0))}


def avaliar_tarefa(t, mods, cg=None):
    """cg: escolha congelada (holdout) ou None (dev: todas as buscas)"""
    from . import e20_busca as S20, e20_tarefas as E, e21_buracos as H, e22_busca as B, e22_fluxo as F22, e24_busca as B4, \
        e24_fluxo as F, e24_gramatica as G
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["familia_e24"], "formas": t.get("formas", []), "sistemas": {}}
    fl = F22.Fluxo(mods["gens"][1], t)                        # F2 do E22 com o gerador E18 (A0, A1)
    fn = F.Fluxo(mods["novos"][1], t)                         # F2 e F4 com o gerador E24
    v4 = F.Vista(fn, "f4")
    ex = B.Executor(t)
    p2, pn, p4 = B.Pontuadores(fl), B.Pontuadores(fn), B.Pontuadores(v4)
    ch_ref = E.esboco_de_tokens(t["tokens"])
    # ---- cobertura (lê a referência; só avaliação), antes de qualquer sistema
    t1 = time.time()
    if ch_ref is not None:
        fn.de4(ch_ref)
    reg["cob"] = F22.cobertura(fl, "cands")
    reg["cobN"] = F22.cobertura(fn, "cands")
    reg["cob4"] = F22.cobertura(fn, "f4")
    reg["cob4G"] = reg["cob4"] if reg["cob4"]["cob_eq"] else F22.cobertura(fn, "g4tudo")
    f = fn.de(ch_ref) if ch_ref is not None else None
    if f is not None:
        ref = H.buracos(f["sk"], t["tokens"])
        reg["pos4"] = [f["f4"][i].index(e) if e in f["f4"][i] else None for i, e in enumerate(ref)]
        reg["g24"] = [G.pertence(t, fn.sig, f["sk"], ref, i, e) for i, e in enumerate(ref)]
        reg["n_novas"] = f["n_novas"]; reg["tam_f4"] = [len(x) for x in f["f4"]]
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e24-ordem", t["id"]))
    ords = {s: (B.ordem_esbocos(t, ("pecas", mods["e20p"][s]), rr), B.ordem_esbocos(t, ("pecas", mods["divp"][s]), rr)) for s in (1, 2)}
    on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    # ---- F4 dos esboços que os sistemas sobre F4 visitam (custo comum, medido à parte; E24.md §4)
    t1 = time.time()
    prep = []
    for o in [ords[s][1][0] for s in (1, 2)] + [on]:
        for ch in B._esbocos(fn, o, B.S_ESBOCOS, None):
            if ch not in prep:
                fn.de4(ch); prep.append(ch)
    reg["seg_f4_prep"] = round(time.time() - t1, 2)
    buscas = BUSCAS if cg is None else (cg["sistema"],)

    def rodar(nome, fn_):
        t2 = time.time()
        x = fn_()
        x["seg"] = round(time.time() - t2, 2)
        reg["sistemas"][nome] = x

    for s in (1, 2):
        g, gn = mods["gens"][s], mods["novos"][s]
        (o0, b0), (o1, b1) = ords[s]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, p2, o0, b0, "gen", g, semente="A0-s%d" % s))
        rodar("A1-s%d" % s, lambda: B.estatica(fl, ex, p2, o1, b1, "gen", g, semente="A1-s%d" % s))
        rodar("N-s%d" % s, lambda: B.estatica(fn, ex, pn, o1, b1, "gen", gn, semente="N-s%d" % s))
        if "S4" in buscas:
            rodar("S4-s%d" % s, lambda: B.estatica(v4, ex, p4, o1, b1, "gen", gn, semente="S4-s%d" % s))
        if "SH4" in buscas:
            rodar("SH4-s%d" % s, lambda: B.iterativa(v4, ex, p4, o1, b1, ("gen", gn), LAMBDA_H, M_H, R_H, semente="SH4-s%d" % s))
        if "BG" in buscas:
            rodar("BG-s%d" % s, lambda: B4.bg(fn, ex, o1, b1, gn, semente="BG-s%d" % s))
        if "RR" in buscas:
            rodar("RR-s%d" % s, lambda: B4.rr(v4, ex, p4, o1, b1, gn, semente="RR-s%d" % s))
        if "SC" in buscas:
            rodar("SC-s%d" % s, lambda: B4.sc(v4, ex, p4, o1, b1, gn, semente="SC-s%d" % s))
    o1, b1 = ords[1][1]
    rodar("centro", lambda: B.estatica(v4, ex, p4, o1, b1, "centro", None, semente="centro"))
    rodar("N0", lambda: B.estatica(v4, ex, p4, on, bn, "cont", mods["cont"], semente="N0"))
    t2 = time.time(); n = 0; ac = None                         # C0: enumeração do E20 sem modelo (500 programas / 20 s)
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
    reg["seg_f4_total"] = round(sum(v.get("seg_f4", 0) for v in fn.esb.values() if v is not None), 2)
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
        if "familia_e24" not in t:
            t["familia_e24"] = t.get("familia_e23", t.get("familia_e22", t.get("celula")))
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


def _e23():
    from . import e23_cli as C
    return C


def wilson(k, n):
    return _e23().wilson(k, n)


def comparar(regs, a, b):
    return _e23().comparar(regs, a, b)


def _lista(s):
    return LISTA[s.split("-")[0]]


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


def encontrabilidade(regs, s, lista="cob4"):
    cob = [r for r in regs if r[lista]["cob_eq"] and s in r["sistemas"]]
    k = sum(r["sistemas"][s]["b300"]["sucesso"] for r in cob)
    return {"achadas": k, "cobertas": len(cob), "frac": round(k / max(1, len(cob)), 3), "ic95": wilson(k, len(cob)),
            "sucesso_fora_da_cobertura": sum(r["sistemas"][s]["b300"]["sucesso"] for r in regs if s in r["sistemas"] and not r[lista]["cob_eq"])}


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
        if s != "C0":
            x["top1_estrut"] = sum(1 for r in rs if r["sistemas"][s].get("top1") and r["sistemas"][s]["top1"] == r["cob"].get("esboco_ref"))
            x["prazo_estourado"] = sum(1 for r in rs if r["sistemas"][s].get("prazo_estourado"))
        x["por_familia@300"] = {f: "%d/%d" % (sum(r["sistemas"][s]["b300"]["sucesso"] for r in rs if r["celula"] == f),
                                              sum(1 for r in rs if r["celula"] == f)) for f in sorted({r["celula"] for r in rs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    from . import e24_tarefas as F
    n = len(regs)

    def cnt(rs, k):
        return sum(r[k]["cob_eq"] for r in rs)
    fam = {}
    for f in sorted({r["celula"] for r in regs}):
        rs = [r for r in regs if r["celula"] == f]
        k4 = cnt(rs, "cob4")
        fam[f] = {"n": len(rs), "F2_E18": cnt(rs, "cob"), "F2_E24": cnt(rs, "cobN"), "F4": k4, "F4_ic95": wilson(k4, len(rs)),
                  "F4_sem_teto": cnt(rs, "cob4G"), "G24_pertinencia": sum(1 for r in rs if r.get("g24") and all(r["g24"]))}
    crit = {}
    for c, fn in F.CRITICAS.items():
        rs = [r for r in regs if fn(r["celula"])]
        k4 = cnt(rs, "cob4")
        crit[c] = {"n": len(rs), "F4": k4, "frac": round(k4 / max(1, len(rs)), 3), "ic95": wilson(k4, len(rs)), "F2_E18": cnt(rs, "cob")}
    k4 = cnt(regs, "cob4")
    curva = {k: sum(1 for r in regs if r.get("pos4") and all(p is not None and p < k for p in r["pos4"])) for k in (64, 128, 256, 512, 1024)}
    return {"n": n, "F2_E18_eq": cnt(regs, "cob"), "F2_E24_eq": cnt(regs, "cobN"), "F4_eq": k4, "F4_frac": round(k4 / max(1, n), 3),
            "F4_ic95": wilson(k4, n), "F4_exata": sum(r["cob4"]["cob_exata"] for r in regs), "F4_sem_teto_eq": cnt(regs, "cob4G"),
            "G24_pertinencia": sum(1 for r in regs if r.get("g24") and all(r["g24"])), "curva_exata_topk_F4": curva,
            "por_familia": fam, "criticas": crit,
            "buracos_ok_F4": "%d/%d" % (sum(r["cob4"].get("buracos_ok_eq", 0) for r in regs), sum(r["cob4"].get("buracos", 0) for r in regs)),
            "seg_cob_medio": round(sum(r["seg_cob"] for r in regs) / max(1, n), 1),
            "seg_f4_prep_medio": round(sum(r["seg_f4_prep"] for r in regs) / max(1, n), 1),
            "seg_total_medio": round(sum(r["seg_total"] for r in regs) / max(1, n), 1),
            "seg_total_max": max((r["seg_total"] for r in regs), default=0)}


PARES = lambda s, x: [(x + "-s%d" % s, "A0-s%d" % s), (x + "-s%d" % s, "A1-s%d" % s), ("N-s%d" % s, "A1-s%d" % s),
                      (x + "-s%d" % s, "N-s%d" % s), (x + "-s%d" % s, "centro"), (x + "-s%d" % s, "N0"), (x + "-s%d" % s, "C0")]


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        rin, rood = _ler_aval("dev_in"), _ler_aval("dev_ood")
        if not rin or not rood:
            raise SystemExit("faltam avaliações de dev")
        R["cobertura"] = {"dev_in": cobertura_tab(rin), "dev_ood": cobertura_tab(rood)}
        c = R["cobertura"]["dev_ood"]
        R["C1"] = {"F4_eq_dev_ood": c["F4_frac"], "ic95": c["F4_ic95"], "minimo": C1_MIN, "passa": c["F4_frac"] >= C1_MIN}
        ca, cc = c["criticas"]["acum"], c["criticas"]["acum+guarda+pre_var"]
        R["C2"] = {"acum": ca, "acum+guarda+pre_var": cc, "minimos": [C2_ACUM, C2_CRIT], "passa": ca["frac"] >= C2_ACUM and cc["frac"] >= C2_CRIT}
        enc = {x: {s: encontrabilidade(rood, "%s-s%d" % (x, s)) for s in (1, 2)} for x in BUSCAS}
        media = {x: round(sum(v["frac"] for v in enc[x].values()) / 2, 3) for x in BUSCAS}
        tot = {x: sum(r["sistemas"]["%s-s%d" % (x, s)]["b300"]["sucesso"] for r in rin + rood for s in (1, 2)) for x in BUSCAS}
        melhor = max(BUSCAS, key=lambda x: (media[x], tot[x]))
        R["C3"] = {"encontrabilidade": enc, "media": media, "minimo": C3_MIN, "melhor": melhor, "passa": media[melhor] >= C3_MIN}
        R["escolhas"] = {"sistema": melhor, "sucesso_total_dev": tot}
        R["tabelas"] = {"dev_in": tabela(rin), "dev_ood": tabela(rood)}
        R["comparacoes"] = {"%s|%s−%s" % (p, u, v): comparar(rg, u, v) for p, rg in (("dev_in", rin), ("dev_ood", rood))
                            for x in BUSCAS for s in (1, 2) for u, v in PARES(s, x)}
        R["primeiro_reprovado"] = next((g for g, ok in (("C1", R["C1"]["passa"]), ("C2", R["C2"]["passa"]), ("C3", R["C3"]["passa"])) if not ok), None)
        json.dump({k: R[k] for k in ("C1", "C2", "C3", "escolhas", "primeiro_reprovado")}, open(os.path.join(BASE, "analise_dev.json"), "w"),
                  indent=1, ensure_ascii=False)
        nome = "analise_dev_completa.json"
    else:
        cg = json.load(open(os.path.join(BASE, "congelado.json")))
        x = cg["escolhas"]["sistema"]
        rin, rood = _ler_aval("teste_in"), _ler_aval("teste_ood")
        R["cobertura"] = {"teste_in": cobertura_tab(rin), "teste_ood": cobertura_tab(rood)}
        R["tabelas"] = {"teste_in": tabela(rin), "teste_ood": tabela(rood)}
        c4 = {s: comparar(rood, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        c5 = {s: comparar(rin, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        cob = R["cobertura"]["teste_ood"]["F4_frac"]
        R["GC"] = {"F4_eq_teste_ood": cob, "minimo": GC_MIN, "limitado_por_cobertura": cob < GC_MIN}
        R["C4"] = {"sistema": x, "dif": c4, "passa": all(v["dif_pp"] >= C4_GANHO and v["ic95"][0] > 0 for v in c4.values())}
        R["C5"] = {"sistema": x, "dif": c5, "passa": all(v["ic95"][0] >= C5_MARGEM for v in c5.values())}
        R["comparacoes"] = {"%s|%s−%s" % (p, u, v): comparar(rg, u, v) for p, rg in (("teste_in", rin), ("teste_ood", rood))
                            for s in (1, 2) for u, v in PARES(s, x)}
        R["primeiro_reprovado"] = next((g for g, ok in (("C4", R["C4"]["passa"]), ("C5", R["C5"]["passa"])) if not ok), None)
        nome = "analise_teste.json"
    json.dump(R, open(os.path.join(BASE, nome), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: R[k] for k in R if k in ("C1", "C2", "C3", "C4", "C5", "GC", "escolhas", "primeiro_reprovado")},
                     indent=1, ensure_ascii=False)[:8000])


def cmd_congelar(a):
    av = json.load(open(os.path.join(BASE, "analise_dev.json")))
    dst = os.path.join(BASE, "congelado.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: congelamento existe")
    if not (av["C1"]["passa"] and av["C2"]["passa"] and av["C3"]["passa"]):
        raise SystemExit("recusado: %s não passou; o holdout não é gerado" % av["primeiro_reprovado"])
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2], GEN24[1], GEN24[2]] + \
        [os.path.join(E20, "pecas-s%d" % s, "modelo.pt") for s in (1, 2)] + [os.path.join(E21, "divp-s%d" % s, "modelo.pt") for s in (1, 2)] + \
        [os.path.join(E21, "cont.json"), os.path.join(DADOS, "dev_in.jsonl"), os.path.join(DADOS, "dev_ood.jsonl"),
         os.path.join(DADOS, "treino_novo.jsonl"), os.path.join(BASE, "analise_dev.json")]
    e = {"sistema": av["escolhas"]["sistema"]}
    json.dump({"C1_passa": True, "C2_passa": True, "C3_passa": True, "escolhas": e, "hashes": {p: _sha(p) for p in arqs}}, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps(e, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_treino", "dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("treinar"); p.add_argument("--semente", type=int, required=True); p.add_argument("--minutos", type=float, default=MINUTOS)
    p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    {"dados_treino": cmd_dados_treino, "treinar": cmd_treinar, "dados_dev": cmd_dados_dev, "dados_teste": cmd_dados_teste,
     "congelar": cmd_congelar, "avaliar": cmd_avaliar, "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

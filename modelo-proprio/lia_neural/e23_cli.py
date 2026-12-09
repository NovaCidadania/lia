"""E23 (docs/avaliacao/E23.md): gramática tipada de expressões por buraco, cobertura medida antes dos sistemas, sem retreino
(todos os modelos são os checkpoints congelados do E18, E20 e E21).

  python -m lia_neural.e23_cli dados_dev                     # dev_in (in-dist), dev_ood (formas do E22 combinadas com modificadores)
  python -m lia_neural.e23_cli avaliar --particao P [--parte i --partes n] [--limite k]
  python -m lia_neural.e23_cli analisar --fase dev|teste
  python -m lia_neural.e23_cli congelar                      # escolha S/SH + hashes; exige C1 e C2
  python -m lia_neural.e23_cli dados_teste                   # só com congelamento íntegro: teste_in, teste_ood (dimensões novas)
"""
import argparse, glob, hashlib, json, math, os, random, resource, time

BASE = os.environ.get("LIA_E23_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e23")
HOME = os.path.expanduser("~/.lia/modelo-proprio")
E18, E20, E21, E22 = (os.path.join(HOME, "e%d" % n) for n in (18, 20, 21, 22))
DADOS18 = os.path.join(E18, "dados-v1")
DADOS = os.path.join(BASE, "dados")
CKPT18 = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
N_DEV_IN, N_TESTE_IN, N_TESTE_OOD = 15, 15, 36
SEM_DEV, SEM_TESTE = 23001, 23003
LAMBDA_H, M_H, R_H = 8.0, 4, 2           # híbrido iterativo com a escolha congelada do E22 (sem nova grade)
C1_MIN, C2_ACUM, C2_CRIT = 0.70, 0.50, 0.25
C3_GANHO, C4_MARGEM, GC_MIN = 5.0, -5.0, 0.30
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODIGO = ["lia_neural/e23_tarefas.py", "lia_neural/e23_gramatica.py", "lia_neural/e23_fluxo.py", "lia_neural/e23_cli.py",
          "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py",
          "../testes/modelo_proprio/teste_e23.py", "../docs/avaliacao/E23_resource_budget.md"]
LISTA = {"A0": "cob", "A1": "cob", "S": "cob3", "SH": "cob3", "A0G": "cob3", "centro": "cob3", "uniforme": "cob3", "N0": "cob3", "C0": "cob3"}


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


def _anteriores():
    ps = []
    for d in (DADOS18, os.path.join(E20, "dados"), os.path.join(E21, "dados"), os.path.join(E22, "dados"), DADOS):
        ps += sorted(glob.glob(os.path.join(d, "*.jsonl")))
    return ps


def _vistos():
    return {" ".join(t["tokens"]) for p in _anteriores() for t in ler(p)}


def prof_max_normal():
    """profundidade máxima da expressão do corpo em TODOS os dados anteriores ao E23, por (corpo, pre_var)"""
    from . import e23_tarefas as F
    pm = {}
    for p in _anteriores():
        if p.startswith(DADOS):
            continue
        for t in ler(p):
            tr = F.tracos(t["tokens"])
            if tr is None or tr["prof_corpo"] is None:
                continue
            k = (tr["esboco"][0], "pre_var" in tr["esboco"][1])
            pm[k] = max(pm.get(k, 0), tr["prof_corpo"])
    return pm


def _gerar(r, f, formas, n, vistos, nome, pm, max_tent=None):
    from . import e23_tarefas as F
    ts, tent = [], 0
    max_tent = max_tent or n * 3000
    while len(ts) < n and tent < max_tent:
        tent += 1
        t, m = F.criar(r, f, formas, r.choice([0, 1]), vistos, pm)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["familia_e23"] = F.nome(f, formas); t["formas"] = list(formas)
            ts.append(t)
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(f, formas), len(ts), n))
    return ts, tent


def cmd_dados_dev(a):
    from . import e23_tarefas as F
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    pm = prof_max_normal()
    man = {"particoes": {}, "familias": {}, "prof_max_normal": {"%s|%s" % k: v for k, v in sorted(pm.items())}}
    ts = []
    for f, formas in F.FAM_DEV_IN:
        x, tent = _gerar(r, f, formas, N_DEV_IN, vistos, "dev_in", pm)
        man["familias"]["dev_in|" + F.nome(f, formas)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["dev_in"] = _gravar("dev_in", ts)
    ts = []
    for (f, formas), n in F.FAM_DEV_OOD:
        x, tent = _gerar(r, f, formas, n, vistos, "dev_ood", pm)
        man["familias"]["dev_ood|" + F.nome(f, formas)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["dev_ood"] = _gravar("dev_ood", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps(man, indent=1))


def _congelamento_ok():
    cg = os.path.join(BASE, "congelado.json")
    if not os.path.exists(cg):
        return "falta congelamento"
    c = json.load(open(cg))
    if not (c.get("C1_passa") and c.get("C2_passa")):
        return "C1/C2 não passaram: o teste não é gerado (E23.md §5)"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e23_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    pm = {tuple([k.split("|")[0], k.split("|")[1] == "True"]): v
          for k, v in json.load(open(os.path.join(DADOS, "manifesto_dev.json")))["prof_max_normal"].items()}
    man = {"particoes": {}, "familias": {}}
    ts = []
    for f, formas in F.FAM_TESTE_IN:
        x, tent = _gerar(r, f, formas, N_TESTE_IN, vistos, "teste_in", pm)
        man["familias"]["teste_in|" + F.nome(f, formas)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["teste_in"] = _gravar("teste_in", ts)
    ts = []
    for f, formas in F.FAM_TESTE_OOD:
        x, tent = _gerar(r, f, formas, N_TESTE_OOD, vistos, "teste_ood", pm)
        man["familias"]["teste_ood|" + F.nome(f, formas)] = {"tarefas": len(x), "tentativas": tent}
        ts += x
    man["particoes"]["teste_ood"] = _gravar("teste_ood", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps(man["particoes"], indent=1))


# ------------------------------------------------------------------ sistemas
def _carregar():
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q
    gens = {s: Rk._modelo(CKPT18[s]) for s in (1, 2)}

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    return {"gens": gens,
            "e20p": {s: pecas(os.path.join(E20, "pecas-s%d" % s, "modelo.pt")) for s in (1, 2)},
            "divp": {s: pecas(os.path.join(E21, "divp-s%d" % s, "modelo.pt")) for s in (1, 2)},
            "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
            "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(E21, "cont.json")))["N0"], lam=0.0))}


class Vista:
    """o mesmo fluxo com outra lista no lugar de "cands" (F3), para a busca do E22 sem mudar o código congelado"""

    def __init__(self, fl, lista):
        self._fl, self._lista, self._c = fl, lista, {}

    def __getattr__(self, k):
        return getattr(self._fl, k)

    def de(self, ch):
        if ch not in self._c:
            f = self._fl.de3(ch)
            self._c[ch] = None if f is None else {**f, "cands": f[self._lista]}
        return self._c[ch]


def avaliar_tarefa(t, mods, cg=None):
    """cg: escolhas congeladas (teste) ou None (dev)"""
    from . import e20_busca as S20, e20_tarefas as E, e21_buracos as H, e22_busca as B, e23_fluxo as F
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["familia_e23"], "formas": t.get("formas", []),
           "sistemas": {}, "fixo": {}}
    fl = F.Fluxo(mods["gens"][1], t)
    v3 = Vista(fl, "f3")
    ex = B.Executor(t)
    p2, p3 = B.Pontuadores(fl), B.Pontuadores(v3)
    ch_ref = E.esboco_de_tokens(t["tokens"])
    # cobertura (lê a referência; só avaliação) — antes de qualquer sistema
    t1 = time.time()
    if ch_ref is not None:
        fl.de3(ch_ref)
    reg["cob"] = F.cobertura(fl, "cands")
    reg["cob3"] = F.cobertura(fl, "f3")
    reg["cob3_256"] = F.cobertura(fl, "f3_256")
    reg["cobG"] = reg["cob3"] if reg["cob3"]["cob_eq"] else F.cobertura(fl, "gtudo")
    f = fl.de(ch_ref) if ch_ref is not None else None
    if f is not None:
        ref = H.buracos(f["sk"], t["tokens"])
        reg["pos3"] = [f["f3"][i].index(e) if e in f["f3"][i] else None for i, e in enumerate(ref)]
        reg["n_novos"] = f["n_novos"]; reg["seg_f3_ref"] = f["seg_f3"]
        reg["tam_f3"] = [len(x) for x in f["f3"]]
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e23-ordem", t["id"]))
    sh = (cg is None) or cg["sistema"] == "SH"
    ss = (cg is None) or cg["sistema"] == "S"

    def rodar(nome, fl_, ordem, S, fn, onde="sistemas", fixo=None):
        """o fluxo dos esboços visitados é materializado DENTRO da chamada (conta no prazo de 60 s do sistema, como no E22)"""
        t2 = time.time()
        x = fn()
        x["seg"] = round(time.time() - t2, 2)
        reg[onde][nome] = x

    S_ = B.S_ESBOCOS
    for s in (1, 2):
        g = mods["gens"][s]
        o0, b0 = B.ordem_esbocos(t, ("pecas", mods["e20p"][s]), rr)
        o1, b1 = B.ordem_esbocos(t, ("pecas", mods["divp"][s]), rr)
        rodar("A0-s%d" % s, fl, o0, S_, lambda: B.estatica(fl, ex, p2, o0, b0, "gen", g, semente="A0-s%d" % s))
        rodar("A1-s%d" % s, fl, o1, S_, lambda: B.estatica(fl, ex, p2, o1, b1, "gen", g, semente="A1-s%d" % s))
        if ss:
            rodar("S-s%d" % s, v3, o1, S_, lambda: B.estatica(v3, ex, p3, o1, b1, "gen", g, semente="S-s%d" % s))
        if sh:
            rodar("SH-s%d" % s, v3, o1, S_, lambda: B.iterativa(v3, ex, p3, o1, b1, ("gen", g), LAMBDA_H, M_H, R_H, semente="SH-s%d" % s))
        rodar("A0G-s%d" % s, v3, o0, S_, lambda: B.estatica(v3, ex, p3, o0, b0, "gen", g, semente="A0G-s%d" % s))
        if ch_ref is not None and fl.de(ch_ref) is not None:      # esboço fornecido (diagnóstico de decomposição)
            rodar("A0-s%d" % s, fl, None, 1, lambda: B.estatica(fl, ex, p2, o0, b0, "gen", g, fixo=ch_ref, semente="fA0-s%d" % s), "fixo", ch_ref)
            rodar("S-s%d" % s, v3, None, 1, lambda: B.estatica(v3, ex, p3, o1, b1, "gen", g, fixo=ch_ref, semente="fS-s%d" % s), "fixo", ch_ref)
    o1, b1 = B.ordem_esbocos(t, ("pecas", mods["divp"][1]), rr)
    rodar("centro", v3, o1, S_, lambda: B.estatica(v3, ex, p3, o1, b1, "centro", None, semente="centro"))
    rodar("uniforme", v3, o1, S_, lambda: B.estatica(v3, ex, p3, o1, {k: 0.0 for k in b1}, "uniforme", None, semente="uniforme"))
    on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    rodar("N0", v3, on, S_, lambda: B.estatica(v3, ex, p3, on, bn, "cont", mods["cont"], semente="N0"))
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
    reg["n_esbocos_materializados"] = sum(1 for v in fl.esb.values() if v is not None)
    reg["seg_f3_total"] = round(sum(v.get("seg_f3", 0) for v in fl.esb.values() if v is not None), 2)
    reg["n_esbocos_f3"] = sum(1 for v in fl.esb.values() if v is not None and "f3" in v)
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
        if "familia_e23" not in t:
            t["familia_e23"] = t.get("familia_e22", t.get("celula"))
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


def wilson(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * (c - h), 1), round(100 * (c + h), 1)]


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


def _lista(s):
    return LISTA[s.split("-")[0]]


def _falhas(regs, s, onde="sistemas", k="b300"):
    """sucesso | falso aceite | presente e não achado | ausente da lista do sistema (cobertura equivalente da SUA lista)"""
    out = {"sucesso": 0, "falso_aceite": 0, "presente_nao_achado": 0, "ausente": 0}
    for r in regs:
        x = r[onde].get(s)
        if x is None:
            continue
        if x[k]["sucesso"]:
            out["sucesso"] += 1
        elif x[k]["aceitou"]:
            out["falso_aceite"] += 1
        elif r[_lista(s)]["cob_eq"]:
            out["presente_nao_achado"] += 1
        else:
            out["ausente"] += 1
    return out


def tabela(regs, onde="sistemas"):
    out = {}
    for s in sorted({s for r in regs for s in r[onde]}):
        x = {"sucesso@%d" % o: sum(r[onde][s]["b%d" % o]["sucesso"] for r in regs if s in r[onde]) for o in (10, 50, 100, 300)}
        x["n"] = sum(1 for r in regs if s in r[onde])
        x["falhas@300"] = _falhas(regs, s, onde)
        x["exec_medio@300"] = round(sum(r[onde][s]["b300"]["execucoes"] for r in regs if s in r[onde]) / len(regs), 1)
        if s != "C0":
            x["top1_estrut"] = sum(1 for r in regs if s in r[onde] and r[onde][s]["top1"] == r["cob"].get("esboco_ref"))
            x["prazo_estourado"] = sum(1 for r in regs if s in r[onde] and r[onde][s].get("prazo_estourado"))
        x["seg_busca_medio"] = round(sum(r[onde][s]["seg"] for r in regs if s in r[onde]) / len(regs), 2)
        x["por_familia@300"] = {f: "%d/%d" % (sum(r[onde][s]["b300"]["sucesso"] for r in regs if r["celula"] == f and s in r[onde]),
                                              sum(1 for r in regs if r["celula"] == f)) for f in sorted({r["celula"] for r in regs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    from . import e23_tarefas as F
    n = len(regs)

    def cnt(rs, k):
        return sum(r[k]["cob_eq"] for r in rs)
    fam = {}
    for f in sorted({r["celula"] for r in regs}):
        rs = [r for r in regs if r["celula"] == f]
        k3 = cnt(rs, "cob3")
        fam[f] = {"n": len(rs), "F2": cnt(rs, "cob"), "F3": k3, "F3_ic95": wilson(k3, len(rs)), "F3_256": cnt(rs, "cob3_256"),
                  "G_sem_teto": cnt(rs, "cobG")}
    crit = {}
    for c, fn in F.CRITICAS.items():
        rs = [r for r in regs if fn(r["celula"])]
        k3 = cnt(rs, "cob3")
        crit[c] = {"n": len(rs), "F3": k3, "frac": round(k3 / max(1, len(rs)), 3), "ic95": wilson(k3, len(rs)), "F2": cnt(rs, "cob")}
    curva = {}
    for k in (64, 128, 256, 512, 1024):
        curva[k] = sum(1 for r in regs if r.get("pos3") and all(p is not None and p < k for p in r["pos3"]))
    k3 = cnt(regs, "cob3")
    return {"n": n, "F2_eq": cnt(regs, "cob"), "F3_eq": k3, "F3_frac": round(k3 / max(1, n), 3), "F3_ic95": wilson(k3, n),
            "F3_exata": sum(r["cob3"]["cob_exata"] for r in regs), "F3_256_eq": cnt(regs, "cob3_256"), "G_sem_teto_eq": cnt(regs, "cobG"),
            "curva_exata_topk_F3": curva, "por_familia": fam, "criticas": crit,
            "buracos_ok_F3": "%d/%d" % (sum(r["cob3"].get("buracos_ok_eq", 0) for r in regs), sum(r["cob3"].get("buracos", 0) for r in regs)),
            "n_novos_medio": round(sum(sum(r.get("n_novos", [])) / max(1, len(r.get("n_novos", []))) for r in regs) / max(1, n), 1),
            "seg_cob_medio": round(sum(r["seg_cob"] for r in regs) / max(1, n), 1),
            "seg_total_medio": round(sum(r["seg_total"] for r in regs) / max(1, n), 1),
            "seg_total_max": max((r["seg_total"] for r in regs), default=0),
            "seg_f3_total_medio": round(sum(r["seg_f3_total"] for r in regs) / max(1, n), 1)}


PARES = lambda s, x: [(x + "-s%d" % s, "A0-s%d" % s), (x + "-s%d" % s, "A1-s%d" % s), ("A1-s%d" % s, "A0-s%d" % s),
                      ("A0G-s%d" % s, "A0-s%d" % s), (x + "-s%d" % s, "A0G-s%d" % s), (x + "-s%d" % s, "centro"),
                      (x + "-s%d" % s, "N0"), (x + "-s%d" % s, "C0"), (x + "-s%d" % s, "uniforme")]


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        rin, rood = _ler_aval("dev_in"), _ler_aval("dev_ood")
        if not rin or not rood:
            raise SystemExit("faltam avaliações de dev")
        R["cobertura"] = {"dev_in": cobertura_tab(rin), "dev_ood": cobertura_tab(rood)}
        c = R["cobertura"]["dev_ood"]
        R["C1"] = {"F3_eq_dev_ood": c["F3_frac"], "ic95": c["F3_ic95"], "minimo": C1_MIN, "passa": c["F3_frac"] >= C1_MIN}
        ca, cc = c["criticas"]["acum"], c["criticas"]["acum+guarda+pre_var"]
        R["C2"] = {"acum": ca, "acum+guarda+pre_var": cc, "minimos": [C2_ACUM, C2_CRIT],
                   "passa": ca["frac"] >= C2_ACUM and cc["frac"] >= C2_CRIT}
        R["tabelas"] = {"dev_in": tabela(rin), "dev_ood": tabela(rood)}
        R["fixo"] = {"dev_in": tabela(rin, "fixo"), "dev_ood": tabela(rood, "fixo")}
        tot = {x: sum(r["sistemas"]["%s-s%d" % (x, s)]["b300"]["sucesso"] for r in rin + rood for s in (1, 2)) for x in ("S", "SH")}
        R["escolhas"] = {"sistema": "SH" if tot["SH"] > tot["S"] else "S", "totais": tot}
        x = R["escolhas"]["sistema"]
        R["comparacoes"] = {"%s|%s−%s" % (p, u, v): comparar(rg, u, v) for p, rg in (("dev_in", rin), ("dev_ood", rood))
                            for s in (1, 2) for u, v in PARES(s, x) + [("SH-s%d" % s, "S-s%d" % s)]}
        R["primeiro_reprovado"] = next((gg for gg, ok in (("C1", R["C1"]["passa"]), ("C2", R["C2"]["passa"])) if not ok), None)
        json.dump({k: R[k] for k in ("C1", "C2", "escolhas", "primeiro_reprovado")}, open(os.path.join(BASE, "analise_dev.json"), "w"),
                  indent=1, ensure_ascii=False)
        nome = "analise_dev_completa.json"
    else:
        cg = json.load(open(os.path.join(BASE, "congelado.json")))
        x = cg["escolhas"]["sistema"]
        rin, rood = _ler_aval("teste_in"), _ler_aval("teste_ood")
        R["cobertura"] = {"teste_in": cobertura_tab(rin), "teste_ood": cobertura_tab(rood)}
        R["tabelas"] = {"teste_in": tabela(rin), "teste_ood": tabela(rood)}
        R["fixo"] = {"teste_in": tabela(rin, "fixo"), "teste_ood": tabela(rood, "fixo")}
        c3 = {s: comparar(rood, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        c4 = {s: comparar(rin, "%s-s%d" % (x, s), "A0-s%d" % s) for s in (1, 2)}
        cob = R["cobertura"]["teste_ood"]["F3_frac"]
        R["GC"] = {"F3_eq_teste_ood": cob, "minimo": GC_MIN, "limitado_por_cobertura": cob < GC_MIN}
        R["C3"] = {"sistema": x, "dif": c3, "passa": all(v["dif_pp"] >= C3_GANHO and v["ic95"][0] > 0 for v in c3.values())}
        R["C4"] = {"sistema": x, "dif": c4, "passa": all(v["ic95"][0] >= C4_MARGEM for v in c4.values())}
        R["comparacoes"] = {"%s|%s−%s" % (p, u, v): comparar(rg, u, v) for p, rg in (("teste_in", rin), ("teste_ood", rood))
                            for s in (1, 2) for u, v in PARES(s, x)}
        R["primeiro_reprovado"] = next((gg for gg, ok in (("C3", R["C3"]["passa"]), ("C4", R["C4"]["passa"])) if not ok), None)
        nome = "analise_teste.json"
    json.dump(R, open(os.path.join(BASE, nome), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: R[k] for k in R if k in ("C1", "C2", "C3", "C4", "GC", "escolhas", "primeiro_reprovado")},
                     indent=1, ensure_ascii=False)[:6000])


def cmd_congelar(a):
    av = json.load(open(os.path.join(BASE, "analise_dev.json")))
    dst = os.path.join(BASE, "congelado.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: congelamento existe")
    if not (av["C1"]["passa"] and av["C2"]["passa"]):
        raise SystemExit("recusado: %s não passou; o teste não é gerado" % av["primeiro_reprovado"])
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2]] + \
        [os.path.join(E20, "pecas-s%d" % s, "modelo.pt") for s in (1, 2)] + [os.path.join(E21, "divp-s%d" % s, "modelo.pt") for s in (1, 2)] + \
        [os.path.join(E21, "cont.json"), os.path.join(DADOS, "dev_in.jsonl"), os.path.join(DADOS, "dev_ood.jsonl"),
         os.path.join(BASE, "analise_dev.json")]
    e = {"sistema": av["escolhas"]["sistema"]}
    json.dump({"C1_passa": True, "C2_passa": True, "escolhas": e, "hashes": {p: _sha(p) for p in arqs}}, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps(e, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    {"dados_dev": cmd_dados_dev, "dados_teste": cmd_dados_teste, "congelar": cmd_congelar, "avaliar": cmd_avaliar,
     "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

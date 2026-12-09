"""E21 (docs/avaliacao/E21.md): diversidade peça–corpo (H1), objetivo contrafactual de exemplos (H2), pontuação de expressões (H3).

  python -m lia_neural.e21_cli dados_treino                       # treino_div + matriz peça×corpo + G1
  python -m lia_neural.e21_cli dados_val                          # val_in, val_ood (exposto), val_gemeos
  python -m lia_neural.e21_cli preparar --conjunto C --parte i --partes n   # buracos de treino da EXPR-net (C: e18|e18_lac|div_lac)
  python -m lia_neural.e21_cli treinar_estrut --semente S         # DIV-P (arquitetura/protocolo do E20) em treino_div
  python -m lia_neural.e21_cli treinar_expr --conjunto C --semente S
  python -m lia_neural.e21_cli cont                               # CONT (contagem por papel) para N0 e N4
  python -m lia_neural.e21_cli avaliar --particao P [--parte i --partes n]
  python -m lia_neural.e21_cli analisar --fase val|teste
  python -m lia_neural.e21_cli congelar                           # λ do CONT, mínimo do GC, hashes (exige G2)
  python -m lia_neural.e21_cli dados_teste                        # só com congelamento íntegro e G2
"""
import argparse, glob, hashlib, json, os, pickle, random, re, resource, time

BASE = os.environ.get("LIA_E21_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e21")
E18 = os.path.expanduser("~/.lia/modelo-proprio/e18")
E20 = os.path.expanduser("~/.lia/modelo-proprio/e20")
DADOS18 = os.path.join(E18, "dados-v1")
DADOS = os.path.join(BASE, "dados")
CKPT18 = {1: os.path.join(E18, "piloto/P-s1/modelo.pt"), 2: os.path.join(E18, "piloto/P-s2/modelo.pt")}
N_TREINO_FAM, N_VAL_IN, N_VAL_OOD, N_VAL_PARES = 780, 15, 30, 6
N_TESTE, N_TESTE_PARES, MIN_TESTE_PARES = 20, 6, 3
K_PREP = 6
MIN_CELULA, MAX_TENT_TREINO = 100, 40000      # desvio D1 (E21.md §8.1)
N_ALVO, N_BASE_LAC = 6000, 4300
LAMBDAS = (0.0, 1.0, 2.0, 4.0, 8.0)
CONJUNTOS = ("e18", "e18_lac", "div_lac")
EXPR_DO_BRACO = {"A3": "e18", "A2": "e18_lac", "A4": "div_lac"}
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODIGO = ["lia_neural/e21_tarefas.py", "lia_neural/e21_buracos.py", "lia_neural/e21_pontuar.py", "lia_neural/e21_busca.py",
          "lia_neural/e21_cli.py", "../testes/modelo_proprio/teste_e21.py", "../docs/avaliacao/E21_resource_budget.md"]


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


def _vistos(incluir_e21=()):
    v = set()
    for d in (DADOS18, os.path.join(E20, "dados")):
        for p in glob.glob(os.path.join(d, "*.jsonl")):
            v |= {" ".join(t["tokens"]) for t in ler(p)}
    for n in incluir_e21:
        p = os.path.join(DADOS, n + ".jsonl")
        if os.path.exists(p):
            v |= {" ".join(t["tokens"]) for t in ler(p)}
    return v


def _gerar_familia(r, f, n, vistos, nome, lacuna=False, max_tent=None, abstratos=None):
    """abstratos: se dado (desvio D1, só no treino_div), no máximo 1 tarefa por forma abstrata (constantes -> C)"""
    from . import e21_tarefas as F
    ts, tent = [], 0
    max_tent = max_tent or n * 3000
    while len(ts) < n and tent < max_tent:
        tent += 1
        t, m = F.criar(r, f, r.choice([0, 1]), vistos, lacuna=lacuna)
        if t:
            if abstratos is not None:
                ab = _abstrair(t["tokens"])
                if ab in abstratos:
                    continue
                abstratos.add(ab)
            vistos.add(" ".join(t["tokens"])); t["particao"] = nome; t["familia_e21"] = F.nome(f); ts.append(t)
    return ts, tent


def _gerar_pares(r, f, n, vistos, nome, max_tent):
    from . import e21_tarefas as F
    out, tent = [], 0
    while len(out) < 2 * n and tent < max_tent:
        tent += 1
        t, m = F.criar(r, f, r.choice([0, 1]), vistos, lacuna=True)
        if not t:
            continue
        g = F.gemeo(r, t)
        if g is None or " ".join(g["tokens"]) in vistos:
            continue
        vistos.add(" ".join(t["tokens"])); vistos.add(" ".join(g["tokens"]))
        for x, y in ((t, g), (g, t)):
            x["particao"] = nome; x["familia_e21"] = F.nome(f); x["par"] = t["id"]; x["gemeo_id"] = y["id"]
        out += [t, g]
    return out, tent


def _abstrair(toks):
    return " ".join("C" if re.fullmatch(r"C\d+", x) else x for x in toks)


def cmd_dados_treino(a):
    from . import e21_tarefas as F
    r = random.Random(21001)
    vistos = _vistos()
    ts, info = [], {}
    abstratos = set()
    for f in F.FAM_TREINO:
        x, tent = _gerar_familia(r, f, N_TREINO_FAM, vistos, "treino_div", max_tent=MAX_TENT_TREINO, abstratos=abstratos)
        info[F.nome(f)] = {"tarefas": len(x), "tentativas": tent, "distintos_abstr": len({_abstrair(t["tokens"]) for t in x})}
        ts += x
        print(F.nome(f), info[F.nome(f)], flush=True)
    mat = F.matriz_peca_corpo(ts)
    pecas = ("guarda", "pos_if", "pre_var", "pos_call")
    corpos = ("acum", "mapa", "conta")
    cel = {"%s+%s" % (c, p): mat.get("%s+%s" % (c, p), 0) for c in corpos for p in pecas}
    g1 = {"cada_peca_3_corpos": all(sum(1 for c in corpos if cel["%s+%s" % (c, p)] > 0) == 3 for p in pecas),
          "celulas_min_%d" % MIN_CELULA: all(v >= MIN_CELULA for v in cel.values()),
          "distintos_90": all(v["distintos_abstr"] >= 0.9 * v["tarefas"] for v in info.values()),
          "familias_2mais_no_treino": sum(1 for t in ts if len(F.FAM_TREINO) and t["familia_e21"].count("+") >= 2 and not t["familia_e21"].endswith("simples"))}
    g1["passa"] = g1["cada_peca_3_corpos"] and g1["celulas_min_%d" % MIN_CELULA] and g1["distintos_90"] and g1["familias_2mais_no_treino"] == 0
    man = {"particoes": {"treino_div": _gravar("treino_div", ts)}, "familias": info, "matriz_pares": mat, "celulas": cel, "G1": g1}
    json.dump(man, open(os.path.join(DADOS, "manifesto_treino.json"), "w"), indent=1)
    print(json.dumps({"celulas": cel, "G1": g1}, indent=1))


def cmd_dados_val(a):
    from . import e21_tarefas as F
    r = random.Random(21002)
    vistos = _vistos(["treino_div"])
    man = {"particoes": {}, "familias": {}}
    for nome, fams, n in (("val_in", F.FAM_VAL_IN, N_VAL_IN), ("val_ood", F.FAM_VAL_OOD, N_VAL_OOD)):
        ts = []
        for f in fams:
            x, tent = _gerar_familia(r, f, n, vistos, nome)
            if len(x) < n:
                raise SystemExit("geração insuficiente %s %s" % (nome, F.nome(f)))
            ts += x
        man["particoes"][nome] = _gravar(nome, ts)
    ts = []
    for f in F.FAM_VAL_IN + F.FAM_VAL_OOD:
        x, tent = _gerar_pares(r, f, N_VAL_PARES, vistos, "val_gemeos", N_VAL_PARES * 4000)
        man["familias"][F.nome(f)] = {"pares": len(x) // 2, "tentativas": tent}
        ts += x
    man["particoes"]["val_gemeos"] = _gravar("val_gemeos", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_val.json"), "w"), indent=1)
    print(json.dumps(man, indent=1))


def _congelamento_ok():
    cg = os.path.join(BASE, "congelado.json")
    av = os.path.join(BASE, "analise_val.json")
    if not (os.path.exists(cg) and os.path.exists(av)):
        return "falta congelamento ou análise de validação"
    if not json.load(open(av)).get("G2_passa"):
        return "G2 não passou: o teste não é gerado (E21.md §6)"
    for arq, h in json.load(open(cg))["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e21_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(21003)
    vistos = _vistos(["treino_div", "val_in", "val_ood", "val_gemeos"])
    man = {"particoes": {}, "familias": {}}
    ts = []
    for f in F.FAM_TESTE:
        x, tent = _gerar_familia(r, f, N_TESTE, vistos, "teste", max_tent=N_TESTE * 6000)
        if len(x) < N_TESTE:
            raise SystemExit("geração insuficiente teste %s" % F.nome(f))
        ts += x
    man["particoes"]["teste"] = _gravar("teste", ts)
    ts = []
    for f in F.FAM_TESTE:
        x, tent = _gerar_pares(r, f, N_TESTE_PARES, vistos, "teste_gemeos", N_TESTE_PARES * 6000)
        man["familias"][F.nome(f)] = {"pares": len(x) // 2, "tentativas": tent, "no_G4": len(x) // 2 >= MIN_TESTE_PARES}
        ts += x
    man["particoes"]["teste_gemeos"] = _gravar("teste_gemeos", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps(man, indent=1))


# ------------------------------------------------------------------ preparação dos buracos de treino (EXPR-net, CONT)
def _tarefas_conjunto(conjunto):
    """ordem embaralhada fixa (21011); e18: as N_ALVO primeiras; *_lac: as N_BASE_LAC primeiras (cada uma vira tarefa forçada
    + gêmeo, e o conjunto é igualado a N_ALVO tarefas no treino)"""
    from . import e20_tarefas as E
    if conjunto.startswith("e18"):
        ts = [t for t in ler(os.path.join(DADOS18, "treino.jsonl")) if E.esboco_de_tokens(t["tokens"]) is not None]
    else:
        ts = ler(os.path.join(DADOS, "treino_div.jsonl"))
    random.Random(21011).shuffle(ts)
    return ts[:N_ALVO] if conjunto == "e18" else ts[:N_BASE_LAC]


def _prep_tarefa(g1, t, r, lac_alts=None):
    """-> lista de buracos pré-tokenizados (ver e21_pontuar.treinar_net) + buracos da referência [(papel, expr)]"""
    import torch
    from . import e17_dsl as D, e18_contrato as K, e18_modelo as M, e18_tarefas as T, e20_busca as S20, e20_tarefas as E
    from . import e21_buracos as H, e21_pontuar as Q
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ch = E.esboco_de_tokens(t["tokens"])
    sk = E.ESBOCOS[ch]
    g = torch.Generator().manual_seed(int(hashlib.sha256(("e21-prep|" + t["id"]).encode()).hexdigest()[:12], 16))
    fills = S20.preencher(g1, t, M.codificar(K.contrato_de(t, "parser"), t, None), sk, K_PREP, 1.0, g)
    ref = H.buracos(sk, t["tokens"])
    pp = Q.papeis(ch)
    refs = [(pp[i], ref[i]) for i in range(len(ref))]
    cs = H.candidatos(t, sk, fills) if fills else None
    if cs is None:
        return [], refs
    usar_ref = r.random() < 0.5
    ctx = ref if usar_ref else H.buracos(sk, fills[0])
    from array import array
    ctx_ids, ctx_se = Q.entrada_ctx(t), Q.entrada_ctx(t, True)
    out = []
    for i in range(len(ref)):
        duras = [x for x in (lac_alts or {}).get(i, []) if x != ref[i]]
        pool = [c for c in cs[i] if c != ref[i] and c not in duras]
        negs = duras[:Q.NEG_TREINO] + r.sample(pool, min(len(pool), Q.NEG_TREINO - min(len(duras), Q.NEG_TREINO)))
        cands, rot = [ref[i]], [1]
        for c in negs:
            tr_ref = Q.traco(t, sig, sk, ref, i, c)
            if tr_ref is None:
                continue
            if Q.acertos(tr_ref) == len(t["exemplos"]):
                prog = H.montar(sk, ref[:i] + [c] + ref[i + 1:])
                if T.equivalente(prog, t["tokens"], sig, random.Random("e21-prep-eq|" + t["id"]), n=100):
                    cands.append(c); rot.append(1)
                continue          # passa nos visíveis sem ser equivalente: ambíguo, fora da perda
            cands.append(c); rot.append(0)
        if 0 not in rot:
            continue
        seqs, cortes = [], []
        for c in cands:
            tr = Q.traco(t, sig, sk, ctx, i, c)
            seqs.append(Q.seq_candidato(pp[i], ch, c, tr)); cortes.append(Q.corte_sem_traco(ch, c))
        out.append({"id": t["id"], "par": t.get("par"), "chave": [ch[0], list(ch[1])], "i": i, "ctx": array("h", ctx_ids),
                    "ctx_se": array("h", ctx_se), "seqs": [array("h", q) for q in seqs], "corte": cortes, "rot": rot})
    return out, refs


def _alts_lacuna(t, sk):
    """candidatos duros (H2): as alternativas da lacuna, no buraco onde caem"""
    from . import e17_dsl as D, e17_tarefas as T17, e18_tarefas as T, e20_tarefas as E, e21_buracos as H
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    cam = t["lacuna_caminho"]
    x = ast
    for k in cam[:-1]:
        x = x[k]
    no = x[cam[-1]]
    if isinstance(no, str):
        v = int(no[1:])
        alts = ["C%d" % w for w in (range(2, 10) if 2 <= v <= 9 else range(0, 11)) if w != v]
    else:
        g = next(g for g in T._GRUPOS_LACUNA if no[0] in g)
        alts = [[o] + no[1:] for o in g if o != no[0]]
    ref = H.buracos(sk, t["tokens"])
    out = {}
    for al in alts:
        p = T17.serializar(T._subst(ast, cam, al))
        if not E._casa(sk, p):
            continue
        h = H.buracos(sk, p)
        for i in range(len(ref)):
            if h[i] != ref[i]:
                out.setdefault(i, []).append(h[i])
    return out


def cmd_preparar(a):
    import torch
    from . import e16_runtime as R, e19_ranking as Rk, e20_tarefas as E, e21_tarefas as F
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    dst = os.path.join(BASE, "prep", a.conjunto, "parte%d.pkl" % a.parte)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    ts = _tarefas_conjunto(a.conjunto)
    ts = ts[a.parte::a.partes][:a.limite or None]
    g1 = Rk._modelo(CKPT18[1])
    r = random.Random("e21-prep|%s|%d" % (a.conjunto, a.parte))
    buracos, refs, n_t, n_par, t0 = [], [], 0, 0, time.time()
    for k, t in enumerate(ts):
        itens = [t]
        if a.conjunto.endswith("_lac"):
            u = F.forcar_lacuna(r, t)
            if u is None:
                continue
            u["par"] = u["id"]
            g = F.gemeo(r, u)
            itens = [u]
            if g is not None:
                g["par"] = u["id"]; itens.append(g); n_par += 1
        for x in itens:
            sk = E.ESBOCOS[E.esboco_de_tokens(x["tokens"])]
            alts = _alts_lacuna(x, sk) if a.conjunto.endswith("_lac") else None
            bs, rf = _prep_tarefa(g1, x, r, alts)
            for b in bs:
                b["grupo"] = x.get("par") or x["id"]
            buracos += bs; refs.append({"id": x["id"], "grupo": x.get("par") or x["id"], "refs": rf}); n_t += 1
        if (k + 1) % 200 == 0:
            print("%d/%d %.0fs rss %d MB" % (k + 1, len(ts), time.time() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    pickle.dump({"buracos": buracos, "refs": refs, "tarefas": n_t, "pares": n_par}, open(dst, "wb"))
    os.chmod(dst, 0o444)
    print(json.dumps({"conjunto": a.conjunto, "parte": a.parte, "tarefas": n_t, "pares": n_par, "buracos": len(buracos),
                      "segundos": round(time.time() - t0), "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}))


def _carregar_prep(conjunto):
    ps = sorted(glob.glob(os.path.join(BASE, "prep", conjunto, "parte*.pkl")))
    if not ps:
        raise SystemExit("sem preparação de %s" % conjunto)
    d = [pickle.load(open(p, "rb")) for p in ps]
    return {"buracos": [b for x in d for b in x["buracos"]], "refs": [r for x in d for r in x["refs"]],
            "tarefas": sum(x["tarefas"] for x in d)}


def _igualar(prep, n_alvo, semente=21012):
    """subamostra por GRUPO (tarefa + gêmeo juntos) até n_alvo tarefas -> buracos"""
    grupos = {}
    for b in prep["buracos"]:
        grupos.setdefault(b["grupo"], []).append(b)
    chaves = sorted(grupos)
    random.Random(semente).shuffle(chaves)
    out, ids = [], set()
    for k in chaves:
        novos = {b["id"] for b in grupos[k]}
        if len(ids) + len(novos) > n_alvo:
            continue
        ids |= novos; out += grupos[k]
    return out, len(ids)


def cmd_treinar_estrut(a):
    import torch
    from . import e20_pecas as P
    torch.set_num_threads(a.threads)
    dst = os.path.join(BASE, "divp-s%d" % a.semente)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    os.makedirs(dst)
    m, info = P.treinar(ler(os.path.join(DADOS, "treino_div.jsonl")), a.semente, epocas=6, log=lambda s: print(s, flush=True))
    torch.save(m.state_dict(), os.path.join(dst, "modelo.pt"))
    info.update(semente=a.semente, sha256=_sha(os.path.join(dst, "modelo.pt")), rss_max_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    json.dump(info, open(os.path.join(dst, "treino.json"), "w"), indent=1)
    print(json.dumps(info))


def _n_alvo():
    """mesmo nº de tarefas (com buracos) para as três EXPR-net: min(N_ALVO, tarefas de cada conjunto)"""
    return min([N_ALVO] + [len({b["id"] for b in _carregar_prep(c)["buracos"]}) for c in CONJUNTOS])


def cmd_treinar_expr(a):
    import torch
    from . import e21_pontuar as Q
    torch.set_num_threads(a.threads)
    dst = os.path.join(BASE, "expr-%s-s%d" % (a.conjunto, a.semente))
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    prep = _carregar_prep(a.conjunto)
    n_alvo = _n_alvo()
    dados, n_t = _igualar(prep, n_alvo)
    del prep
    os.makedirs(dst)
    net, info = Q.treinar_net(dados, a.semente, log=lambda s: print(s, flush=True))
    torch.save(net.state_dict(), os.path.join(dst, "modelo.pt"))
    info.update(conjunto=a.conjunto, semente=a.semente, tarefas=n_t, n_alvo=n_alvo, sha256=_sha(os.path.join(dst, "modelo.pt")),
                positivos_medio=round(sum(sum(b["rot"]) for b in dados) / len(dados), 3),
                candidatos_medio=round(sum(len(b["rot"]) for b in dados) / len(dados), 2),
                rss_max_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    json.dump(info, open(os.path.join(dst, "treino.json"), "w"), indent=1)
    print(json.dumps(info))


def cmd_cont(a):
    """CONT de cada braço contado nas MESMAS tarefas da EXPR-net correspondente (N0: e18; N4: div_lac igualado)"""
    from . import e21_pontuar as Q
    n_alvo = _n_alvo()
    out = {}
    for nome, conj in (("N0", "e18"), ("N4", "div_lac")):
        prep = _carregar_prep(conj)
        ids = {b["id"] for b in _igualar(prep, n_alvo)[0]}
        c = Q.Cont([x for rf in prep["refs"] if rf["id"] in ids for x in rf["refs"]])
        out[nome] = c.estado()
        out[nome]["tarefas"] = len(ids)
    dst = os.path.join(BASE, "cont.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    json.dump(out, open(dst, "w"))
    os.chmod(dst, 0o444)
    print({k: (v["tarefas"], sum(v["n"].values())) for k, v in out.items()})


# ------------------------------------------------------------------ avaliação
def _carregar_sistemas(lam=None, so_val_lambda=False):
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_busca as B, e21_pontuar as Q
    gens = {s: Rk._modelo(CKPT18[s]) for s in (1, 2)}

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m

    def net(p):
        m = Q.ExprNet(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    e20p = {s: pecas(os.path.join(E20, "pecas-s%d" % s, "modelo.pt")) for s in (1, 2)}
    divp = {s: pecas(os.path.join(BASE, "divp-s%d" % s, "modelo.pt")) for s in (1, 2)}
    nets = {(b, s): net(os.path.join(BASE, "expr-%s-s%d" % (c, s), "modelo.pt")) for b, c in EXPR_DO_BRACO.items() for s in (1, 2)}
    nb18 = P.NB(ler(os.path.join(DADOS18, "treino.jsonl")))
    nbdiv = P.NB(ler(os.path.join(DADOS, "treino_div.jsonl")))
    cj = json.load(open(os.path.join(BASE, "cont.json")))
    S = []
    S.append(B.Sistema("uniforme", ("aleatorio",), ("uniforme",)))
    S.append(B.Sistema("centro", ("aleatorio",), ("centro",)))
    for s in (1, 2):
        S.append(B.Sistema("A0-s%d" % s, ("pecas", e20p[s]), ("gen", gens[s])))
        S.append(B.Sistema("A1-s%d" % s, ("pecas", divp[s]), ("gen", gens[s])))
        S.append(B.Sistema("A3-s%d" % s, ("pecas", e20p[s]), ("net", nets[("A3", s)])))
        S.append(B.Sistema("A2-s%d" % s, ("pecas", e20p[s]), ("net", nets[("A2", s)])))
        S.append(B.Sistema("A4-s%d" % s, ("pecas", divp[s]), ("net", nets[("A4", s)])))
        S.append(B.Sistema("A2-s%d-sem_ex" % s, ("pecas", e20p[s]), ("net", nets[("A2", s)]), sem_ex=True))
        S.append(B.Sistema("A4-s%d-sem_ex" % s, ("pecas", divp[s]), ("net", nets[("A4", s)]), sem_ex=True))
    lams = {"N0": LAMBDAS, "N4": LAMBDAS} if lam is None else {"N0": [lam["N0"]], "N4": [lam["N4"]]}
    for nome, nb in (("N0", nb18), ("N4", nbdiv)):
        for l in lams[nome]:
            c = Q.Cont.de_estado(dict(cj[nome], lam=l))
            suf = "" if lam is not None else "-l%g" % l
            S.append(B.Sistema(nome + suf, ("nb", nb), ("cont", c)))
            if nome == "N4":
                S.append(B.Sistema(nome + suf + "-sem_ex", ("nb", nb), ("cont", c), sem_ex=True))
    return gens, S


FIXO = ("A0-s1", "A0-s2", "A3-s1", "A3-s2", "A2-s1", "A2-s2", "A4-s1", "A4-s2")
CONTRAF = ("A0-s1", "A0-s2", "A3-s1", "A3-s2", "A2-s1", "A2-s2", "A4-s1", "A4-s2")


def _fixos(S):
    return [s for s in S if s.nome in FIXO or s.nome.startswith("N0") or (s.nome.startswith("N4") and "sem_ex" not in s.nome)]


def avaliar_tarefa(t, g1, S):
    from . import e20_tarefas as E, e21_busca as B
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["familia_e21"], "sistemas": {}, "fixo": {}}
    t0 = time.time()
    B.limpar_cache()
    fl = B.Fluxo(g1, t)
    reg.update(B.cobertura(fl))
    for s in S:
        t1 = time.time()
        reg["sistemas"][s.nome] = B.buscar(fl, s)
        reg["sistemas"][s.nome]["seg"] = round(time.time() - t1, 2)
    ch = E.esboco_de_tokens(t["tokens"])
    for s in _fixos(S):
        reg["fixo"][s.nome] = B.buscar(fl, s, esboco_fixo=ch)
    t1 = time.time()
    reg["componentes"] = B.componentes(fl, _fixos(S))
    reg["seg_comp"] = round(time.time() - t1, 2)
    reg["sondagens"] = fl.sondagens
    reg["seg_modelos"] = round(time.time() - t0, 2)
    # C0 (E20, inalterado), verificação com a semente do E21
    from . import e20_busca as S20
    t1 = time.time(); n = 0; res = {}
    for toks, _ch in S20.enumerar_c0(t, 500, 20.0):
        n += 1
        if S20.passa_visiveis(t, toks):
            ok = B.correto(t, toks)
            for o in (10, 50, 500):
                if n <= o:
                    res.setdefault(o, {"execucoes": n, "aceitou": True, "sucesso": ok})
            break
    for o in (10, 50, 500):
        res.setdefault(o, {"execucoes": min(n, o), "aceitou": False, "sucesso": False})
    reg["sistemas"]["C0"] = {"b%d" % o: v for o, v in res.items()}
    reg["seg_c0"] = round(time.time() - t1, 2)
    reg["seg_total"] = round(time.time() - t0, 2)
    return reg


def avaliar_par(t, g, g1, S):
    from . import e21_busca as B
    out = {"id": t["id"], "par": t["par"], "particao": t["particao"], "celula": t["familia_e21"]}
    B.limpar_cache()
    fl = B.Fluxo(g1, t)
    sis = [s for s in S if s.nome in CONTRAF or s.nome.startswith("N0") or (s.nome.startswith("N4") and "sem_ex" not in s.nome)]
    out["contrafactual"] = B.contrafactual(fl, g, sis)
    return out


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
    if teste and not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
        raise SystemExit("recusado: teste não gerado")
    if teste:
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
    # validação: todos os λ (a escolha é feita só em val_in, na análise); teste: o λ congelado
    lam = json.load(open(os.path.join(BASE, "congelado.json")))["lambda"] if teste else None
    ts = ler(os.path.join(DADOS, a.particao + ".jsonl"))
    ts = ts[a.parte::a.partes][:a.limite or None] if "gemeos" not in a.particao else ts
    gens, S = _carregar_sistemas(lam)
    regs, t0 = [], time.time()
    if "gemeos" in a.particao:
        por_id = {t["id"]: t for t in ts}
        ts2 = [t for t in ts][a.parte::a.partes][:a.limite or None]
        for i, t in enumerate(ts2):
            regs.append(avaliar_par(t, por_id[t["gemeo_id"]], gens[1], S))
    else:
        for i, t in enumerate(ts):
            regs.append(avaliar_tarefa(t, gens[1], S))
            if (i + 1) % 5 == 0:
                print("%d/%d %.0fs" % (i + 1, len(ts), time.time() - t0), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "lambda": lam, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise (pré-escrita; E21.md §6)
def _boot_itens(itens, n=10000, semente=0):
    """itens: [(família, diferença)] -> média em pp e IC95, bootstrap estratificado por família"""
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
    return {"dif_pp": round(100.0 * sum(sum(v) for v in por.values()) / N, 1), "ic95": [round(am[int(0.025 * n)], 1), round(am[int(0.975 * n) - 1], 1)],
            "n": N}


def _suc(r, s, onde="sistemas", k="b10"):
    return float(r[onde][s][k]["sucesso"])


def comparar(regs, a, b, onde="sistemas", k="b10", filtro=None):
    it = [(r["celula"], _suc(r, a, onde, k) - _suc(r, b, onde, k)) for r in regs
          if a in r[onde] and b in r[onde] and (filtro is None or filtro(r))]
    return _boot_itens(it)


def tabela(regs):
    sis = sorted({s for r in regs for s in r["sistemas"]})
    out = {}
    cob = [r for r in regs if r["cob_ref"]]
    for s in sis:
        x = {}
        for o in (10, 50):
            k = "b%d" % o
            x["sucesso@%d" % o] = sum(r["sistemas"][s][k]["sucesso"] for r in regs)
            x["falso_aceite@%d" % o] = sum(r["sistemas"][s][k]["aceitou"] and not r["sistemas"][s][k]["sucesso"] for r in regs)
            x["exec_medio@%d" % o] = round(sum(r["sistemas"][s][k]["execucoes"] for r in regs) / len(regs), 2)
        x["sucesso@10|cob"] = "%d/%d" % (sum(r["sistemas"][s]["b10"]["sucesso"] for r in cob), len(cob))
        if s != "C0":
            x["top1_estrut"] = sum(r["sistemas"][s]["top1"] == r["esboco_ref"] for r in regs)
            x["seg_medio"] = round(sum(r["sistemas"][s]["seg"] for r in regs) / len(regs), 2)
        x["por_familia@10"] = {f: "%d/%d" % (sum(r["sistemas"][s]["b10"]["sucesso"] for r in regs if r["celula"] == f), sum(1 for r in regs if r["celula"] == f))
                               for f in sorted({r["celula"] for r in regs})}
        out[s] = x
    fixo = {}
    for s in sorted({s for r in regs for s in r["fixo"]}):
        fixo[s] = {"sucesso@10": sum(r["fixo"][s]["b10"]["sucesso"] for r in regs),
                   "sucesso@10|cob": "%d/%d" % (sum(r["fixo"][s]["b10"]["sucesso"] for r in cob), len(cob))}
        comp = {}
        for r in regs:
            for cat, v in ((r.get("componentes") or {}).get(s) or {}).items():
                comp.setdefault(cat, []).extend(v)
        fixo[s]["componentes"] = {c: round(sum(v) / len(v), 3) for c, v in comp.items()}
    custo = {"cob_ref": "%d/%d" % (len(cob), len(regs)), "cob_ref_frac": round(len(cob) / len(regs), 3),
             "cob_por_familia": {f: "%d/%d" % (sum(r["cob_ref"] for r in regs if r["celula"] == f), sum(1 for r in regs if r["celula"] == f))
                                 for f in sorted({r["celula"] for r in regs})},
             "seg_medio": {k: round(sum(r[k] for r in regs) / len(regs), 2) for k in ("seg_modelos", "seg_comp", "seg_c0", "seg_total")},
             "seg_max": max(r["seg_total"] for r in regs), "sondagens_medio": round(sum(r["sondagens"] for r in regs) / len(regs))}
    return out, fixo, custo


def tabela_contraf(regs):
    sis = sorted({s for r in regs if r["contrafactual"] for s in r["contrafactual"]})
    out, comps = {}, {}
    for s in sis:
        rs = [r for r in regs if r["contrafactual"] and s in r["contrafactual"]]
        out[s] = {c: round(sum(r["contrafactual"][s][c] for r in rs) / len(rs), 3) for c in ("corretos", "sem", "trocados")}
        out[s]["n"] = len(rs)
        comps[s + "|corretos−sem"] = _boot_itens([(r["celula"], r["contrafactual"][s]["corretos"] - r["contrafactual"][s]["sem"]) for r in rs])
        comps[s + "|corretos−trocados"] = _boot_itens([(r["celula"], r["contrafactual"][s]["corretos"] - r["contrafactual"][s]["trocados"]) for r in rs])
    for s in (1, 2):
        a, b = "A2-s%d" % s, "A3-s%d" % s
        rs = [r for r in regs if r["contrafactual"] and a in r["contrafactual"]]
        comps["A2−A3-s%d|corretos" % s] = _boot_itens([(r["celula"], r["contrafactual"][a]["corretos"] - r["contrafactual"][b]["corretos"]) for r in rs])
    return out, comps


def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


G3_PARES = (("conta", "guarda"), ("mapa", "pre_var"))


def _tem_par(r):
    c = r["celula"].split("+")
    return any(c[0] == a and b in c[1:] for a, b in G3_PARES)


def cmd_analisar(a):
    R = {"fase": a.fase, "tabelas": {}, "fixo": {}, "custos": {}, "contrafactual": {}, "comparacoes": {}, "gates": {}}
    if a.fase == "val":
        normais, gem = ["val_in", "val_ood"], "val_gemeos"
    else:
        normais, gem = ["teste"], "teste_gemeos"
    regs = {}
    for p in normais:
        rg = _ler_aval(p)
        if rg:
            regs[p] = rg
            R["tabelas"][p], R["fixo"][p], R["custos"][p] = tabela(rg)
    rgm = _ler_aval(gem)
    if rgm:
        if a.fase == "teste":
            man = json.load(open(os.path.join(DADOS, "manifesto_teste.json")))["familias"]
            rgm = [r for r in rgm if man[r["celula"]]["no_G4"]]
        R["contrafactual"]["tabela"], R["contrafactual"]["comparacoes"] = tabela_contraf(rgm)
    lam = None
    if a.fase == "val" and "val_in" in regs:
        rg = regs["val_in"]; lam = {}
        for nome in ("N0", "N4"):
            cand = sorted({n for n in rg[0]["sistemas"] if n.startswith(nome + "-l") and "sem_ex" not in n})
            melhor = max(cand, key=lambda n: (sum(r["sistemas"][n]["b10"]["sucesso"] for r in rg), -float(n.split("-l")[1])))
            lam[nome] = float(melhor.split("-l")[1])
        R["lambda"] = lam
    for p, rg in regs.items():
        nomes = set(rg[0]["sistemas"])
        if lam is not None:
            n4, n0 = "N4-l%g" % lam["N4"], "N0-l%g" % lam["N0"]
        else:
            n4, n0 = "N4", "N0"
        for s in (1, 2):
            pares = [("A1-s{s}", "A0-s{s}"), ("A3-s{s}", "A0-s{s}"), ("A2-s{s}", "A3-s{s}"), ("A4-s{s}", "A0-s{s}"),
                     ("A4-s{s}", n4), ("A4-s{s}", "centro"), ("A4-s{s}", "C0"), ("A0-s{s}", n0), ("A4-s{s}", "A4-s{s}-sem_ex"),
                     ("A2-s{s}", "A2-s{s}-sem_ex")]
            for x, y in pares:
                if y is None:
                    continue
                x2, y2 = x.format(s=s), y.format(s=s)
                R["comparacoes"]["%s|%s−%s" % (p, x2, y2)] = comparar(rg, x2, y2)
            for x, y in (("A3-s{s}", "A0-s{s}"), ("A4-s{s}", "A0-s{s}")):
                x2, y2 = x.format(s=s), y.format(s=s)
                R["comparacoes"]["%s|fixo|%s−%s" % (p, x2, y2)] = comparar(rg, x2, y2, onde="fixo")
            R["comparacoes"]["%s|par_g3|A1-s%d−A0-s%d" % (p, s, s)] = comparar(rg, "A1-s%d" % s, "A0-s%d" % s, filtro=_tem_par)
    if a.fase == "val":
        rg = regs.get("val_in")
        g2 = {s: R["comparacoes"]["val_in|A4-s%d−A0-s%d" % (s, s)] for s in (1, 2)}
        R["gates"]["G2"] = {s: v["ic95"][0] >= -5.0 for s, v in g2.items()}
        cob_ood = R["custos"]["val_ood"]["cob_ref_frac"] if "val_ood" in R["custos"] else None
        R["GC_minimo"] = None if cob_ood is None else round(max(0.25, cob_ood - 0.10), 3)
        R["G2_passa"] = all(R["gates"]["G2"].values())
        json.dump({"G2_passa": R["G2_passa"], "G2": g2, "lambda": lam, "GC_minimo": R["GC_minimo"]},
                  open(os.path.join(BASE, "analise_val.json"), "w"), indent=1)
    else:
        cg = json.load(open(os.path.join(BASE, "congelado.json")))
        rg = regs["teste"]
        cob = R["custos"]["teste"]["cob_ref_frac"]
        R["gates"]["GC"] = {"cob_ref": cob, "minimo": cg["GC_minimo"], "passa": cob >= cg["GC_minimo"]}
        g3 = {}
        for s in (1, 2):
            rs = [r for r in rg if _tem_par(r)]
            top1 = sum(r["sistemas"]["A1-s%d" % s]["top1"] == r["esboco_ref"] for r in rs) / len(rs)
            c = R["comparacoes"]["teste|par_g3|A1-s%d−A0-s%d" % (s, s)]
            g3[s] = {"top1_A1": round(top1, 3), "top1_A0": round(sum(r["sistemas"]["A0-s%d" % s]["top1"] == r["esboco_ref"] for r in rs) / len(rs), 3),
                     "A1−A0": c, "passa": top1 >= 0.5 and c["ic95"][0] > 0}
        R["gates"]["G3"] = g3
        g4 = {}
        cp = R["contrafactual"].get("comparacoes", {})
        for s in (1, 2):
            x, y = cp.get("A2-s%d|corretos−sem" % s), cp.get("A2-s%d|corretos−trocados" % s)
            g4[s] = {"corretos−sem": x, "corretos−trocados": y,
                     "passa": bool(x and y and x["dif_pp"] >= 5 and x["ic95"][0] > 0 and y["dif_pp"] >= 5 and y["ic95"][0] > 0)}
        R["gates"]["G4"] = g4
        g5 = {}
        for s in (1, 2):
            c = R["comparacoes"]["teste|fixo|A3-s%d−A0-s%d" % (s, s)]
            cobr = [r for r in rg if r["cob_ref"]]
            cond = sum(r["fixo"]["A3-s%d" % s]["b10"]["sucesso"] for r in cobr) / max(1, len(cobr))
            g5[s] = {"A3−A0_fixo": c, "A3_fixo|cob": round(cond, 3), "passa": c["dif_pp"] >= 5 and c["ic95"][0] > 0 and cond >= 0.25}
        R["gates"]["G5"] = g5
        n4 = "N4"
        g6 = {}
        for s in (1, 2):
            c = R["comparacoes"]["teste|A4-s%d−%s" % (s, n4)]
            g6[s] = {"A4−N4": c, "passa": c["dif_pp"] >= 5 and c["ic95"][0] > 0}
        R["gates"]["G6"] = g6
        ordem = [("GC", R["gates"]["GC"]["passa"])] + [(g, all(v["passa"] for v in R["gates"][g].values())) for g in ("G3", "G4", "G5", "G6")]
        R["primeiro_reprovado"] = next((g for g, ok in ordem if not ok), None)
    nome = "analise_teste.json" if a.fase == "teste" else "analise_val_completa.json"
    json.dump(R, open(os.path.join(BASE, nome), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({"gates": R["gates"], "custos": R["custos"], "primeiro_reprovado": R.get("primeiro_reprovado"),
                      "lambda": R.get("lambda"), "GC_minimo": R.get("GC_minimo")}, indent=1, ensure_ascii=False))


def cmd_congelar(a):
    av = json.load(open(os.path.join(BASE, "analise_val.json")))
    if not av["G2_passa"]:
        raise SystemExit("recusado: G2 não passou")
    dst = os.path.join(BASE, "congelado.json")
    if os.path.exists(dst):
        raise SystemExit("recusado: já congelado")
    arqs = [os.path.normpath(os.path.join(REPO, c)) for c in CODIGO]
    arqs += [os.path.join(BASE, "divp-s%d" % s, "modelo.pt") for s in (1, 2)]
    arqs += [os.path.join(BASE, "expr-%s-s%d" % (c, s), "modelo.pt") for c in CONJUNTOS for s in (1, 2)]
    arqs += [os.path.join(BASE, "cont.json"), os.path.join(DADOS, "manifesto_treino.json"), os.path.join(DADOS, "manifesto_val.json")]
    arqs += [os.path.join(E20, "pecas-s%d" % s, "modelo.pt") for s in (1, 2)] + [CKPT18[1], CKPT18[2]]
    c = {"hashes": {p: _sha(p) for p in arqs}, "lambda": av["lambda"], "GC_minimo": av["GC_minimo"], "quando": time.strftime("%Y-%m-%d %H:%M:%S")}
    json.dump(c, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: c[k] for k in ("lambda", "GC_minimo", "quando")}))


def main():
    ap = argparse.ArgumentParser(prog="e21")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_treino", "dados_val", "dados_teste", "cont", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("preparar"); p.add_argument("--conjunto", choices=CONJUNTOS, required=True)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1)
    p.add_argument("--limite", type=int, default=0); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("treinar_estrut"); p.add_argument("--semente", type=int, required=True); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("treinar_expr"); p.add_argument("--conjunto", choices=CONJUNTOS, required=True)
    p.add_argument("--semente", type=int, required=True); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["val", "teste"], required=True)
    a = ap.parse_args()
    {"dados_treino": cmd_dados_treino, "dados_val": cmd_dados_val, "dados_teste": cmd_dados_teste, "preparar": cmd_preparar,
     "treinar_estrut": cmd_treinar_estrut, "treinar_expr": cmd_treinar_expr, "cont": cmd_cont, "avaliar": cmd_avaliar,
     "analisar": cmd_analisar, "congelar": cmd_congelar}[a.cmd](a)


if __name__ == "__main__":
    main()

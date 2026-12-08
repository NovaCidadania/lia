"""E18 trilha A: CLI — remedir_e17, dados, contrato, vazao, treinar, avaliar.
Nada aqui usa os repositórios externos, modelos de terceiros, dados baixados ou testes fechados; o teste final (células
reservadas ao teste) NÃO é gerado por este comando — só depois do congelamento, por `teste_final`, uma única vez."""
import argparse, json, os, random, resource, sys, time

from .e17_cli import _oraculo_tarefas, hash_lista, _sha

BASE = os.path.expanduser("~/.lia/modelo-proprio/e18")
DADOS = os.path.join(BASE, "dados-v1")
E17 = os.path.expanduser("~/.lia/modelo-proprio/e17")
MANUAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e18_manual.json")
N_TREINO = 3000        # por nível N1–N6
N_TREINO_CEL = 600     # por célula de treino do N7
P_LACUNA = 0.25        # tarefas extras com lacuna, proporção do treino
N_VAL = 30             # por nível N1–N6; N7: 5 por célula de treino (30)
N_FRASE = 10           # pares por nível (original + fraseado 2)
N_LAC = 10             # lacunas por nível
N_OOD_CEL = 40         # por célula do dev OOD
N_OOD_FRASE = 10       # por célula, fraseado 2 (pareado)
N_OOD_LAC = 10         # por célula, com lacuna
FRASES_TREINO = [0, 1]


# ------------------------------------------------------------------ diagnóstico do E17 (consumido; nunca promoção)
def cmd_remedir_e17(a):
    from . import e18_tarefas as T, e17_dsl as D
    out = {"nota": "diagnóstico pós-hoc sobre dados E17 já consumidos; não é promoção", "particoes": {}}
    aval = os.path.join(E17, "piloto", "aval")
    sis = {n[:-5]: {(r["id"], r["variante"]): r for r in json.load(open(os.path.join(aval, n)))["resultados"]}
           for n in sorted(os.listdir(aval))}
    for p in ("val_id", "ood_val"):
        ts = [json.loads(l) for l in open(os.path.join(E17, "dados-v1", p + ".jsonl"))]
        aud = {t["id"]: T.auditar_e17(t) for t in ts}
        disc = [t for t in ts if aud[t["id"]]["discriminante"]]
        r = random.Random(1717)
        res = {}
        for nome, d in sis.items():
            linhas = [d[(t["id"], "original")] for t in ts if (t["id"], "original") in d]
            if not linhas:
                continue
            ok_disc = eq_disc = 0
            for t in disc:
                x = d.get((t["id"], "original"))
                if x and x["estrito"]:
                    ok_disc += 1
                    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
                    eq_disc += T.equivalente(x["programa"], t["tokens"], sig, r)
            res[nome] = {"estrito_todas": sum(x["estrito"] for x in linhas), "n_todas": len(linhas),
                         "estrito_discriminantes": ok_disc, "equivalente_discriminantes": eq_disc, "n_discriminantes": len(disc)}
        out["particoes"][p] = {"tarefas": len(ts), "discriminantes": len(disc),
                               "por_idioma": {i: "%d/%d" % (sum(aud[t["id"]]["discriminante"] for t in ts if t["idioma"] == i),
                                                            sum(t["idioma"] == i for t in ts)) for i in sorted({t["idioma"] for t in ts}, key=str)},
                               "mutantes_outros_mortos": "%d/%d" % (sum(v["outros_mortos"] for v in aud.values()), sum(v["outros"] for v in aud.values())),
                               "sistemas": res}
    os.makedirs(BASE, exist_ok=True)
    p = os.path.join(BASE, "remedicao_e17.json")
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    json.dump(out, open(p, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(out, indent=1, ensure_ascii=False))


# ------------------------------------------------------------------ dados
def _gerar(r, n, nivel, frase, celula=None, lacuna=False, vistos=None, destino="treino", motivos=None, max_tent=None):
    from . import e18_tarefas as T
    out, tent = [], 0
    max_tent = max_tent or n * 200
    while len(out) < n and tent < max_tent:
        tent += 1
        fr = frase if isinstance(frase, int) else r.choice(frase)
        cel = celula if celula is None or isinstance(celula, tuple) else r.choice(celula)
        t, m = T.criar_tarefa(r, nivel, fr, T.T17.NOMES_A, celula=cel, lacuna=lacuna, vistos=vistos, destino=destino)
        if t is None:
            if motivos is not None:
                motivos[m] = motivos.get(m, 0) + 1
            continue
        if vistos is not None:
            vistos.add(" ".join(t["tokens"]))
        out.append(t)
    if len(out) < n:
        raise SystemExit("geração insuficiente: nível %s célula %s %d/%d" % (nivel, celula, len(out), n))
    return out


def _manual():
    """conjunto escrito à mão (formulações inéditas; não geradas pelos templates). Exemplos escolhidos pela mesma regra."""
    from . import e18_tarefas as T, e17_dsl as D
    spec = json.load(open(MANUAL))
    r = random.Random(1818)
    out, recusas = [], []
    for i, s in enumerate(spec["tarefas"]):
        sig = (tuple(s["tipos"]), s["ret"])
        toks = s["programa"].split()
        if T.canon(toks) != toks or not D.valido(toks, *sig):
            recusas.append((i, "programa inválido ou não canônico")); continue
        ast = D.analisar(toks, *sig)
        vis, ocu, info = T.escolher_exemplos(r, ast, sig)
        if vis is None:
            recusas.append((i, info)); continue
        outs = [D.executar(ast, x) for x in vis]
        nomes = {"P%d" % (j + 1): n for j, n in enumerate(s["params"])}
        nomes.update(s.get("locais", {}))
        t = T.montar(r, s["nivel"], toks, sig, vis, outs, ocu, None, 0, None, nomes=nomes)
        t.update({"pedido": s["pedido"], "frase": None, "variante": "manual", "id": "M%02d|%s" % (i, t["id"]),
                  "celula": s.get("celula"), "pares": sorted("%s+%s" % p for p in T.pares(ast)), "mutacao": info})
        out.append(t)
    return out, recusas


def cmd_dados(a):
    from . import e18_tarefas as T, e18_contrato as K
    if os.path.exists(DADOS):
        raise SystemExit("recusado: %s já existe" % DADOS)
    os.makedirs(DADOS + ".parcial", exist_ok=True)
    r = random.Random(18)
    man = {"versao": T.VERSAO, "contrato": K.VERSAO, "criado": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "semente": 18,
           "celulas": {"%s+%s" % c: p for c, p in T.CELULAS.items()}, "particoes": {}, "geracao": {}}
    vistos = set()
    P = {k: [] for k in ("val_id", "val_frase", "val_lacuna", "ood_dev", "ood_dev_frase", "ood_dev_lacuna", "val_ids_novos")}
    mot = {}
    for nv in range(1, 8):
        cel = T.CELULAS_TREINO if nv == 7 else None
        if nv == 7:
            vi = []
            for c in T.CELULAS_TREINO:
                vi += _gerar(r, N_VAL // len(T.CELULAS_TREINO), 7, FRASES_TREINO, c, vistos=vistos, motivos=mot)
        else:
            vi = _gerar(r, N_VAL, nv, FRASES_TREINO, vistos=vistos, motivos=mot)
        P["val_id"] += vi
        fr = _gerar(r, N_FRASE, nv, FRASES_TREINO, cel, vistos=vistos, motivos=mot)
        for t in fr:
            t["variante"] = "par_original"; t["id"] += "|par"
            P["val_frase"] += [t, T.variante(r, t, "frase_nova")]
        P["val_lacuna"] += _gerar(r, N_LAC, nv, FRASES_TREINO, cel, lacuna=True, vistos=vistos, motivos=mot)
    for t in P["val_id"]:
        P["val_ids_novos"].append(T.variante(r, t, "ids_novos"))
    for c in T.CELULAS_DEV:
        ts = _gerar(r, N_OOD_CEL, 7, FRASES_TREINO, c, vistos=vistos, destino="dev", motivos=mot)
        P["ood_dev"] += ts
        P["ood_dev_frase"] += [T.variante(r, t, "frase_nova") for t in ts[:N_OOD_FRASE]]
        P["ood_dev_lacuna"] += _gerar(r, N_OOD_LAC, 7, FRASES_TREINO, c, lacuna=True, vistos=vistos, destino="dev", motivos=mot)
    man["geracao"]["validacao_descartes"] = mot
    manual, recusas = _manual()
    man["manual"] = {"tarefas": len(manual), "recusas": recusas, "spec_sha256": _sha(MANUAL)}
    P["manual"] = manual
    vistos |= {" ".join(t["tokens"]) for t in manual}
    treino = []
    for nv in range(1, 8):
        t0, m2 = time.time(), {}
        if nv == 7:
            ts = []
            for c in T.CELULAS_TREINO:
                ts += _gerar(r, N_TREINO_CEL, 7, FRASES_TREINO, c, vistos=vistos, motivos=m2)
            n_lac = int(P_LACUNA * N_TREINO_CEL * len(T.CELULAS_TREINO))
            ts += _gerar(r, n_lac, 7, FRASES_TREINO, T.CELULAS_TREINO, lacuna=True, vistos=None, motivos=m2)
        else:
            ts = _gerar(r, N_TREINO, nv, FRASES_TREINO, vistos=vistos, motivos=m2)
            ts += _gerar(r, int(P_LACUNA * N_TREINO), nv, FRASES_TREINO, lacuna=True, vistos=None, motivos=m2)
        man["geracao"]["treino_N%d" % nv] = {"tarefas": len(ts), "descartes": m2, "segundos": round(time.time() - t0, 1)}
        print("treino N%d %d %.0fs" % (nv, len(ts), time.time() - t0), flush=True)
        treino += ts
    # lacunas do treino não podem repetir programas da validação (vistos=None acima só desliga a deduplicação interna)
    val_toks = set()
    for k, ts in P.items():
        val_toks |= {" ".join(t["tokens"]) for t in ts}
    treino = [t for t in treino if " ".join(t["tokens"]) not in val_toks]
    aud = {"divergencias_oraculo": {}}
    for k, ts in P.items():
        aud["divergencias_oraculo"][k] = _oraculo_tarefas(ts)
    amostra = random.Random(1).sample(treino, 1000)
    aud["divergencias_oraculo"]["treino_amostra_1000"] = _oraculo_tarefas([dict(t) for t in amostra])
    tok = lambda ts: {" ".join(t["tokens"]) for t in ts}  # noqa: E731
    aud["sobreposicao_programas_treino"] = {k: len(tok(treino) & tok(v)) for k, v in P.items()}
    par_tr = set()
    for t in treino:
        par_tr |= set(t["pares"])
    aud["pares_dev_ou_teste_no_treino"] = sorted(p for p in par_tr if T.CELULAS.get(tuple(p.split("+"))) in ("dev", "teste"))
    aud["pares_no_treino"] = sorted(par_tr)
    aud["pares_teste_no_dev"] = sum(any(T.CELULAS.get(tuple(p.split("+"))) == "teste" for p in t["pares"]) for k in ("ood_dev", "ood_dev_frase", "ood_dev_lacuna") for t in P[k])
    aud["frase_2_no_treino"] = sum(t["frase"] == 2 for t in treino)
    aud["nomes_B_no_treino"] = sum(any(n in T.T17.NOMES_B for n in t["assinatura"]["params"]) for t in treino)
    aud["mutacao"] = {}
    for k, ts in list(P.items()) + [("treino", treino)]:
        ms = [t["mutacao"] for t in ts]
        aud["mutacao"][k] = {"relevantes_mortos_ocultos": "%d/%d" % (sum(m["relevantes_mortos_ocultos"] for m in ms), sum(m["mutantes_relevantes"] for m in ms)),
                             "relevantes_mortos_visiveis": "%d/%d" % (sum(m["relevantes_mortos_visiveis"] for m in ms), sum(m["mutantes_relevantes"] for m in ms)),
                             "outros_mortos_ocultos": "%d/%d" % (sum(m["outros_mortos_ocultos"] for m in ms), sum(m["outros"] for m in ms))}
    man["auditoria"] = aud
    for k, ts in list(P.items()) + [("treino", treino)]:
        man["particoes"][k + ".jsonl"] = _gravar(k + ".jsonl", ts)
    man["teste_final"] = "NÃO gerado: só depois do congelamento e se o piloto passar (E18.md §8)"
    json.dump(man, open(os.path.join(DADOS + ".parcial", "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    os.rename(DADOS + ".parcial", DADOS)
    for n in os.listdir(DADOS):
        os.chmod(os.path.join(DADOS, n), 0o444)
    print(json.dumps({k: v for k, v in man.items() if k != "geracao"}, indent=1, ensure_ascii=False))


def _gravar(nome, ts):
    p = os.path.join(DADOS + ".parcial", nome)
    with open(p, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    return {"tarefas": len(ts), "sha256": _sha(p), "hash_lista": hash_lista(ts)}


def ler(nome):
    man = json.load(open(os.path.join(DADOS, "manifesto.json")))
    ts = [json.loads(l) for l in open(os.path.join(DADOS, nome))]
    if hash_lista(ts) != man["particoes"][nome]["hash_lista"]:
        raise SystemExit("dados %s não conferem com o manifesto" % nome)
    return ts


# ------------------------------------------------------------------ parser/binder isolados
def cmd_contrato(a):
    from . import e18_contrato as K
    out = {}
    for nome in ("val_id", "val_ids_novos", "val_frase", "val_lacuna", "ood_dev", "ood_dev_frase", "ood_dev_lacuna", "manual"):
        ts = ler(nome + ".jsonl")
        av = [K.avaliar(t) for t in ts]
        out[nome] = {"n": len(ts), "n0_binder_mencoes_ouro": sum(K.binder_com_mencoes_ouro(t) for t in ts),
                     "parser_ok": sum(x["parser_ok"] for x in av), "binder_ok": sum(x["binder_ok"] for x in av),
                     "texto_ligado_ok": sum(x["texto_ok"] for x in av),
                     "falhas": [{"id": t["id"], "pedido": t["pedido"], **x} for t, x in zip(ts, av) if not x["binder_ok"]][:10]}
    p = os.path.join(BASE, "contrato.json")
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    json.dump(out, open(p, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "falhas"} for k, v in out.items()}, indent=1))


# ------------------------------------------------------------------ vazão e treino
def _exemplos(semente):
    from . import e18_modelo as M, e18_contrato as K
    tr = M.exemplos_treino(ler("treino.jsonl"), semente)
    va = [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler("val_id.jsonl")]
    return tr, va


def cmd_vazao(a):
    from . import e18_modelo as M, e17_modelo as M17
    import shutil
    p = os.path.join(BASE, "vazao.json")
    if os.path.exists(p):
        raise SystemExit("recusado: vazao.json existe")
    tr, va = _exemplos(1)
    meta = M.treinar(os.path.join(BASE, "vazao-tmp"), tr, va[:64], semente=99, minutos=a.segundos / 60, min_passos=0, aval_cada=10 ** 9)
    out = {"passos": meta["passos"], "segundos": a.segundos, "passos_por_s": meta["passos"] / a.segundos, "exemplos_treino": len(tr),
           "parametros": meta["parametros"], "medido": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "rss_mb": M17._rss()}
    shutil.rmtree(os.path.join(BASE, "vazao-tmp"), ignore_errors=True)
    json.dump(out, open(p, "w"), indent=1)
    print(json.dumps(out))


def cmd_treinar(a):
    from . import e18_modelo as M
    if os.path.exists(a.saida):
        raise SystemExit("recusado: %s existe" % a.saida)
    tr, va = _exemplos(a.semente)
    os.makedirs(a.saida)
    log = open(os.path.join(a.saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"exemplos_treino": len(tr), "exemplos_val": len(va), "semente": a.semente, "pid": os.getpid(), "minutos": a.minutos,
                  "min_passos": a.min_passos}))
    meta = M.treinar(a.saida, tr, va, semente=a.semente, minutos=a.minutos, min_passos=a.min_passos, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


# ------------------------------------------------------------------ episódio e avaliação
def verificar(t, cand):
    from . import e17_dsl as D, e17_oraculo as O
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    src = D.para_python(D.analisar(cand, *sig), t["assinatura"]["params"], "f")
    r = O.executar_lote([{"codigo": src, "chamadas": [e[0] for e in t["exemplos"]] + t["ocultos"]}], timeout=60)[0]
    esp = [e[1] for e in t["exemplos"]] + t["esperados_ocultos"]
    n = len(t["exemplos"])
    ok = [s == "OK" and O.igual(rep, e) for (s, rep), e in zip(r, esp)]
    return all(ok[:n]), all(ok[n:]), src


def episodio(t, prop, orcamento=10, tempo=60.0):
    from . import e17_dsl as D, e17_modelo as M17, e18_tarefas as T
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    m = {"id": t["id"], "nivel": t["nivel"], "familia": t["familia"], "estrutura": t["estrutura"], "variante": t["variante"],
         "celula": t.get("celula"), "lacuna": t.get("lacuna"), "propostas": 0, "invalidas": 0, "execucoes": 0, "executou_sem_erro": False,
         "visiveis_ok": False, "estrito": False, "equivalente": False, "seg_modelo": 0.0, "seg_total": 0.0, "chamadas": 0,
         "programa": None, "primeiro": None}
    t0 = time.time()
    fb, tentadas, fila, fila_de, vazias = None, set(), [], None, 0
    while m["execucoes"] < orcamento and time.time() - t0 < tempo:
        chave = None if fb is None else json.dumps(fb["prog"])
        if fila_de != chave or not fila:
            ta = time.time()
            ops = prop(t, fb)
            m["seg_modelo"] += time.time() - ta; m["chamadas"] += 1
            fila = [o for o in ops if tuple(o) not in tentadas]; fila_de = chave
            if not fila:
                vazias += 1
                if vazias >= 3:
                    break
                continue
            vazias = 0
        cand = fila.pop(0); tentadas.add(tuple(cand)); m["propostas"] += 1
        if m["primeiro"] is None:
            m["primeiro"] = cand
        if not D.valido(cand, *sig):
            m["invalidas"] += 1; continue
        m["execucoes"] += 1
        r = M17.executar_fb(cand, t)
        if all(s is not None for s in r["saidas"]):
            m["executou_sem_erro"] = True
        if r["ok"]:
            m["visiveis_ok"] = True
            ov, oo, src = verificar(t, cand)
            m["estrito"], m["programa"] = ov and oo, cand
            if m["estrito"]:
                m["equivalente"] = T.equivalente(cand, t["tokens"], sig, random.Random(t["id"]))
            break
        fb = r
    m["seg_total"] = round(time.time() - t0, 3)
    return m


def _propositor_copia(treino, k=200):
    """cópia do programa de treino de texto ligado mais parecido (Jaccard de tokens), mesma assinatura"""
    from . import e18_contrato as K, e18_modelo as M
    por_sig = {}
    for x in treino:
        c = K.contrato_ouro(x)
        por_sig.setdefault((tuple(x["assinatura"]["tipos"]), x["assinatura"]["ret"]), []).append((set(M.tokens_texto(c["texto_ligado"])), x["tokens"]))
    cache = {}

    def prop(t, fb):
        if t["id"] not in cache:
            q = set(M.tokens_texto(K.contrato_ouro(t)["texto_ligado"]))
            cs = por_sig.get((tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"]), [])
            cs = sorted(cs, key=lambda c: -len(q & c[0]) / max(1, len(q | c[0])))[:k]
            cache[t["id"]] = [c[1] for c in cs]
        return cache[t["id"]]
    return prop


def _propositor(a):
    from . import e17_tarefas as T17
    s = a.sistema
    if s == "enumeracao":
        return T17.propositor_enumeracao(a.orcamento * 3), None
    if s == "enumeracao50":
        return T17.propositor_enumeracao(a.orcamento * 50 * 3), None
    if s == "templates":
        return T17.propositor_templates(ler("treino.jsonl")), None
    if s == "copia":
        return _propositor_copia(ler("treino.jsonl")), None
    from . import e18_modelo as M
    import torch
    torch.set_num_threads(a.threads)
    if s == "aleatorio":
        torch.manual_seed(a.semente); modelo = M.Prior(); modelo.eval()
    else:
        modelo = M.carregar(s)
    medir = {}
    p = M.propositor(modelo, a.contrato, k=4, sem_pedido=a.ablacao == "sem_pedido", sem_exemplos=a.ablacao == "sem_exemplos",
                     sem_feedback=a.ablacao == "sem_feedback", semente=a.semente, medir_fb=medir)
    return p, medir


def cmd_avaliar(a):
    from . import e16_runtime as R
    R.instalar_sigterm()
    if os.path.exists(a.saida):
        raise SystemExit("recusado: %s existe" % a.saida)
    ts = []
    for nome in a.particoes:
        if "teste" in nome:
            raise SystemExit("o piloto não usa partição de teste")
        for t in ler(nome + ".jsonl"):
            t["particao"] = nome
            ts.append(t)
    prop, medir = _propositor(a)
    if a.orcamento_mult:
        a.orcamento *= a.orcamento_mult
    res, t0 = [], time.time()
    for i, t in enumerate(ts):
        x = episodio(t, prop, a.orcamento, a.tempo)
        x["particao"] = t["particao"]
        res.append(x)
        if (i + 1) % 25 == 0:
            print("%d/%d estrito=%d seg=%.0f" % (i + 1, len(ts), sum(y["estrito"] for y in res), time.time() - t0), flush=True)
    if medir is not None:
        for x in res:
            if x["id"] in medir:
                x["fb_muda_escolha"] = medir[x["id"]]["muda"]
    out = {"sistema": a.sistema, "contrato": a.contrato, "ablacao": a.ablacao, "orcamento": a.orcamento, "tempo": a.tempo,
           "particoes": a.particoes, "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "resultados": res}
    os.makedirs(os.path.dirname(a.saida), exist_ok=True)
    json.dump(out, open(a.saida, "w"), indent=1, ensure_ascii=False)
    print(json.dumps({"n": len(res), "estrito": sum(x["estrito"] for x in res), "equivalente": sum(x["equivalente"] for x in res)}))


def bootstrap(a_res, b_res, estrato="estrutura", n=10000, semente=0, metrica="equivalente"):
    """bootstrap pareado: reamostra tarefas DENTRO de cada estrato (célula no OOD) ou clusters (estrutura) — ver E18.md §6"""
    bi = {(r["id"], r["particao"]): r for r in b_res}
    por = {}
    for r in a_res:
        k = (r["id"], r["particao"])
        if k in bi:
            por.setdefault(r[estrato], []).append(float(r[metrica]) - float(bi[k][metrica]))
    if not por:
        return None
    rr = random.Random(semente)
    tot = sum(sum(v) for v in por.values()); N = sum(len(v) for v in por.values())
    am = []
    if estrato == "celula":
        for _ in range(n):
            s = 0.0
            for v in por.values():
                s += sum(v[rr.randrange(len(v))] for _ in v)
            am.append(100.0 * s / N)
    else:
        cls = list(por)
        for _ in range(n):
            cs = [cls[rr.randrange(len(cls))] for _ in cls]
            s2 = sum(sum(por[c]) for c in cs); k2 = sum(len(por[c]) for c in cs)
            am.append(100.0 * s2 / k2)
    am.sort()
    return {"dif_pp": round(100.0 * tot / N, 1), "ic95": [round(am[int(0.025 * n)], 1), round(am[int(0.975 * n) - 1], 1)],
            "estratos": len(por), "tarefas": N, "por_estrato_pp": {k: round(100.0 * sum(v) / len(v), 1) for k, v in por.items()} if estrato == "celula" else None}


def main():
    ap = argparse.ArgumentParser(prog="e18")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("remedir_e17"); sp.add_parser("dados"); sp.add_parser("contrato")
    p = sp.add_parser("vazao"); p.add_argument("--segundos", type=float, default=180)
    p = sp.add_parser("treinar"); p.add_argument("--semente", type=int, required=True); p.add_argument("--minutos", type=float, required=True)
    p.add_argument("--min-passos", type=int, required=True); p.add_argument("--saida", required=True)
    p = sp.add_parser("avaliar")
    p.add_argument("--sistema", required=True); p.add_argument("--contrato", choices=["ouro", "parser"], default="ouro")
    p.add_argument("--ablacao", choices=["sem_pedido", "sem_exemplos", "sem_feedback"])
    p.add_argument("--particoes", nargs="+", required=True); p.add_argument("--orcamento", type=int, default=10)
    p.add_argument("--orcamento-mult", type=int, default=0); p.add_argument("--tempo", type=float, default=60.0)
    p.add_argument("--semente", type=int, default=1); p.add_argument("--threads", type=int, default=2); p.add_argument("--saida", required=True)
    a = ap.parse_args()
    {"remedir_e17": cmd_remedir_e17, "dados": cmd_dados, "contrato": cmd_contrato, "vazao": cmd_vazao, "treinar": cmd_treinar,
     "avaliar": cmd_avaliar}[a.cmd](a)


if __name__ == "__main__":
    main()

"""CLI do E9 (seleção de ações de edição composicionais). Ver docs/avaliacao/E9.md.
  python -m lia_neural.e9_cli dados     --saida DIR
  python -m lia_neural.e9_cli treinar   --dados DIR --saida DIR --semente K --variante completo|sem_texto|sem_estado
  python -m lia_neural.e9_cli regras    --dados DIR --saida ARQ --semente K
  python -m lia_neural.e9_cli dev       --dados DIR --grupo comum|1|2 [--p DIR_P --pt DIR_sem_texto --pe DIR_sem_estado --k ARQ] --cache DIR --saida JSON
  python -m lia_neural.e9_cli juntar    --dev-dir DIR --dados DIR
  python -m lia_neural.e9_cli portao    --dev-dir DIR
  python -m lia_neural.e9_cli congelar  --dados DIR --dev-dir DIR --p P1 P2 --pt T1 T2 --pe E1 E2 --k K1 K2 --saida PROT   (só se o portão passou)
  python -m lia_neural.e9_cli avaliar   --protocolo PROT --grupo comum|1|2 --saida DIR/{comum,s1,s2}                          (uma vez)
  python -m lia_neural.e9_cli relatorio --protocolo PROT --teste-dir DIR"""
import argparse, collections, hashlib, json, os, resource, sys, time

MISTURA_TREINO = {"pares": 45, "uma": 200, "duas": 180, "distrator": 110, "contraditorio": 60, "insuficiente": 55, "fora_escopo": 55}
MISTURA_DEV = {"pares": 38, "uma": 50, "duas": 60, "distrator": 25, "contraditorio": 15, "insuficiente": 13, "fora_escopo": 12}
MISTURA_OOD = {"duas": 100}


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(caminho):
    return hashlib.sha256(open(caminho, "rb").read()).hexdigest()


def _ler(d, k):
    return [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))]


def _hash_part(v):
    return hashlib.sha256("\n".join(json.dumps(t, sort_keys=True, ensure_ascii=False) for t in v).encode()).hexdigest()


def _bloco(args):
    from . import e9_tarefas as T
    part, semente, bloco, mistura, pares = args
    return T.gerar_bloco(part, semente, bloco, mistura, pares)


def conferir_tarefa(t):
    """referência passa em tudo; o código com defeito falha em algum visível; o plano-ouro (edição) reproduz a referência e é válido;
    em `duas`, cada conserto sozinho ainda falha num visível"""
    from . import e5_programas as P, e9_tarefas as T
    erros = []
    todos = t["visivel"] + t["oculto"]
    if any(P.executar(t["ref"], t["nome"], a) != e for a, e in todos):
        erros.append("referência falha")
    if all(P.executar(t["fonte"], t["nome"], a) == e for a, e in t["visivel"]):
        erros.append("defeito passa nos visíveis")
    sts = T.sitios(t["fonte"])
    ok, mot = T.validar_plano(t["plano_ouro"], sts)
    if not ok:
        erros.append("plano-ouro inválido: %s" % mot)
    elif t["plano_ouro"]["decisao"] == "editar":
        if T.aplicar_plano(t["fonte"], sts, t["plano_ouro"]) != t["ref"]:
            erros.append("plano-ouro não reproduz a referência")
        if t["tipo"] == "duas":
            for e in t["plano_ouro"]["edicoes"]:
                src = T.aplicar_plano(t["fonte"], sts, {"decisao": "editar", "edicoes": [e]})
                if all(P.executar(src, t["nome"], a) == x for a, x in t["visivel"]):
                    erros.append("um conserto sozinho já passa")
    if t.get("par_ouro") and not T.validar_plano(t["par_ouro"], sts)[0]:
        erros.append("plano do par inválido")
    return erros


def atalhos(ts):
    """quanto é previsível sem ler o pedido / sem estado: decisões, classes, e se o sítio-ouro é o 1º sítio que casa com os nomes citados"""
    import re
    from . import e9_tarefas as T
    casa = n = 0
    for t in ts:
        if t["plano_ouro"]["decisao"] != "editar" or t["tipo"] == "duas":
            continue
        sts = T.sitios(t["fonte"])
        nomes = set(re.findall(r"[A-Za-z_]\w*", t["instrucao"]))
        cand = [s for s in sts if {s["esq"], s["dir"]} - {None} and ({s["esq"], s["dir"]} - {None}) <= nomes]
        n += 1; casa += bool(cand) and cand[0]["i"] == t["plano_ouro"]["edicoes"][0]["sitio"]
    return {"tipos": dict(collections.Counter(t["tipo"] for t in ts)), "classes": dict(collections.Counter(t["classes"] for t in ts)),
            "decisoes": dict(collections.Counter(t["plano_ouro"]["decisao"] for t in ts)),
            "sitios_medio": round(sum(t["n_sitios"] for t in ts) / max(1, len(ts)), 1),
            "sitio_ouro_e_o_primeiro_que_casa_nomes_pct": round(100.0 * casa / max(1, n), 1)}


# ------------------------------------------------------------------ sistemas e avaliação
def _sistemas(grupo, dados, p=None, pt=None, pe=None, k_arq=None):
    from . import e9_modelo as MO
    if grupo == "comum":
        freq = MO.tabela_frequencia(_ler(dados, "treino"))
        return {"busca": MO.busca(freq), "aleatorio": MO.aleatorio, "exaustiva": None, "ouro": None}, {"busca": None, "aleatorio": None}
    k = int(grupo)
    pl, _ = MO.carregar(os.path.join(p, "planos.pt"))
    plt, _ = MO.carregar(os.path.join(pt, "planos.pt"))
    ple, _ = MO.carregar(os.path.join(pe, "planos.pt"))
    kk = MO.Regras(json.load(open(k_arq)))
    sis = {"P%d" % k: pl.propor, "P%d_sem_texto" % k: plt.propor, "P%d_sem_estado" % k: ple.propor, "K%d" % k: kk.propor}
    rk = {"P%d" % k: pl.ranking, "P%d_sem_texto" % k: plt.ranking, "P%d_sem_estado" % k: ple.ranking, "K%d" % k: kk.ranking}
    return sis, rk


def _exaustiva(t, dir_cache):
    """teto com orçamento desigual: primeiro plano do pool (únicas, depois pares) que passa nos visíveis; depois o mesmo verificador"""
    from . import e9_runtime as RT, e9_tarefas as T
    t0 = time.time()
    ctx = RT.contexto(t); sts = T.sitios(ctx["fonte"]); tab = RT.Tabela(ctx, sts, dir_cache)
    esc, n = None, 0
    for k in tab.d["pool"]:
        n += 1
        if tab.passa_visiveis(tab.d["planos"][k]):
            esc = json.loads(k); break
    if esc is None:
        return {"decisao": "abstem", "motivo": "nada_passa", "plano": None, "fonte": None, "primeiro_plano": None, "tentativas": n, "invalidos": 0,
                "propostas": n, "segundos": round(time.time() - t0, 3)}
    plano = {"decisao": "editar", "edicoes": [{"sitio": s, "valor": v} for s, v in esc["edicoes"]]}
    ok, ev = tab.verificar(plano)
    return {"decisao": "verificada" if ok else "so_visiveis", "motivo": ev["motivo"], "plano": plano, "fonte": T.aplicar_plano(ctx["fonte"], sts, plano),
            "primeiro_plano": plano, "tentativas": n, "invalidos": 0, "propostas": n, "segundos": round(time.time() - t0, 3)}


def _avaliar_sistema(ts, nome, propor, dir_estado, dir_cache):
    from . import e9_runtime as RT
    if nome in ("exaustiva", "ouro"):
        out = []
        for t in ts:
            d = _exaustiva(t, dir_cache) if nome == "exaustiva" else RT.resolver(t, nome, lambda v, t=t: [t["plano_ouro"]], dir_estado, dir_cache)
            esp = RT.ESPERADO[t["tipo"]]
            ok = RT.oraculo(t, d["fonte"]) if d["decisao"] == "verificada" else False
            suc = (d["decisao"] == "verificada" and ok) if esp == "editar" else d["decisao"] == esp
            out.append({"id": t["id"], "tipo": t["tipo"], "familia": t["familia"], "classes": t["classes"], "composicao": t.get("composicao"),
                        "decisao": d["decisao"], "motivo": d["motivo"], "sucesso": suc, "oraculo_ok": ok,
                        "falso_oraculo": esp == "editar" and d["decisao"] == "verificada" and not ok, "indevido": esp != "editar" and d["decisao"] == "verificada",
                        "tentativas": d["tentativas"], "invalidos": d["invalidos"], "propostas": d["propostas"], "primeiro_plano": d["primeiro_plano"],
                        "plano": d["plano"], "segundos": d["segundos"]})
        return out
    return RT.avaliar(ts, nome, propor, dir_estado, dir_cache)


def _rodar(dados, parts, grupo, p, pt, pe, k_arq, estado, cache, saida, threads, n):
    import torch
    from . import e9_avaliacao as A9, e9_modelo as MO, e9_runtime as RT, e9_tarefas as T
    torch.set_num_threads(threads)
    sis, rk = _sistemas(grupo, dados, p, pt, pe, k_arq)
    rel = {"grupo": grupo, "dados": json.load(open(os.path.join(dados, "manifesto.json")))["hash_conjunto"], "particoes": {}}
    for part in parts:
        ts = _ler(dados, part); ts = ts[:n] if n else ts
        rel["particoes"][part] = {}
        for nome, propor in sis.items():
            t0 = time.time()
            rs = _avaliar_sistema(ts, nome, propor, os.path.join(estado, part, nome), cache)
            seg = round(time.time() - t0, 1)
            rkf = rk.get(nome)
            rankings = {}
            for t in ts:
                if t.get("contrafactual") != "mesmo_codigo":
                    continue
                if rkf is not None:
                    vis = RT.visao_inicial(t, cache)
                    rankings[t["id"]] = rkf(vis)
                else:
                    rankings[t["id"]] = []            # sem ranking condicionado ao pedido: todo candidato empata (posto = n + 1)
            res = {"runtime": dict(A9.resumo(rs), segundos_total=seg, rss_mb=_rss()), "usa_pedido": A9.usa_pedido(rankings, ts),
                   "por_classes": A9.por_classes(rs), "resultados": rs, "rankings": rankings}
            if nome.startswith("P"):
                pl = {"P": p, "T": pt, "E": pe}["P" if "_" not in nome else ("T" if "texto" in nome else "E")]
                plan, _ = MO.carregar(os.path.join(pl, "planos.pt"))
                sts = [T.sitios(t["fonte"]) for t in ts]
                cods = [MO.codificar(MO.visao_de_tarefa(t, s), plan.texto, plan.variante) for t, s in zip(ts, sts)]
                res["decomposicao"] = MO.exatidao_offline(plan.m, plan.idx, ts, sts, cods)
            rel["particoes"][part][nome] = res
            r = res["runtime"]
            print(part, nome, json.dumps({"sucesso_pct": r["sucesso_pct"], "edicao": r["sucesso_edicao_pct"], "abst_ok": r["abstencao_correta_pct"],
                                          "usa_pedido": res["usa_pedido"]["usa_pedido"], "ic": res["usa_pedido"]["ic95_pares"],
                                          "invalidos_pct": r["planos_invalidos_pct"], "falsos": [r["falsos_oraculo"], r["concluidos_indevidos"]],
                                          "prof": r["por_profundidade"], "s": seg, "decomp": res.get("decomposicao")}, ensure_ascii=False), flush=True)
            tmp = saida + ".tmp"; json.dump(rel, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, saida)


# ------------------------------------------------------------------ protocolo
def _hashes_codigo():
    aqui = os.path.dirname(os.path.abspath(__file__))
    return {f: _sha(os.path.join(aqui, f)) for f in sorted(os.listdir(aqui)) if f.endswith(".py")}


def _arquivos(prot):
    d = prot["dados"]["dir"]
    out = [("dados/" + f, os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".jsonl") or f == "manifesto.json"]
    for k, g in sorted(prot["grupos"].items()):
        if k == "comum":
            continue
        for rot in ("p", "pt", "pe"):
            out += [("%s%s/%s" % (rot, k, f), os.path.join(g[rot], f)) for f in ("planos.pt", "treino.json")]
        out.append(("k%s" % k, g["k"]))
    return out + [("dev.json", os.path.join(prot["dev_dir"], "dev.json"))]


def conferir_protocolo(prot):
    erros = ["código: %s" % f for f, h in _hashes_codigo().items() if prot["codigo"].get(f) != h]
    erros += ["código ausente: %s" % f for f in prot["codigo"] if f not in _hashes_codigo()]
    agora = dict(_arquivos(prot))
    for rot in sorted(set(agora) | set(prot["artefatos"])):
        if rot not in agora or not os.path.exists(agora[rot]) or _sha(agora[rot]) != prot["artefatos"].get(rot):
            erros.append("artefato: %s" % rot)
    return erros


def main(argv=None):
    ap = argparse.ArgumentParser(prog="e9")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dados"); d.add_argument("--saida", required=True); d.add_argument("--processos", type=int, default=4)
    d.add_argument("--blocos-treino", type=int, default=8)
    t = sub.add_parser("treinar"); t.add_argument("--dados", required=True); t.add_argument("--saida", required=True)
    t.add_argument("--semente", type=int, required=True); t.add_argument("--variante", required=True); t.add_argument("--passos", type=int, default=4000)
    t.add_argument("--threads", type=int, default=2)
    g = sub.add_parser("regras"); g.add_argument("--dados", required=True); g.add_argument("--saida", required=True); g.add_argument("--semente", type=int, required=True)
    v = sub.add_parser("dev"); v.add_argument("--dados", required=True); v.add_argument("--grupo", required=True)
    for a in ("--p", "--pt", "--pe", "--k"):
        v.add_argument(a)
    v.add_argument("--cache", required=True); v.add_argument("--estado", required=True); v.add_argument("--saida", required=True)
    v.add_argument("--particoes", default="dev,dev_ood"); v.add_argument("--threads", type=int, default=2); v.add_argument("--n", type=int)
    j = sub.add_parser("juntar"); j.add_argument("--dev-dir", required=True); j.add_argument("--dados", required=True)
    q = sub.add_parser("portao"); q.add_argument("--dev-dir", required=True)
    z = sub.add_parser("congelar"); z.add_argument("--dados", required=True); z.add_argument("--dev-dir", required=True)
    for a in ("--p", "--pt", "--pe", "--k"):
        z.add_argument(a, nargs=2, required=True)
    z.add_argument("--saida", required=True); z.add_argument("--threads", type=int, default=2)
    e = sub.add_parser("avaliar"); e.add_argument("--protocolo", required=True); e.add_argument("--grupo", required=True); e.add_argument("--saida", required=True)
    w = sub.add_parser("relatorio"); w.add_argument("--protocolo", required=True); w.add_argument("--teste-dir", required=True)
    r = ap.parse_args(argv)

    if r.cmd == "dados":
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        import multiprocessing as mp
        from . import e9_tarefas as T
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        t0 = time.time()
        jobs = [("treino", 1, b, MISTURA_TREINO, T.PARES_COMUNS) for b in range(r.blocos_treino)]
        jobs += [("dev", 1, b, MISTURA_DEV, T.PARES_COMUNS) for b in range(2)]
        jobs += [("dev_ood", 1, b, MISTURA_OOD, T.PARES_RESERVADOS["dev_ood"]) for b in range(2)]
        jobs += [("teste", 1, b, MISTURA_DEV, T.PARES_COMUNS) for b in range(2)]
        jobs += [("teste", 1, 10 + b, MISTURA_OOD, T.PARES_RESERVADOS["teste_ood"]) for b in range(2)]
        with mp.get_context("fork").Pool(r.processos) as pool:
            blocos = pool.map(_bloco, jobs, chunksize=1)
        ds = {}
        for jb, b in zip(jobs, blocos):
            ds.setdefault(jb[0], []).extend(b)
        erros = T.sem_vazamento(ds)
        with mp.get_context("fork").Pool(r.processos) as pool:
            confs = pool.map(conferir_tarefa, [x for v in ds.values() for x in v], chunksize=50)
        ruins = [(x["id"], c) for x, c in zip([x for v in ds.values() for x in v], confs) if c]
        if erros or ruins:
            raise SystemExit("vazamento/tarefas ruins: %s %s" % (erros, ruins[:10]))
        man = {"versao": T.VERSAO, "gerador_sha256": {f: _sha(os.path.join(os.path.dirname(os.path.abspath(__file__)), f))
                                                      for f in ("e9_tarefas.py", "e8_intencao.py", "e5_programas.py", "e6_contrafactual.py", "e4_sandbox.py")},
               "pares_reservados": {k: sorted(v) for k, v in T.PARES_RESERVADOS.items()}, "segundos": round(time.time() - t0, 1), "particoes": {}}
        os.makedirs(r.saida)
        for k, v in ds.items():
            with open(os.path.join(r.saida, k + ".jsonl"), "w") as f:
                for x in v:
                    f.write(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n")
            man["particoes"][k] = {"n": len(v), "hash": _hash_part(v), "familias": len({x["familia"] for x in v}),
                                   "composicao": dict(collections.Counter(x.get("composicao") or "comum" for x in v))}
            if k != "teste":
                man["particoes"][k]["atalhos"] = atalhos(v)
        man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode()).hexdigest()
        json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), ensure_ascii=False, indent=1)
        os.chmod(os.path.join(r.saida, "teste.jsonl"), 0o444)
        print(json.dumps({k: {kk: vv for kk, vv in v.items()} for k, v in man["particoes"].items()}, ensure_ascii=False))
        print("hash_conjunto", man["hash_conjunto"], "segundos", man["segundos"], "rss_mb", _rss())
        return 0

    if r.cmd == "treinar":
        from . import e9_modelo as MO
        if r.variante not in MO.VARIANTES:
            raise SystemExit("variante")
        tr, dv = _ler(r.dados, "treino"), _ler(r.dados, "dev")
        res = MO.treinar(tr, dv, r.saida, variante=r.variante, semente=r.semente, passos=r.passos, threads=r.threads, log=lambda x: print(x, flush=True))
        meta = {"versao": MO.VERSAO, "variante": r.variante, "semente": r.semente, "dados": json.load(open(os.path.join(r.dados, "manifesto.json")))["hash_conjunto"],
                "resultado": res, "rss_mb": _rss(), "planos_sha256": _sha(os.path.join(r.saida, "planos.pt"))}
        json.dump(meta, open(os.path.join(r.saida, "treino.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps({k: v for k, v in meta.items() if k != "resultado"} | {"melhor": res["melhor_dev_plano_exato"], "segundos": res["segundos"],
                                                                               "passos": res["passos"], "parametros": res["parametros"]}, ensure_ascii=False))
        return 0

    if r.cmd == "regras":
        from . import e9_modelo as MO
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        t0 = time.time()
        mod = MO.treinar_regras(_ler(r.dados, "treino"), r.semente)
        mod["segundos"] = round(time.time() - t0, 1)
        json.dump(mod, open(r.saida, "w"))
        print("regras", r.saida, mod["segundos"], "s", _rss())
        return 0

    if r.cmd == "dev":
        parts = r.particoes.split(",")
        if any(p.startswith("teste") for p in parts):
            raise SystemExit("o teste só roda depois do congelamento (e9_cli avaliar)")
        _rodar(r.dados, parts, r.grupo, r.p, r.pt, r.pe, r.k, r.estado, r.cache, r.saida, r.threads, r.n)
        return 0

    if r.cmd == "juntar":
        from . import e9_avaliacao as A9
        rels = [json.load(open(os.path.join(r.dev_dir, f))) for f in ("comum.json", "s1.json", "s2.json")]
        out = {"sistemas": {}, "comparacoes": {}, "dev_ood": {}}
        ts = {p: _ler(r.dados, p) for p in rels[0]["particoes"]}
        S = {p: {n: v for rel in rels for n, v in rel["particoes"][p].items()} for p in ts}
        resumo = lambda v: {k: v[k] for k in v if k not in ("resultados", "rankings")}  # noqa: E731
        out["sistemas"] = {n: resumo(v) for n, v in S["dev"].items()}
        if "dev_ood" in S:
            out["dev_ood"] = {n: resumo(v) for n, v in S["dev_ood"].items()}
        for k in (1, 2):
            out["comparacoes"].update(A9.comparacoes(S["dev"], ts["dev"], k))
            if "dev_ood" in S:
                out.setdefault("comparacoes_dev_ood", {}).update(A9.comparacoes(S["dev_ood"], ts["dev_ood"], k))
        json.dump(out, open(os.path.join(r.dev_dir, "dev.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out["comparacoes"], ensure_ascii=False))
        return 0

    if r.cmd == "portao":
        from . import e9_avaliacao as A9
        rel = json.load(open(os.path.join(r.dev_dir, "dev.json")))
        det = {}
        for k in (1, 2):
            c = A9.criterios(rel["sistemas"], rel["comparacoes"], k)
            det["semente_%d" % k] = {"criterios": c, "passa": all(c.values())}
        print(json.dumps({"detalhe": det, "passa": all(v["passa"] for v in det.values())}, ensure_ascii=False, indent=1))
        return 0

    if r.cmd == "congelar":
        from . import e9_avaliacao as A9
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        rel = json.load(open(os.path.join(r.dev_dir, "dev.json")))
        det = {k: A9.criterios(rel["sistemas"], rel["comparacoes"], k) for k in (1, 2)}
        if not all(all(c.values()) for c in det.values()):
            raise SystemExit("portão não passou no dev: %s" % det)
        ab = lambda x: os.path.abspath(os.path.expanduser(x))  # noqa: E731
        grupos = {"comum": {"grupo": "comum"}}
        for k in (1, 2):
            grupos[str(k)] = {"grupo": str(k), "p": ab(r.p[k - 1]), "pt": ab(r.pt[k - 1]), "pe": ab(r.pe[k - 1]), "k": ab(r.k[k - 1])}
        prot = {"versao": "lia-e9-protocolo/1", "congelado_em": time.strftime("%Y-%m-%dT%H:%M:%S"), "dados": {"dir": ab(r.dados)}, "dev_dir": ab(r.dev_dir),
                "portao_dev": det, "threads": r.threads, "grupos": grupos, "codigo": _hashes_codigo()}
        prot["artefatos"] = {rot: _sha(c) for rot, c in _arquivos(prot)}
        os.makedirs(r.saida)
        dest = os.path.join(r.saida, "protocolo.json")
        json.dump(prot, open(dest, "w"), ensure_ascii=False, indent=1); os.chmod(dest, 0o444)
        print("protocolo", dest, _sha(dest))
        return 0

    if r.cmd == "avaliar":
        prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
        erros = conferir_protocolo(prot)
        if erros:
            raise SystemExit("protocolo divergente: %s" % erros)
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe: o teste roda uma vez só" % r.saida)
        os.makedirs(r.saida)
        g = prot["grupos"][r.grupo]
        _rodar(prot["dados"]["dir"], ["teste"], g["grupo"], g.get("p"), g.get("pt"), g.get("pe"), g.get("k"), os.path.join(r.saida, "estado"),
               os.path.join(r.saida, "cache"), os.path.join(r.saida, "resultado.json"), prot["threads"], None)
        return 0

    if r.cmd == "relatorio":
        from . import e9_avaliacao as A9
        prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
        ts = _ler(prot["dados"]["dir"], "teste")
        rels = [json.load(open(os.path.join(r.teste_dir, x, "resultado.json"))) for x in ("comum", "s1", "s2")]
        S = {n: v for rel in rels for n, v in rel["particoes"]["teste"].items()}
        out = {"protocolo_sha256": _sha(os.path.join(r.protocolo, "protocolo.json")), "partes": {}}
        for parte, sel in (("teste_id", lambda t: t.get("composicao") is None), ("teste_ood", lambda t: t.get("composicao") == "teste_ood")):
            ids = {t["id"] for t in ts if sel(t)}
            tt = [t for t in ts if t["id"] in ids]
            Sp = {n: {"resultados": [x for x in v["resultados"] if x["id"] in ids], "rankings": {i: l for i, l in v["rankings"].items() if i in ids}} for n, v in S.items()}
            for n in Sp:
                Sp[n]["runtime"] = A9.resumo(Sp[n]["resultados"]); Sp[n]["usa_pedido"] = A9.usa_pedido(Sp[n]["rankings"], tt)
            D = {}
            for k in (1, 2):
                D.update(A9.comparacoes(Sp, tt, k))
            res = {"sistemas": {n: {"runtime": v["runtime"], "usa_pedido": v["usa_pedido"]} for n, v in Sp.items()}, "comparacoes": D}
            if parte == "teste_id":
                res["criterios"] = {k: A9.criterios(res["sistemas"], D, k) for k in (1, 2)}
                res["passa"] = all(all(c.values()) for c in res["criterios"].values())
            out["partes"][parte] = res
        dest = os.path.join(r.teste_dir, "teste.json")
        if os.path.exists(dest):
            raise SystemExit("%s já existe" % dest)
        json.dump(out, open(dest, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out["partes"]["teste_id"]["criterios"], ensure_ascii=False, indent=1), "passa", out["partes"]["teste_id"]["passa"])
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

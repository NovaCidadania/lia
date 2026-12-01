"""CLI do E10 (restrições por cláusula compostas pelo runtime). Ver docs/avaliacao/E10.md.
  python -m lia_neural.e10_cli dados     --saida DIR
  python -m lia_neural.e10_cli auditar   --dados DIR                         (critério 6: treino, dev, dev_ood; nunca o teste)
  python -m lia_neural.e10_cli treinar   --dados DIR --saida DIR --semente K --variante completo|sem_pedido|sem_estado|sem_historico|sem_composicao
  python -m lia_neural.e10_cli simples   --dados DIR --saida ARQ --semente K  (K = palavras-chave e T = templates)
  python -m lia_neural.e10_cli dev       --dados DIR --grupo comum|1|2 [--p DIR --ablacoes D1 D2 D3 D4 --simples ARQ] --cache DIR --estado DIR --saida JSON
  python -m lia_neural.e10_cli juntar    --dev-dir DIR
  python -m lia_neural.e10_cli portao    --dev-dir DIR --dados DIR
  python -m lia_neural.e10_cli congelar  ... (só se o portão passou)       python -m lia_neural.e10_cli avaliar / relatorio (uma vez)"""
import argparse, collections, hashlib, json, os, resource, sys, time

ABLACOES = ("sem_pedido", "sem_estado", "sem_historico", "sem_composicao")


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(caminho):
    return hashlib.sha256(open(caminho, "rb").read()).hexdigest()


def _ler(d, k):
    return [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))]


def _hash_part(v):
    return hashlib.sha256("\n".join(json.dumps(t, sort_keys=True, ensure_ascii=False) for t in v).encode()).hexdigest()


def _bloco(args):
    from . import e10_auditoria as AU, e10_tarefas as T
    part, semente, bloco, mistura = args
    return T.gerar_bloco(part, semente, bloco, mistura, AU.auditar)


def conferir_tarefa(t):
    """execução: a referência passa em tudo; o código com defeito falha em algum visível; o plano-ouro é válido e reproduz a referência"""
    from . import e5_programas as P, e9_tarefas as T9, e10_tarefas as T
    erros = []
    if any(P.executar(t["ref"], t["nome"], a) != e for a, e in t["visivel"] + t["oculto"]):
        erros.append("referência falha")
    if all(P.executar(t["fonte"], t["nome"], a) == e for a, e in t["visivel"]):
        erros.append("defeito passa nos visíveis")
    sts = T9.sitios(t["fonte"])
    ok, mot = T.validar_interpretacao(t["interp_ouro"], len(T.dividir(t["instrucao"])[0]), sts)
    if not ok:
        erros.append("interpretação-ouro inválida: %s" % mot)
    elif T.compor(t["interp_ouro"], sts)["estado"] != t["estado_ouro"]:
        erros.append("composição diverge")
    if t["acao_ouro"] == "editar":
        ok, mot = T.validar_plano(t["plano_ouro"], sts)
        if not ok or T9.aplicar_plano(t["fonte"], sts, t["plano_ouro"]) != t["ref"]:
            erros.append("plano-ouro inválido ou não reproduz a referência")
    return erros


def _auditar_tarefa(t):
    from . import e10_auditoria as AU
    return AU.auditar(t)


# ------------------------------------------------------------------ sistemas
def _sistemas(grupo, dados, p=None, ablacoes=None, simples=None):
    from . import e10_auditoria as AU, e10_modelo as MO
    if grupo == "comum":
        freq = MO.tabela_frequencia10(_ler(dados, "treino"))
        return {"busca": (MO.busca(freq), False), "aleatorio": (MO.aleatorio, False), "exaustiva": (None, False), "ouro": (None, True),
                "gramatica": (AU.interpretar_sistema, True)}, {}
    k = int(grupo)
    sis, cams = {}, {}
    pl, _ = MO.carregar(os.path.join(p, "interp.pt"))
    sis["P%d" % k] = (pl.propor, True); cams["P%d" % k] = os.path.join(p, "interp.pt")
    for v, d in zip(ABLACOES, ablacoes):
        x, _ = MO.carregar(os.path.join(d, "interp.pt"))
        sis["P%d_%s" % (k, v)] = (x.propor, True); cams["P%d_%s" % (k, v)] = os.path.join(d, "interp.pt")
    mod = json.load(open(simples))
    kk = MO.Palavras(mod["K"])
    tt = MO.Templates(mod["T"], kk)
    sis["K%d" % k] = (kk.propor, True); sis["T%d" % k] = (tt.propor, True)
    return sis, cams


def _exaustiva(t, dir_cache):
    from . import e9_runtime as RT9, e9_tarefas as T9, e10_runtime as RT
    t0 = time.time()
    ctx = RT9.contexto(t); sts = T9.sitios(ctx["fonte"]); tab = RT.Tabela(ctx, sts, dir_cache)
    esc, n = None, 0
    for k in tab.d["pool"]:
        n += 1
        if tab.passa_visiveis(tab.d["planos"][k]):
            esc = json.loads(k); break
    base = {"interp_primeira": None, "interp_decisiva": None, "tentativas": n, "interp_invalidas": 0, "planos_invalidos": 0, "propostas": n,
            "tentou_editar": True, "segundos": None}
    if esc is None:
        return dict(base, decisao="abstem", estado="sem_decisao", motivo="nada_passa", plano=None, fonte=None, segundos=round(time.time() - t0, 3))
    plano = {"decisao": "editar", "edicoes": [{"sitio": s, "valor": v} for s, v in esc["edicoes"]]}
    ok, ev = tab.verificar(plano)
    tab.salvar()
    return dict(base, decisao="verificada" if ok else "so_visiveis", estado="consistente" if ok else "nao_verificada", motivo=ev["motivo"], plano=plano,
                fonte=T9.aplicar_plano(ctx["fonte"], sts, plano), segundos=round(time.time() - t0, 3))


def _avaliar_sistema(ts, nome, propor, interpreta, dir_estado, dir_cache):
    from . import e10_runtime as RT
    if nome == "exaustiva":
        return [RT.medir(t, _exaustiva(t, dir_cache), False) for t in ts]
    if nome == "ouro":
        return [RT.medir(t, RT.resolver(t, nome, lambda v, t=t: [{"interpretacao": t["interp_ouro"]}], dir_estado, dir_cache), True) for t in ts]
    return RT.avaliar(ts, nome, propor, interpreta, dir_estado, dir_cache)


def _rodar(dados, parts, grupo, p, ablacoes, simples, estado, cache, saida, threads):
    import torch
    from . import e9_tarefas as T9, e10_avaliacao as A, e10_modelo as MO
    torch.set_num_threads(threads)
    sis, cams = _sistemas(grupo, dados, p, ablacoes, simples)
    rel = {"grupo": grupo, "dados": json.load(open(os.path.join(dados, "manifesto.json")))["hash_conjunto"], "particoes": {}}
    for part in parts:
        ts = _ler(dados, part)
        rel["particoes"][part] = {}
        for nome, (propor, interpreta) in sis.items():
            t0 = time.time()
            n_tpl0 = propor.__self__.usou_template if nome.startswith("T") else 0
            rs = _avaliar_sistema(ts, nome, propor, interpreta, os.path.join(estado, part, nome), cache)
            seg = round(time.time() - t0, 1)
            res = {"runtime": dict(A.resumo(rs), segundos_total=seg, rss_mb=_rss()), "resultados": rs}
            if nome in cams:
                pl, _ = MO.carregar(cams[nome])
                res["decomposicao"] = MO.exatidao_offline(pl.m, pl.idx, pl.texto, pl.variante, ts, [T9.sitios(t["fonte"]) for t in ts])
            if nome.startswith("T"):
                res["runtime"]["clausulas_por_template"] = propor.__self__.usou_template - n_tpl0
            rel["particoes"][part][nome] = res
            r = res["runtime"]
            print(part, nome, json.dumps({"suc": r["sucesso_pct"], "estrito": r["estrito_pct"], "falsos": r["falsos_concluidos"], "pedir": r["pedir_ok"],
                                          "contr": r["contradicao_ok"], "exec": r["execucao"], "exata": r["interp_exata_pct"],
                                          "inv": [r["interp_invalidas_pct"], r["planos_invalidos_pct"]], "pares": r["pares_ambos_pct"],
                                          "estrutura": {k: v["estrito_pct"] for k, v in r["por_estrutura"].items()}, "s": seg,
                                          "rss": r["rss_mb"], "decomp": res.get("decomposicao")}, ensure_ascii=False), flush=True)
            tmp = saida + ".tmp"; json.dump(rel, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, saida)


# ------------------------------------------------------------------ protocolo
def _hashes_codigo():
    aqui = os.path.dirname(os.path.abspath(__file__))
    return {f: _sha(os.path.join(aqui, f)) for f in sorted(os.listdir(aqui)) if f.endswith(".py")}


def _arquivos(prot):
    d = prot["dados"]["dir"]
    out = [("dados/" + f, os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".jsonl") or f.endswith(".json")]
    for k, g in sorted(prot["grupos"].items()):
        if k == "comum":
            continue
        for i, dd in enumerate([g["p"]] + g["ablacoes"]):
            out += [("p%s_%d/%s" % (k, i, f), os.path.join(dd, f)) for f in ("interp.pt", "treino.json")]
        out.append(("simples%s" % k, g["simples"]))
    return out + [("dev.json", os.path.join(prot["dev_dir"], "dev.json"))]


def conferir_protocolo(prot):
    erros = ["código: %s" % f for f, h in _hashes_codigo().items() if prot["codigo"].get(f) != h]
    erros += ["código ausente: %s" % f for f in prot["codigo"] if f not in _hashes_codigo()]
    agora = dict(_arquivos(prot))
    for rot in sorted(set(agora) | set(prot["artefatos"])):
        if rot not in agora or not os.path.exists(agora[rot]) or _sha(agora[rot]) != prot["artefatos"].get(rot):
            erros.append("artefato: %s" % rot)
    return erros


def _juntar(rels, parts):
    from . import e10_avaliacao as A
    S = {p: {n: v for rel in rels for n, v in rel["particoes"][p].items()} for p in parts}
    D = {p: {} for p in parts}
    for p in parts:
        for k in (1, 2):
            if "P%d" % k in S[p]:
                D[p].update(A.comparacoes(S[p], k))
    return S, D


def _portao(S, D, pd, po, auditoria_ok):
    from . import e10_avaliacao as A
    det = {}
    for k in (1, 2):
        c = A.criterios(S[pd], D[pd], S[po], D[po], k, auditoria_ok)
        det["semente_%d" % k] = {"criterios": c, "passa": all(c.values())}
    return {"detalhe": det, "passa": all(v["passa"] for v in det.values())}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="e10")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dados"); d.add_argument("--saida", required=True); d.add_argument("--processos", type=int, default=4)
    d.add_argument("--blocos-treino", type=int, default=8)
    au = sub.add_parser("auditar"); au.add_argument("--dados", required=True); au.add_argument("--processos", type=int, default=4)
    t = sub.add_parser("treinar"); t.add_argument("--dados", required=True); t.add_argument("--saida", required=True)
    t.add_argument("--semente", type=int, required=True); t.add_argument("--variante", required=True); t.add_argument("--passos", type=int, default=4000)
    t.add_argument("--threads", type=int, default=2)
    g = sub.add_parser("simples"); g.add_argument("--dados", required=True); g.add_argument("--saida", required=True); g.add_argument("--semente", type=int, required=True)
    v = sub.add_parser("dev"); v.add_argument("--dados", required=True); v.add_argument("--grupo", required=True)
    v.add_argument("--p"); v.add_argument("--ablacoes", nargs=4); v.add_argument("--simples")
    v.add_argument("--cache", required=True); v.add_argument("--estado", required=True); v.add_argument("--saida", required=True)
    v.add_argument("--particoes", default="dev,dev_ood"); v.add_argument("--threads", type=int, default=2)
    j = sub.add_parser("juntar"); j.add_argument("--dev-dir", required=True)
    q = sub.add_parser("portao"); q.add_argument("--dev-dir", required=True); q.add_argument("--dados", required=True)
    z = sub.add_parser("congelar"); z.add_argument("--dados", required=True); z.add_argument("--dev-dir", required=True)
    z.add_argument("--p", nargs=2, required=True); z.add_argument("--ablacoes", nargs=8, required=True); z.add_argument("--simples", nargs=2, required=True)
    z.add_argument("--saida", required=True); z.add_argument("--threads", type=int, default=2)
    e = sub.add_parser("avaliar"); e.add_argument("--protocolo", required=True); e.add_argument("--grupo", required=True); e.add_argument("--saida", required=True)
    w = sub.add_parser("relatorio"); w.add_argument("--protocolo", required=True); w.add_argument("--teste-dir", required=True)
    r = ap.parse_args(argv)

    if r.cmd == "dados":
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        import multiprocessing as mp
        from . import e10_tarefas as T
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        erros = T.cobertura()
        if erros:
            raise SystemExit("cobertura: %s" % erros)
        t0 = time.time()
        jobs = [("treino", 1, b, T.MISTURA_TREINO) for b in range(r.blocos_treino)]
        jobs += [("dev", 1, b, T.MISTURA_DEV) for b in range(2)]
        jobs += [("dev_ood", 1, b, T.mistura_ood("dev_ood", 25)) for b in range(2)]
        jobs += [("teste", 1, b, T.MISTURA_DEV) for b in range(2)]
        jobs += [("teste", 1, 10 + b, T.mistura_ood("teste_ood", 25)) for b in range(2)]
        with mp.get_context("fork").Pool(r.processos) as pool:
            blocos = pool.map(_bloco, jobs, chunksize=1)
        ds, descartes = {}, {}
        for jb, (b, desc) in zip(jobs, blocos):
            ds.setdefault(jb[0], []).extend(b)
            for kk, vv in desc.items():
                descartes.setdefault(jb[0], collections.Counter())[kk] += vv
        aval = {x["esqueleto"] for k in ("dev", "dev_ood", "teste") for x in ds[k]}
        tirar = {x.get("par") or x["id"] for x in ds["treino"] if x["esqueleto"] in aval}
        antes = len(ds["treino"])
        ds["treino"] = [x for x in ds["treino"] if (x.get("par") or x["id"]) not in tirar]
        retirados = antes - len(ds["treino"])        # esqueleto coincidente com avaliação: sai do treino (E10.md §3)
        erros = T.sem_vazamento(ds)
        todas = [x for v in ds.values() for x in v]
        with mp.get_context("fork").Pool(r.processos) as pool:
            confs = pool.map(conferir_tarefa, todas, chunksize=50)
        ruins = [(x["id"], c) for x, c in zip(todas, confs) if c]
        if erros or ruins:
            raise SystemExit("vazamento/tarefas ruins: %s %s" % (erros, ruins[:10]))
        aqui = os.path.dirname(os.path.abspath(__file__))
        man = {"versao": T.VERSAO, "gerador_sha256": {f: _sha(os.path.join(aqui, f)) for f in ("e10_tarefas.py", "e10_auditoria.py", "e9_tarefas.py",
                                                                                                 "e8_intencao.py", "e5_programas.py", "e6_contrafactual.py", "e4_sandbox.py")},
               "combos_reservados": {k: sorted(map(list, v)) for k, v in T.COMBOS10.items()}, "ood": {k: list(v) for k, v in T.OOD.items()},
               "segundos": round(time.time() - t0, 1), "treino_retirados_por_esqueleto": retirados, "particoes": {}}
        os.makedirs(r.saida)
        for k, v in ds.items():
            with open(os.path.join(r.saida, k + ".jsonl"), "w") as f:
                for x in v:
                    f.write(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n")
            man["particoes"][k] = {"n": len(v), "hash": _hash_part(v), "familias": len({x["familia"] for x in v}),
                                   "descartes": dict(descartes.get(k, {}))}
            if k != "teste":
                man["particoes"][k].update({"tipos": dict(collections.Counter(x["tipo"] for x in v)),
                                            "estados": dict(collections.Counter(x["estado_ouro"] for x in v)),
                                            "estruturas": dict(collections.Counter(x["estrutura"] for x in v)),
                                            "com_combo_reservado": sum(x["combo_reservado"] for x in v)})
        man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode()).hexdigest()
        json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), ensure_ascii=False, indent=1)
        os.chmod(os.path.join(r.saida, "teste.jsonl"), 0o444)
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("hash",)} for k, v in man["particoes"].items() if k != "teste"}, ensure_ascii=False))
        print("teste", man["particoes"]["teste"]["n"], "hash_conjunto", man["hash_conjunto"], "segundos", man["segundos"], "rss_mb", _rss())
        return 0

    if r.cmd == "auditar":
        import multiprocessing as mp
        dest = os.path.join(r.dados, "auditoria.json")
        if os.path.exists(dest):
            raise SystemExit("%s já existe" % dest)
        out = {}
        for part in ("treino", "dev", "dev_ood"):
            ts = _ler(r.dados, part)
            with mp.get_context("fork").Pool(r.processos) as pool:
                probs = pool.map(_auditar_tarefa, ts, chunksize=50)
            out[part] = {"n": len(ts), "problemas": sum(1 for p in probs if p), "exemplos": [p for p in probs if p][:10]}
        out["ok"] = all(v["problemas"] == 0 for v in out.values() if isinstance(v, dict))
        json.dump(out, open(dest, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if r.cmd == "treinar":
        from . import e10_modelo as MO
        if r.variante not in MO.VARIANTES:
            raise SystemExit("variante")
        aud = os.path.join(r.dados, "auditoria.json")
        if not os.path.exists(aud) or not json.load(open(aud))["ok"]:
            raise SystemExit("auditoria ausente ou com problemas: sem treino (critério 6)")
        tr, dv = _ler(r.dados, "treino"), _ler(r.dados, "dev")
        res = MO.treinar(tr, dv, r.saida, variante=r.variante, semente=r.semente, passos=r.passos, threads=r.threads, log=lambda x: print(x, flush=True))
        meta = {"versao": MO.VERSAO, "variante": r.variante, "semente": r.semente, "dados": json.load(open(os.path.join(r.dados, "manifesto.json")))["hash_conjunto"],
                "resultado": res, "rss_mb": _rss(), "interp_sha256": _sha(os.path.join(r.saida, "interp.pt"))}
        json.dump(meta, open(os.path.join(r.saida, "treino.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps({k: v for k, v in meta.items() if k != "resultado"} | {"melhor": res["melhor_dev_exata"], "segundos": res["segundos"],
                                                                               "passos": res["passos"], "abortado": res["abortado"],
                                                                               "parametros": res["parametros"]}, ensure_ascii=False))
        return 0

    if r.cmd == "simples":
        from . import e10_modelo as MO
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        t0 = time.time()
        tr = _ler(r.dados, "treino")
        mod = {"K": MO.treinar_palavras(tr, r.semente), "T": MO.treinar_templates(tr)}
        mod["segundos"] = round(time.time() - t0, 1); mod["templates"] = len(mod["T"]["templates"])
        json.dump(mod, open(r.saida, "w"))
        print("simples", r.saida, mod["segundos"], "s", "templates", mod["templates"], _rss())
        return 0

    if r.cmd == "dev":
        parts = r.particoes.split(",")
        if any(p.startswith("teste") for p in parts):
            raise SystemExit("o teste só roda depois do congelamento (e10_cli avaliar)")
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        _rodar(r.dados, parts, r.grupo, r.p, r.ablacoes, r.simples, r.estado, r.cache, r.saida, r.threads)
        return 0

    if r.cmd == "juntar":
        rels = [json.load(open(os.path.join(r.dev_dir, f))) for f in ("comum.json", "s1.json", "s2.json")]
        S, D = _juntar(rels, ("dev", "dev_ood"))
        resumo = lambda v: {k: v[k] for k in v if k != "resultados"}  # noqa: E731
        out = {"sistemas": {p: {n: resumo(v) for n, v in S[p].items()} for p in S}, "comparacoes": D}
        json.dump(out, open(os.path.join(r.dev_dir, "dev.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(D, ensure_ascii=False))
        return 0

    if r.cmd == "portao":
        rels = [json.load(open(os.path.join(r.dev_dir, f))) for f in ("comum.json", "s1.json", "s2.json")]
        S, D = _juntar(rels, ("dev", "dev_ood"))
        aud = json.load(open(os.path.join(r.dados, "auditoria.json")))
        res = _portao(S, D, "dev", "dev_ood", aud["ok"])
        json.dump(res, open(os.path.join(r.dev_dir, "portao.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0

    if r.cmd == "congelar":
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        rels = [json.load(open(os.path.join(r.dev_dir, f))) for f in ("comum.json", "s1.json", "s2.json")]
        S, D = _juntar(rels, ("dev", "dev_ood"))
        aud = json.load(open(os.path.join(r.dados, "auditoria.json")))
        res = _portao(S, D, "dev", "dev_ood", aud["ok"])
        if not res["passa"]:
            raise SystemExit("portão não passou no dev: %s" % res)
        ab = lambda x: os.path.abspath(os.path.expanduser(x))  # noqa: E731
        grupos = {"comum": {"grupo": "comum"}}
        for k in (1, 2):
            grupos[str(k)] = {"grupo": str(k), "p": ab(r.p[k - 1]), "ablacoes": [ab(x) for x in r.ablacoes[4 * (k - 1):4 * k]], "simples": ab(r.simples[k - 1])}
        prot = {"versao": "lia-e10-protocolo/1", "congelado_em": time.strftime("%Y-%m-%dT%H:%M:%S"), "dados": {"dir": ab(r.dados)}, "dev_dir": ab(r.dev_dir),
                "portao_dev": res, "threads": r.threads, "grupos": grupos, "codigo": _hashes_codigo()}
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
        _rodar(prot["dados"]["dir"], ["teste"], g["grupo"], g.get("p"), g.get("ablacoes"), g.get("simples"), os.path.join(r.saida, "estado"),
               os.path.join(r.saida, "cache"), os.path.join(r.saida, "resultado.json"), prot["threads"])
        return 0

    if r.cmd == "relatorio":
        prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
        rels = [json.load(open(os.path.join(r.teste_dir, x, "resultado.json"))) for x in ("comum", "s1", "s2")]
        for rel in rels:
            rs = rel["particoes"].pop("teste")
            rel["particoes"]["teste_id"] = {n: {"resultados": [x for x in v["resultados"] if x["composicao"] is None]} for n, v in rs.items()}
            rel["particoes"]["teste_ood"] = {n: {"resultados": [x for x in v["resultados"] if x["composicao"] == "teste_ood"]} for n, v in rs.items()}
        from . import e10_avaliacao as A
        for rel in rels:
            for p_ in rel["particoes"].values():
                for v in p_.values():
                    v["runtime"] = A.resumo(v["resultados"])
        S, D = _juntar(rels, ("teste_id", "teste_ood"))
        res = _portao(S, D, "teste_id", "teste_ood", True)
        out = {"protocolo_sha256": _sha(os.path.join(r.protocolo, "protocolo.json")), "portao_teste": res,
               "sistemas": {p: {n: v["runtime"] for n, v in S[p].items()} for p in S}, "comparacoes": D}
        dest = os.path.join(r.teste_dir, "teste.json")
        if os.path.exists(dest):
            raise SystemExit("%s já existe" % dest)
        json.dump(out, open(dest, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

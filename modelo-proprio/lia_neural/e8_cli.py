"""CLI do E8 (intenção estruturada). Ver docs/avaliacao/E8.md.
  python -m lia_neural.e8_cli dados     --saida DIR
  python -m lia_neural.e8_cli treinar   --dados DIR --saida DIR --semente K           (codificador de intenção; compatibilidade; K)
  python -m lia_neural.e8_cli dev       --dados DIR --c NOME=DIR ... --r NOME=CKPT ... --freq NOME=TABELA ... --saida DIR
  python -m lia_neural.e8_cli portao    --dev DIR
  python -m lia_neural.e8_cli congelar  --dados DIR --dev-dir DIR --c C1 C2 --r R1 R2 --freq F1 F2 --saida PROT   (só se o portão passou)
  python -m lia_neural.e8_cli avaliar   --protocolo PROT --grupo comum|1|2 --saida DIR/{comum,s1,s2}               (uma vez)
  python -m lia_neural.e8_cli relatorio --protocolo PROT --teste-dir DIR"""
import argparse, collections, hashlib, json, os, resource, sys, time


def _grava(saida, ds, man):
    os.makedirs(saida, exist_ok=True)
    for k, v in ds.items():
        with open(os.path.join(saida, k + ".jsonl"), "w") as f:
            for e in v:
                f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
    json.dump(man, open(os.path.join(saida, "manifesto.json"), "w"), ensure_ascii=False, indent=1)


def _ler(d, k):
    return [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))]


def _rss():
    """RAM máxima (MB) deste processo e do maior filho"""
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _bloco(args):
    from . import e8_intencao as I
    return I.gerar_bloco(*args)


def conferir_tarefa(t):
    """a referência passa em tudo; o código com defeito falha em algum visível; o candidato `correto` reproduz a referência; o alvo resolve
    pelo verificador estrito (runtime + oráculo)"""
    from . import e5_avaliacao as E, e5_programas as P, e8_intencao as I
    erros = []
    if any(P.executar(t["ref"], t["nome"], a) != e for a, e in t["visivel"] + t["oculto"]):
        erros.append("referência falha")
    if all(P.executar(t["fonte"], t["nome"], a) == e for a, e in t["visivel"]):
        erros.append("defeito passa nos visíveis")
    if P.aplicar_mut(t["fonte"], I._cid(t["correto"])).rstrip("\n") != t["ref"].rstrip("\n"):
        erros.append("correto não reproduz a referência")
    if not E.verificar(t, t["alvo"], {})["resolvido"]:
        erros.append("alvo não resolve")
    ok, mot = I.validar(t["intencao"], {"fonte": t["fonte"], "nome": t["nome"]})
    if not ok:
        erros.append("intenção-ouro inválida: %s" % mot)
    return erros


def atalhos(ts):
    """quanto da resposta é previsível sem ler o pedido: classe/operação/terço iguais entre os dois lados dos pares mesmo_codigo,
    distribuição de operação e de posição do conserto"""
    from . import e8_intencao as I
    pares = collections.defaultdict(list)
    for t in ts:
        if t.get("contrafactual") == "mesmo_codigo":
            pares[t["par"]].append(t)
    terco = lambda t: min(2, 3 * (I._cid(t["correto"])[0] - 1) // max(1, len(t["fonte"].rstrip("\n").split("\n"))))  # noqa: E731
    pp = [v for v in pares.values() if len(v) == 2]
    op = collections.Counter(t["intencao"]["operacao"] for t in ts)
    return {"pares_mesmo_codigo": len(pp), "pares_mesma_classe": sum(a["classe"] == b["classe"] for a, b in pp),
            "pares_mesma_operacao": sum(I.canonica(a["intencao"])[0] == I.canonica(b["intencao"])[0] for a, b in pp),
            "pares_mesmo_terco": sum(terco(a) == terco(b) for a, b in pp), "operacoes": dict(op),
            "operacao_mais_comum_pct": round(100 * max(op.values()) / len(ts), 1),
            "terco_do_conserto": dict(collections.Counter(terco(t) for t in ts)), "classes": dict(collections.Counter(t["classe"] for t in ts)),
            "combinacoes": dict(collections.Counter(t["combo"] for t in ts))}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="e8")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dados"); d.add_argument("--saida", required=True); d.add_argument("--processos", type=int, default=4)
    d.add_argument("--blocos", type=int, default=8); d.add_argument("--treino-bloco", default="150,300,50", help="simples,mesmo_codigo,mesmo_pedido")
    d.add_argument("--dev-comp", default="40,60,10"); d.add_argument("--dev", default="30,75,20"); d.add_argument("--teste", default="50,100,25")
    t = sub.add_parser("treinar"); t.add_argument("--dados", required=True); t.add_argument("--saida", required=True)
    t.add_argument("--semente", type=int, required=True); t.add_argument("--passos", type=int, default=3000); t.add_argument("--threads", type=int, default=2)
    v = sub.add_parser("dev"); v.add_argument("--dados", required=True); v.add_argument("--grupo", required=True, help="comum | 1 | 2")
    v.add_argument("--c", help="diretório do treinar da semente"); v.add_argument("--r", help="checkpoint do E7 da semente")
    v.add_argument("--freq", help="tabela de frequência da semente"); v.add_argument("--estado", required=True); v.add_argument("--saida", required=True)
    v.add_argument("--particoes", default="dev,dev_comp"); v.add_argument("--threads", type=int, default=2); v.add_argument("--n", type=int)
    j = sub.add_parser("juntar"); j.add_argument("--dev-dir", required=True); j.add_argument("--dados", required=True)
    g = sub.add_parser("portao"); g.add_argument("--dev-dir", required=True)
    z = sub.add_parser("congelar"); z.add_argument("--dados", required=True); z.add_argument("--dev-dir", required=True)
    z.add_argument("--c", nargs=2, required=True, help="diretórios do treinar das sementes 1 e 2"); z.add_argument("--r", nargs=2, required=True)
    z.add_argument("--freq", nargs=2, required=True); z.add_argument("--saida", required=True); z.add_argument("--threads", type=int, default=2)
    e = sub.add_parser("avaliar"); e.add_argument("--protocolo", required=True); e.add_argument("--grupo", required=True, help="comum | 1 | 2")
    e.add_argument("--saida", required=True)
    q = sub.add_parser("relatorio"); q.add_argument("--protocolo", required=True); q.add_argument("--teste-dir", required=True)
    r = ap.parse_args(argv)

    if r.cmd == "dados":
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        import multiprocessing as mp
        from . import e5_programas as P, e6_contrafactual as X, e8_intencao as I
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        if I.cobertura():
            raise SystemExit("cobertura: %s" % I.cobertura())
        t0 = time.time()
        tb, dc, dv, te = ([int(x) for x in s.split(",")] for s in (r.treino_bloco, r.dev_comp, r.dev, r.teste))
        jobs = [("treino", 1, b, tb[0], tb[1], tb[2]) for b in range(r.blocos)] + [("dev_comp", 1, 0, dc[0], dc[1], dc[2])] + \
            [("dev", 1, b, dv[0], dv[1], dv[2]) for b in range(2)] + [("teste", s, 0, te[0], te[1], te[2]) for s in (1, 2)]
        with mp.get_context("fork").Pool(r.processos) as pool:
            blocos = pool.map(_bloco, sorted(jobs, key=lambda j: -(j[3] + 2 * j[4] + 2 * j[5])), chunksize=1)
        por = {}
        for j, b in zip(sorted(jobs, key=lambda j: -(j[3] + 2 * j[4] + 2 * j[5])), blocos):
            k = "teste_s%d" % j[1] if j[0] == "teste" else j[0]
            por.setdefault(k, []).append((j[2], b))
        ds = {k: [x for _, b in sorted(v, key=lambda z: z[0]) for x in b] for k, v in por.items()}
        ds = {k: ds[k] for k in ("treino", "dev_comp", "dev", "teste_s1", "teste_s2")}
        # dev_comp compartilha FAMÍLIAS com o treino (de propósito), não esqueletos: como no E5, descarta o item (e o par inteiro) repetido
        esq_tr = {t["esqueleto"] for t in ds["treino"]}
        fora = {t.get("par") or t["id"] for t in ds["dev_comp"] if t["esqueleto"] in esq_tr}
        ds["dev_comp"] = [t for t in ds["dev_comp"] if (t.get("par") or t["id"]) not in fora]
        erros = I.sem_vazamento(ds)
        with mp.get_context("fork").Pool(r.processos) as pool:
            confs = pool.map(conferir_tarefa, [t for v in ds.values() for t in v], chunksize=50)
        ruins = [(t["id"], e) for t, e in zip([t for v in ds.values() for t in v], confs) if e]
        if erros or ruins:
            raise SystemExit("vazamento/tarefas ruins: %s %s" % (erros, ruins[:10]))
        man = {"versao": I.VERSAO, "gerador_sha256": {m.__name__: hashlib.sha256(open(m.__file__, "rb").read()).hexdigest() for m in (I, X, P)},
               "combos_dev": sorted("%s|%s" % c for c in I.COMBOS_DEV), "combos_teste": sorted("%s|%s" % c for c in I.COMBOS_TESTE),
               "segundos": round(time.time() - t0, 1), "dev_comp_descartados_por_esqueleto_do_treino": sorted(fora), "particoes": {}}
        for k, v in ds.items():
            man["particoes"][k] = {"n": len(v), "hash": P.hash_part(v), "familias": len({t["familia"] for t in v}),
                                   "tipos": dict(collections.Counter(t["contrafactual"] for t in v))}
            if not k.startswith("teste"):          # o teste não é inspecionado antes do congelamento
                man["particoes"][k]["atalhos"] = atalhos(v)
        man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode()).hexdigest()
        _grava(r.saida, ds, man)
        for f in os.listdir(r.saida):
            if f.startswith("teste"):
                os.chmod(os.path.join(r.saida, f), 0o444)
        print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "atalhos"} for k, v in man["particoes"].items()}, ensure_ascii=False))
        print("hash_conjunto", man["hash_conjunto"], "segundos", man["segundos"], "rss_mb", _rss())
        return 0

    if r.cmd == "treinar":
        from . import e8_modelo as MO
        tr, dv = _ler(r.dados, "treino"), _ler(r.dados, "dev")
        res = MO.treinar_codificador(tr, dv, r.saida, semente=r.semente, passos=r.passos, threads=r.threads, log=lambda x: print(x, flush=True))
        t0 = time.time(); comp = MO.treinar_compat(tr, semente=r.semente); comp["segundos"] = round(time.time() - t0, 1)
        t0 = time.time(); kw = MO.treinar_palavras(tr, semente=r.semente); kw["segundos"] = round(time.time() - t0, 1)
        json.dump(comp, open(os.path.join(r.saida, "compat.json"), "w"), indent=1)
        json.dump(kw, open(os.path.join(r.saida, "palavras.json"), "w"))
        meta = {"versao": MO.VERSAO, "semente": r.semente, "dados": json.load(open(os.path.join(r.dados, "manifesto.json")))["hash_conjunto"],
                "codificador": {k: res[k] for k in ("melhor_dev_exata", "segundos")}, "compat": {k: v for k, v in comp.items()},
                "palavras_segundos": kw["segundos"], "rss_mb": _rss()}
        json.dump(meta, open(os.path.join(r.saida, "treino.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(meta, ensure_ascii=False))
        return 0

    if r.cmd == "dev":
        parts = r.particoes.split(",")
        if any(p.startswith("teste") for p in parts):
            raise SystemExit("o teste só roda depois do congelamento (e8_cli avaliar)")
        _rodar(r.dados, parts, r.grupo, r.c, r.r, r.freq, r.estado, r.saida, r.threads, r.n)
        return 0

    if r.cmd == "juntar":
        from . import e8_avaliacao as A8
        rels = [json.load(open(os.path.join(r.dev_dir, f))) for f in ("comum.json", "s1.json", "s2.json")]
        ts = {p: _ler(r.dados, p) for p in rels[0]["particoes"]}
        out = {"sistemas": {}, "comparacoes": {}, "dev_comp": {}}
        S = {p: {n: v for rel in rels for n, v in rel["particoes"][p].items()} for p in ts}
        resumo = lambda v: {k: v[k] for k in v if k not in ("resultados", "postos", "postos_correto")}  # noqa: E731
        out["sistemas"] = {n: resumo(v) for n, v in S["dev"].items()}
        if "dev_comp" in S:
            out["dev_comp"] = {n: resumo(v) for n, v in S["dev_comp"].items()}
        D = out["comparacoes"]
        for k in (1, 2):
            D.update(A8.comparacoes(S["dev"], ts["dev"], k))
        json.dump(out, open(os.path.join(r.dev_dir, "dev.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(D, ensure_ascii=False))
        return 0

    if r.cmd == "portao":
        from . import e8_avaliacao as A8
        det, passa = A8.portao(r.dev_dir)
        print(json.dumps({"detalhe": det, "passa": passa}, ensure_ascii=False, indent=1))
        return 0
    if r.cmd == "congelar":
        return _congelar(r)

    if r.cmd == "avaliar":
        from . import e8_avaliacao as A8  # noqa: F401
        prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
        erros = conferir_protocolo(prot)
        if erros:
            raise SystemExit("protocolo divergente, teste não roda: %s" % erros)
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe: o teste roda uma vez só" % r.saida)
        os.makedirs(r.saida)
        g = prot["grupos"][r.grupo]
        json.dump({"inicio": time.strftime("%Y-%m-%dT%H:%M:%S"), "grupo": r.grupo, "protocolo_sha256": _sha(os.path.join(r.protocolo, "protocolo.json"))},
                  open(os.path.join(r.saida, "aberto.json"), "w"))
        _rodar(prot["dados"]["dir"], g["particoes"], g["grupo"], g.get("c"), g.get("r"), g.get("freq"), os.path.join(r.saida, "estado"),
               os.path.join(r.saida, "resultado.json"), prot["threads"], None)
        return 0

    if r.cmd == "relatorio":
        from . import e8_avaliacao as A8
        prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
        com = json.load(open(os.path.join(r.teste_dir, "comum", "resultado.json")))
        out = {"protocolo_sha256": _sha(os.path.join(r.protocolo, "protocolo.json")), "sementes": {}}
        for k in (1, 2):
            p = "teste_s%d" % k
            sk = json.load(open(os.path.join(r.teste_dir, "s%d" % k, "resultado.json")))
            ts = _ler(prot["dados"]["dir"], p)
            S = dict(com["particoes"][p], **sk["particoes"][p])
            D = A8.comparacoes(S, ts, k)
            resumo = {n: {kk: v[kk] for kk in v if kk not in ("resultados", "postos", "postos_correto")} for n, v in S.items()}
            crit = A8.criterios(resumo, D, k)
            out["sementes"][p] = {"sistemas": resumo, "comparacoes": D, "criterios": crit, "passa": all(crit.values())}
        out["passa"] = all(v["passa"] for v in out["sementes"].values())
        destino = os.path.join(r.teste_dir, "teste.json")
        if os.path.exists(destino):
            raise SystemExit("%s já existe" % destino)
        json.dump(out, open(destino, "w"), ensure_ascii=False, indent=1)
        print(json.dumps({p: {"criterios": v["criterios"], "passa": v["passa"]} for p, v in out["sementes"].items()}, ensure_ascii=False, indent=1))
        print("passa", out["passa"])
        return 0
    return 1


def _sha(caminho):
    return hashlib.sha256(open(caminho, "rb").read()).hexdigest()


def _hashes_codigo():
    aqui = os.path.dirname(os.path.abspath(__file__))
    return {f: _sha(os.path.join(aqui, f)) for f in sorted(os.listdir(aqui)) if f.endswith(".py")}


def _arquivos(prot):
    """(rótulo, caminho) de cada artefato congelado: partições de dados, checkpoints, tabelas e o resultado do dev"""
    d = prot["dados"]["dir"]
    out = [("dados/" + f, os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".jsonl") or f == "manifesto.json"]
    for k, g in sorted(prot["grupos"].items()):
        if k == "comum":
            continue
        out += [("C%s/%s" % (k, f), os.path.join(g["c"], f)) for f in ("codificador.pt", "compat.json", "palavras.json", "treino.json")]
        out += [("R%s" % k, g["r"]), ("freq_s%s" % k, g["freq"])]
    return out + [("dev.json", os.path.join(prot["dev_dir"], "dev.json"))]


def conferir_protocolo(prot):
    """-> divergências entre o protocolo congelado e o disco (vazia = o teste pode rodar)"""
    erros = ["código: %s" % f for f, h in _hashes_codigo().items() if prot["codigo"].get(f) != h]
    erros += ["código ausente: %s" % f for f in prot["codigo"] if f not in _hashes_codigo()]
    agora = dict(_arquivos(prot))
    for rot in sorted(set(agora) | set(prot["artefatos"])):
        if rot not in agora or not os.path.exists(agora[rot]) or _sha(agora[rot]) != prot["artefatos"].get(rot):
            erros.append("artefato: %s" % rot)
    return erros


def _congelar(r):
    from . import e8_avaliacao as A8
    if os.path.exists(r.saida):
        raise SystemExit("%s já existe" % r.saida)
    det, passa = A8.portao(r.dev_dir)
    if not passa:
        raise SystemExit("portão não passou no dev: %s" % det)
    ab = lambda x: os.path.abspath(os.path.expanduser(x))  # noqa: E731
    grupos = {"comum": {"grupo": "comum", "particoes": ["teste_s1", "teste_s2"]}}
    for k in (1, 2):
        grupos[str(k)] = {"grupo": str(k), "particoes": ["teste_s%d" % k], "c": ab(r.c[k - 1]), "r": ab(r.r[k - 1]), "freq": ab(r.freq[k - 1])}
    prot = {"versao": "lia-e8-protocolo/1", "congelado_em": time.strftime("%Y-%m-%dT%H:%M:%S"), "dados": {"dir": ab(r.dados),
            "hash_conjunto": json.load(open(os.path.join(r.dados, "manifesto.json")))["hash_conjunto"]}, "dev_dir": ab(r.dev_dir),
            "portao_dev": det, "criterios": "docs/avaliacao/E8.md §6, os mesmos no teste", "threads": r.threads, "grupos": grupos,
            "codigo": _hashes_codigo()}
    prot["artefatos"] = {rot: _sha(cam) for rot, cam in _arquivos(prot)}
    os.makedirs(r.saida)
    destino = os.path.join(r.saida, "protocolo.json")
    json.dump(prot, open(destino, "w"), ensure_ascii=False, indent=1)
    os.chmod(destino, 0o444)
    print("protocolo", destino, _sha(destino), "artefatos", len(prot["artefatos"]), "código", len(prot["codigo"]))
    return 0


def _rodar(dados, parts, grupo, c, rck, freq_tab, estado, saida, threads, n):
    """roda os sistemas do grupo (comum | 1 | 2) nas partições pelo runtime e grava o resultado completo em `saida`"""
    import torch
    from . import agente_runtime as R, e5_avaliacao as EA, e8_avaliacao as A8, e8_intencao as I, e8_modelo as MO, gerador_treino as GT
    torch.set_num_threads(threads)
    man = json.load(open(os.path.join(dados, "manifesto.json")))
    if grupo == "comum":
        sis = {"fonte": (R.ordem_fonte, None, R.ORCAMENTO), "aleatorio": (MO.ordem_aleatoria, None, R.ORCAMENTO), "exaustiva": (R.ordem_fonte, None, 0)}
    else:
        k = int(grupo)
        freq = R.ordem_frequencia(json.load(open(freq_tab)))
        cod, vocab, _dc = MO.carregar_codificador(os.path.join(c, "codificador.pt"))
        pesos = json.load(open(os.path.join(c, "compat.json")))["pesos"]; kw = json.load(open(os.path.join(c, "palavras.json")))
        mr, _dr = GT.carregar(rck)
        memo = {}
        base_r = R.ordem_modelo(mr, gerar=False, ordenar=True)

        def ordem_r(ctx, cands):                      # a ordem do Rk é calculada uma vez por tarefa e reaproveitada pelo Dk
            ch = (ctx["fonte"], ctx["pedido"])
            if ch not in memo:
                memo[ch] = base_r(ctx, cands)
            return memo[ch]
        ouro = {}
        for p in parts:
            for t in _ler(dados, p):
                ouro[(t["fonte"], t["pedido"])] = t["intencao"]
        int_c = MO.intencao_neural(cod, vocab)
        int_k = lambda ctx: MO.intencao_palavras(kw, I.instrucao(ctx["pedido"]), ctx["fonte"], ctx["nome"], ctx["pedido"])  # noqa: E731
        sis = {"freq_s%d" % k: (freq, None, R.ORCAMENTO),
               "C%d" % k: (MO.ordem_intencao(int_c, pesos, freq, "intencao_neural"), int_c, R.ORCAMENTO),
               "K%d" % k: (MO.ordem_intencao(int_k, pesos, freq, "palavras_chave"), int_k, R.ORCAMENTO),
               "Coraculo%d" % k: (MO.ordem_intencao(lambda ctx: ouro[(ctx["fonte"], ctx["pedido"])], pesos, freq, "intencao_ouro"), None, R.ORCAMENTO),
               "R%d" % k: (ordem_r, None, R.ORCAMENTO),
               "D%d" % k: (MO.ordem_intencao(int_c, pesos, ordem_r, "intencao_neural+R"), int_c, R.ORCAMENTO)}
    rel = {"grupo": grupo, "dados": man["hash_conjunto"], "particoes": {}}
    for p in parts:
        ts = _ler(dados, p); ts = ts[:n] if n else ts
        rel["particoes"][p] = {}
        for nome, (prio, intf, orc) in sis.items():
            dest = os.path.join(estado, p, nome); os.makedirs(dest, exist_ok=True)
            t0 = time.time()
            rs = EA.avaliar_agente(ts, nome, prio, dest, log=lambda x: None, orcamento=orc)
            seg = round(time.time() - t0, 1)
            postos = {}
            for t in ts:
                ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
                postos[t["id"]] = A8.postos_da_ordem(X6ordem(dest, nome, t["id"]), [c["id"] for c in cands])
            res = {"runtime": dict(EA.resumo_agente(rs), abstencoes=sum(x["decisao"] == "abstem" for x in rs), segundos_total=seg, rss_mb=_rss()),
                   "usa_pedido": A8.usa_pedido(postos, ts), "acerto_pareado": A8.acerto_pareado(postos, ts), "ranking": A8.ranking(postos, ts),
                   "mesmo_pedido": A8.mesmo_pedido(postos, ts), "por_combo": A8.por_grupo(postos, ts, rs, "combo"),
                   "por_classe": A8.por_grupo(postos, ts, rs, "classe"), "resultados": rs, "postos_correto": {t["id"]: postos[t["id"]][t["correto"]] for t in ts},
                   "postos": postos}
            if intf is not None:
                its = [intf(R.w_contexto(t)[0]) for t in ts]
                res["intencao"] = MO.exatidao(its, ts)
                por = {}
                for it, t in zip(its, ts):
                    por.setdefault(t["combo"], []).append(I.canonica(it) == I.canonica(t["intencao"]) if I.validar(it, t)[0] else False)
                res["intencao"]["exata_por_combo"] = {cb: round(sum(v) / len(v), 3) for cb, v in sorted(por.items())}
            rel["particoes"][p][nome] = res
            print(p, nome, json.dumps({"resolvidas_pct": res["runtime"]["resolvidas_pct"], "usa_pedido": res["usa_pedido"]["usa_pedido"],
                                       "ic": res["usa_pedido"]["ic95_pares"], "mrr": res["ranking"]["mrr"], "intencao_exata": res.get("intencao", {}).get("exata"),
                                       "invalidos": res["runtime"]["patches_invalidos_pct"], "falsos": res["runtime"]["falsos_concluido"],
                                       "abst": res["runtime"]["abstencoes"], "s": seg}, ensure_ascii=False), flush=True)
            tmp = saida + ".tmp"; json.dump(rel, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, saida)


def X6ordem(dest, nome, tid):
    from . import e6_avaliacao as X6
    return X6.ordem_salva(dest, nome, tid)


if __name__ == "__main__":
    sys.exit(main())

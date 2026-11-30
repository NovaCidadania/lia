"""CLI do E7 (separada da cli.py, cujo hash está congelado no protocolo do E6).
  python -m lia_neural.e7_cli dados     --saida DIR --freq TABELA_E6 --e6 DIR_DADOS_E6
  python -m lia_neural.e7_cli treinar   --dados DIR --init CKPT --saida DIR --semente K
  python -m lia_neural.e7_cli dev       --dados DIR --modelo NOME=CKPT ... --saida JSON        (portão no dev contrafactual)
  python -m lia_neural.e7_cli congelar  --dados DIR --modelo NOME=CKPT ... --freq-protocolo DIR_PROTOCOLO_E6 --dev JSON --saida DIR
  python -m lia_neural.e7_cli avaliar   --protocolo DIR --particao teste_s3 --sistemas ... --estado DIR --saida JSON
  python -m lia_neural.e7_cli relatorio --protocolo DIR --resultados DIR --saida JSON"""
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


def _bloco(args):
    from . import e7_contrastivo as Z
    part, sem, b, ns, nmc, nmp, freq = args
    return Z.gerar_bloco(part, sem, b, ns, nmc, nmp, json.load(open(freq)))


def _teste(args):
    from . import e6_contrafactual as X
    return X.gerar_particao(*args)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="e7")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dados"); d.add_argument("--saida", required=True); d.add_argument("--freq", required=True); d.add_argument("--e6", required=True)
    d.add_argument("--blocos", type=int, default=8); d.add_argument("--treino-bloco", default="225,375,75", help="simples,mesmo_codigo,mesmo_pedido")
    d.add_argument("--dev", default="60,150,40"); d.add_argument("--teste", default="120,45"); d.add_argument("--processos", type=int, default=4)
    t = sub.add_parser("treinar"); t.add_argument("--dados", required=True); t.add_argument("--init", required=True); t.add_argument("--saida", required=True)
    t.add_argument("--semente", type=int, required=True); t.add_argument("--passos", type=int, default=800); t.add_argument("--threads", type=int, default=2)
    t.add_argument("--avaliar-cada", type=int, default=100)
    v = sub.add_parser("dev"); v.add_argument("--dados", required=True); v.add_argument("--modelo", action="append", default=[]); v.add_argument("--saida", required=True)
    v.add_argument("--freq", action="append", default=[], help="NOME=tabela.json"); v.add_argument("--threads", type=int, default=4)
    c = sub.add_parser("congelar"); c.add_argument("--dados", required=True); c.add_argument("--modelo", action="append", default=[])
    c.add_argument("--protocolo-e6", required=True); c.add_argument("--dev", required=True); c.add_argument("--saida", required=True)
    a = sub.add_parser("avaliar"); a.add_argument("--protocolo", required=True); a.add_argument("--particao", required=True); a.add_argument("--sistemas", required=True)
    a.add_argument("--estado", required=True); a.add_argument("--saida", required=True); a.add_argument("--threads", type=int, default=2)
    rr = sub.add_parser("relatorio"); rr.add_argument("--protocolo", required=True); rr.add_argument("--resultados", required=True); rr.add_argument("--saida", required=True)
    r = ap.parse_args(argv)

    if r.cmd == "dados":
        resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
        import multiprocessing as mp
        from . import e5_programas as P, e6_contrafactual as X, e7_contrastivo as Z
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        tb = [int(x) for x in r.treino_bloco.split(",")]; dv = [int(x) for x in r.dev.split(",")]; te = [int(x) for x in r.teste.split(",")]
        jobs = [("treino", 1, b, tb[0], tb[1], tb[2], r.freq) for b in range(r.blocos)] + [("dev", 1, 0, dv[0], dv[1], dv[2], r.freq)]
        with mp.get_context("fork").Pool(r.processos) as pool:
            blocos = pool.map(_bloco, jobs, chunksize=1)
            testes = pool.map(_teste, [("teste", 3, te[0], te[1]), ("teste", 4, te[0], te[1])])
        ds = {"treino": [x for b in blocos[:-1] for x in b], "dev": blocos[-1], "teste_s3": testes[0], "teste_s4": testes[1]}
        # vazamento: treino × dev (famílias/nomes/esqueletos do E5 por partição); teste (construções do E6) × treino/dev; teste × teste do E6
        erros = []
        fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
        esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
        for a_, b_ in (("treino", "dev"), ("treino", "teste_s3"), ("treino", "teste_s4"), ("dev", "teste_s3"), ("dev", "teste_s4")):
            if fam[a_] & fam[b_]:
                erros.append("famílias %s/%s" % (a_, b_))
            if esq[a_] & esq[b_]:
                erros.append("esqueletos %s/%s" % (a_, b_))
        refs_e6 = {t["ref"] for k in ("teste_s1", "teste_s2") for t in _ler(r.e6, k)}
        rep = {k: sum(t["ref"] in refs_e6 for t in ds[k]) for k in ("teste_s3", "teste_s4")}
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        bal = collections.Counter(t["chave_conserto"] for t in ds["treino"]) if "chave_conserto" in ds["treino"][0] else None
        man = {"versao": Z.VERSAO, "gerador_sha256": {m.__name__: hashlib.sha256(open(m.__file__, "rb").read()).hexdigest() for m in (Z, X, P)},
               "freq_para_negativos": r.freq, "referencias_repetidas_do_teste_e6": rep, "particoes": {}}
        for k, v in ds.items():
            man["particoes"][k] = {"n": len(v), "hash": P.hash_part(v), "familias": len({t["familia"] for t in v}),
                                   "tipos": dict(collections.Counter(t["contrafactual"] + ("/nao_sei" if t["tipo"] == "nao_sei" else "") for t in v))}
        man["hash_conjunto"] = hashlib.sha256(json.dumps(man["particoes"], sort_keys=True).encode()).hexdigest()
        _grava(r.saida, ds, man)
        for f in os.listdir(r.saida):
            if f.startswith("teste"):
                os.chmod(os.path.join(r.saida, f), 0o444)
        print(json.dumps(man, ensure_ascii=False, indent=1))
        return 0

    if r.cmd == "treinar":
        from . import e7_treino as T
        res = T.treinar(_ler(r.dados, "treino"), _ler(r.dados, "dev"), r.init, r.saida, semente=r.semente, passos=r.passos, threads=r.threads,
                        avaliar_cada=r.avaliar_cada, log=lambda x: print(x, flush=True))
        print(json.dumps({k: res[k] for k in ("melhor", "segundos")}))
        return 0

    if r.cmd == "dev":
        import torch
        from . import agente_runtime as R, e7_treino as T, gerador_treino as GT
        torch.set_num_threads(r.threads)
        dev = _ler(r.dados, "dev"); out = {"n": len(dev), "sistemas": {}}
        mc = [t for t in dev if t["contrafactual"] == "mesmo_codigo"]
        for spec in r.freq:          # sistemas que ignoram o pedido: postos pela frequência
            nome, cam = spec.split("=", 1); pr = R.ordem_frequencia(json.load(open(cam)))
            postos = {}
            for t in mc:
                ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx); o, _ = pr(ctx, cands)
                postos[t["id"]] = {c["id"]: i + 1 for i, c in enumerate(o)}
            out["sistemas"][nome] = {"usa_pedido_completo": T.usa_pedido_completo(postos, mc),
                                     "mrr_completo": round(sum(1 / postos[t["id"]][t["correto"]] for t in mc) / len(mc), 4)}
            print(nome, json.dumps(out["sistemas"][nome]), flush=True)
        for spec in r.modelo:
            nome, cam = spec.split("=", 1); m, dd = GT.carregar(cam); t0 = time.time()
            postos = {t["id"]: T.postos_completos(m, t) for t in mc}
            out["sistemas"][nome] = {"checkpoint": cam, "sha256": GT.sha256_arquivo(cam), "passo": dd["passo"],
                                     "usa_pedido_completo": T.usa_pedido_completo(postos, mc), "pareado": T.dev_pareado(m, mc),
                                     "mrr_completo": round(sum(1 / postos[t["id"]][t["correto"]] for t in mc) / len(mc), 4), "segundos": round(time.time() - t0, 1)}
            print(nome, json.dumps(out["sistemas"][nome]), flush=True)
            json.dump(out, open(r.saida, "w"), ensure_ascii=False, indent=1)
        json.dump(out, open(r.saida, "w"), ensure_ascii=False, indent=1)
        return 0

    if r.cmd == "congelar":
        from . import e6_avaliacao as X6, e7_avaliacao as X7
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe" % r.saida)
        os.makedirs(r.saida)
        p6 = json.load(open(os.path.join(r.protocolo_e6, "PROTOCOLO.json")))
        man = json.load(open(os.path.join(r.dados, "manifesto.json")))
        ck = {}
        for spec in r.modelo:
            nome, cam = spec.split("=", 1)
            ck[nome] = {"caminho": os.path.abspath(cam), "sha256": X6.sha(cam), "extras": json.load(open(cam + ".json")).get("extras")}
        prot = {"versao": X7.VERSAO, "congelado_em": time.strftime("%Y-%m-%d %H:%M:%S"),
                "dados": {"dir": os.path.abspath(r.dados), "hash_conjunto": man["hash_conjunto"], "particoes": {k: v["hash"] for k, v in man["particoes"].items()}},
                "codigo": X7.hashes_codigo(), "checkpoints": ck, "tabelas_frequencia": p6["tabelas_frequencia"], "dev": {"arquivo": os.path.abspath(r.dev), "sha256": X6.sha(r.dev)},
                "matriz": {"teste_s3": ["fonte", "freq_s1", "freq_s2", "Q1", "Q2", "R1", "R2", "exaustiva"],
                           "teste_s4": ["fonte", "freq_s1", "freq_s2", "Q1", "Q2", "R1", "R2", "exaustiva"]},
                "sementes_pareadas": {"1": {"dados": "teste_s3", "freq": "freq_s1", "neural": "R1", "anterior": "Q1"},
                                      "2": {"dados": "teste_s4", "freq": "freq_s2", "neural": "R2", "anterior": "Q2"}},
                "regra_de_decisao": X7.REGRA}
        json.dump(prot, open(os.path.join(r.saida, "PROTOCOLO.json"), "w"), ensure_ascii=False, indent=1)
        os.chmod(os.path.join(r.saida, "PROTOCOLO.json"), 0o444)
        print(json.dumps({k: prot[k] for k in ("congelado_em", "dados", "checkpoints")}, ensure_ascii=False, indent=1))
        return 0

    if r.cmd == "avaliar":
        import torch
        from . import agente_runtime as R, e5_avaliacao as EA, e6_avaliacao as X6, e7_avaliacao as X7, gerador_treino as GT
        torch.set_num_threads(r.threads)
        prot = json.load(open(os.path.join(r.protocolo, "PROTOCOLO.json")))
        erros = X7.conferir(prot)
        if erros:
            raise SystemExit("divergência do protocolo congelado: " + "; ".join(erros))
        if r.particao not in prot["matriz"]:
            raise SystemExit("partição fora da matriz")
        ts = _ler(prot["dados"]["dir"], r.particao)
        alvos = {t["id"]: X6.alvo_id(t) for t in ts}
        rel = json.load(open(r.saida)) if os.path.exists(r.saida) else {"protocolo": X6.sha(os.path.join(r.protocolo, "PROTOCOLO.json")),
                                                                         "particao": r.particao, "n": len(ts), "sistemas": {}}
        rel["alvo_na_enumeracao"] = sum(v is not None for v in alvos.values())
        for sis in r.sistemas.split(","):
            orc = R.ORCAMENTO
            if sis == "fonte":
                prio, meta = R.ordem_fonte, {}
            elif sis == "exaustiva":
                prio, meta, orc = R.ordem_fonte, {"aviso": "referência superior; orçamento desigual"}, 0
            elif sis in prot["tabelas_frequencia"]:
                c_ = prot["tabelas_frequencia"][sis]; prio, meta = R.ordem_frequencia(json.load(open(c_["caminho"]))), c_
            else:
                c_ = prot["checkpoints"][sis]; m, dd = GT.carregar(c_["caminho"])
                prio, meta = R.ordem_modelo(m, gerar=False, ordenar=True), {"sha256": c_["sha256"], "passo": dd["passo"]}
            dest = os.path.join(r.estado, r.particao, sis); os.makedirs(dest, exist_ok=True)
            print("==", sis, r.particao, len(ts), flush=True); t0 = time.time()
            rs = EA.avaliar_agente(ts, sis, prio, dest, log=lambda x: None, orcamento=orc)
            res = EA.resumo_agente(rs); res["segundos_total"] = round(time.time() - t0, 1)
            res["rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
            ns = [x for x in rs if x["tipo"] == "nao_sei"]
            res["abstencoes_corretas"] = "%d/%d" % (sum(x["decisao"] == "abstem" for x in ns), len(ns))
            res["contrafactual"] = X6.contrafactual(ts, rs, dest, sis, alvos)
            res["usa_pedido_ic"] = X7.usa_pedido_ic(ts, dest, sis, alvos)
            if sis in prot["checkpoints"]:
                for x in rs:
                    x["neural_pontuou"] = X6.neural_pontuou(dest, sis, x["id"])
                res["sem_pontuacao_neural"] = sum(not x["neural_pontuou"] for x in rs)
            rel["sistemas"][sis] = {"meta": meta, "resumo": res, "por_familia": X6.por_familia(rs), "resultados": rs}
            print(json.dumps({k: res[k] for k in ("resolvidas", "resolvidas_pct", "intervalo_resolvidas_wilson95", "falsos_concluido", "patches_invalidos_pct",
                                                  "abstencoes_corretas", "segundos_por_tarefa", "rss_mb", "usa_pedido_ic")}, ensure_ascii=False), flush=True)
            tmp = r.saida + ".tmp"; json.dump(rel, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, r.saida)
        return 0

    if r.cmd == "relatorio":
        from . import e7_avaliacao as X7
        out = X7.relatorio(r.protocolo, r.resultados)
        json.dump(out, open(r.saida, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out["sementes"], ensure_ascii=False, indent=1)); print(out["decisao"])
        return 0


if __name__ == "__main__":
    sys.exit(main())

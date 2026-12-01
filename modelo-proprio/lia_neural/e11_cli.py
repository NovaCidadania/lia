"""CLI do E11 (docs/avaliacao/E11.md).
  python -m lia_neural.e11_cli dados      --saida DIR [--semente 1] [--processos 4]   (dev, dev_ood, teste, teste_ood; teste* em 0444)
  python -m lia_neural.e11_cli a-dev      --dados DIR --saida DIR [--processos 4]     (E11a no dev e dev_ood; nunca o teste)
  python -m lia_neural.e11_cli a-portao   --dev-dir DIR                               (portão A pré-registrado)
  python -m lia_neural.e11_cli a-congelar --dados DIR --dev-dir DIR --saida DIR       (só se o portão A passou)
  python -m lia_neural.e11_cli a-teste    --protocolo DIR --saida DIR                 (uma vez; confere hashes)"""
import argparse, hashlib, json, os, resource, sys, time
from multiprocessing import Pool

from . import e11_avaliacao as A, e11_tarefas as T, e11_verificador as V

PARTES_AVAL = (("dev", 500), ("dev_ood", 200), ("teste", 500), ("teste_ood", 200))
BLOCO = 50
CODIGO = ("e11_tarefas.py", "e11_sandbox.py", "e11_verificador.py", "e11_avaliacao.py", "e11_cli.py", "e9_tarefas.py", "e4_sandbox.py",
          "e5_programas.py", "e8_intencao.py")


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(cam):
    return hashlib.sha256(open(cam, "rb").read()).hexdigest()


def _bloco(args):
    part, semente, b, n = args
    ts, desc = T.gerar_particao(part, n, semente * 1000 + b)
    return part, b, ts, desc


def _ler(cam):
    return [json.loads(l) for l in open(cam)]


def cmd_dados(r):
    if os.path.exists(r.saida):
        raise SystemExit("%s já existe" % r.saida)
    t0 = time.time()
    jobs = [(p, r.semente, b, min(BLOCO, n - b * BLOCO)) for p, n in PARTES_AVAL for b in range((n + BLOCO - 1) // BLOCO)]
    with Pool(r.processos) as pool:
        res = pool.map(_bloco, jobs)
    ds, desc = {}, {}
    for part, b, ts, d in sorted(res, key=lambda x: (x[0], x[1])):
        ds.setdefault(part, []).extend(ts)
        for k, v in d.items():
            desc.setdefault(part, {}).setdefault(k, 0)
            desc[part][k] += v
    erros = T.sem_vazamento(ds)
    if erros:
        raise SystemExit("vazamento: %s" % erros)
    os.makedirs(r.saida)
    man = {"versao": T.VERSAO, "semente": r.semente, "particoes": {}, "descartes": desc, "codigo": {c: _sha(os.path.join(os.path.dirname(__file__), c)) for c in CODIGO}}
    for part, ts in ds.items():
        cam = os.path.join(r.saida, part + ".jsonl")
        with open(cam, "w") as f:
            for t in ts:
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        man["particoes"][part] = {"n": len(ts), "hash": T.hash_part(ts), "sha256_arquivo": _sha(cam)}
        if part.startswith("teste"):
            os.chmod(cam, 0o444)
        else:
            import collections
            man["particoes"][part].update({"familias": len({t["familia"] for t in ts}), "niveis": dict(collections.Counter(t["nivel"] for t in ts)),
                                           "tipos": dict(collections.Counter(t["tipo"] for t in ts)), "n_defeitos": dict(collections.Counter(t["n_defeitos"] for t in ts))})
    man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in sorted(man["particoes"].items())}).encode()).hexdigest()
    man["segundos"] = round(time.time() - t0, 1)
    man["rss_mb"] = _rss()
    json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in man["particoes"].items() if not k.startswith("teste")}, ensure_ascii=False))
    print("teste", {k: v["n"] for k, v in man["particoes"].items() if k.startswith("teste")}, "hash_conjunto", man["hash_conjunto"], "descartes", desc,
          "segundos", man["segundos"], "rss", man["rss_mb"])


_CACHE = None


def _aval(t):
    return V.avaliar_tarefa(t, _CACHE)


def _init(c):
    global _CACHE
    _CACHE = c


def _rodar(dados, parts, saida, processos):
    os.makedirs(saida, exist_ok=True)
    cache = os.path.join(saida, "cache")
    out = {}
    for part in parts:
        ts = _ler(os.path.join(dados, part + ".jsonl"))
        t0 = time.time()
        with Pool(processos, initializer=_init, initargs=(cache,)) as pool:
            rs = pool.map(_aval, ts, chunksize=4)
        with open(os.path.join(saida, "resultados_%s.jsonl" % part), "w") as f:
            for x in rs:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        out[part] = A.resumo(rs)
        out[part]["segundos_parede"] = round(time.time() - t0, 1)
        v = out[part]["verificadores"]
        print(part, json.dumps({nm: {k: v[nm][k] for k in ("unidades", "aceita_ok", "falso_aceite", "falso_rejeite", "abstencao_pct", "aceite_indeterminado_pct")}
                                for nm in v}, ensure_ascii=False))
        print(part, "ouro/busca/exaustivo verificada_ok e falsos:",
              json.dumps({nm: {pr: [v[nm]["pipelines"][pr]["verificada_ok"], v[nm]["pipelines"][pr]["falsos_concluidos"]] for pr in A.PROPOSITORES} for nm in v}))
        print(part, "custo", json.dumps(out[part]["custo"]), "rss", _rss())
    out["rss_mb"] = _rss()
    return out


def cmd_a_dev(r):
    out = _rodar(r.dados, ("dev", "dev_ood"), r.saida, r.processos)
    out["dados_manifesto_sha256"] = _sha(os.path.join(r.dados, "manifesto.json"))
    json.dump(out, open(os.path.join(r.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)


def cmd_a_portao(r):
    s = json.load(open(os.path.join(r.dev_dir, "resumo.json")))
    rss = max(s["rss_mb"]["proprio"], s["rss_mb"]["filhos"])
    res = A.portao_a(s["dev"], s["dev_ood"], rss)
    res["comparacoes"] = {p: s[p]["comparacoes"] for p in ("dev", "dev_ood")}
    json.dump(res, open(os.path.join(r.dev_dir, "portao_a.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(res, indent=1, ensure_ascii=False))


def cmd_a_congelar(r):
    p = json.load(open(os.path.join(r.dev_dir, "portao_a.json")))
    if not p["passa"]:
        raise SystemExit("portão A não passou: o teste não pode ser aberto")
    if os.path.exists(r.saida):
        raise SystemExit("%s já existe" % r.saida)
    os.makedirs(r.saida)
    d = os.path.dirname(__file__)
    prot = {"codigo": {c: _sha(os.path.join(d, c)) for c in CODIGO}, "dados": {"dir": os.path.abspath(r.dados), "manifesto": _sha(os.path.join(r.dados, "manifesto.json"))},
            "portao_a": _sha(os.path.join(r.dev_dir, "portao_a.json")), "resumo_dev": _sha(os.path.join(r.dev_dir, "resumo.json"))}
    json.dump(prot, open(os.path.join(r.saida, "protocolo.json"), "w"), indent=1)
    print(json.dumps(prot, indent=1), _sha(os.path.join(r.saida, "protocolo.json")))


def cmd_a_teste(r):
    prot = json.load(open(os.path.join(r.protocolo, "protocolo.json")))
    d = os.path.dirname(__file__)
    for c, h in prot["codigo"].items():
        if _sha(os.path.join(d, c)) != h:
            raise SystemExit("código alterado depois do congelamento: %s" % c)
    if _sha(os.path.join(prot["dados"]["dir"], "manifesto.json")) != prot["dados"]["manifesto"]:
        raise SystemExit("dados alterados depois do congelamento")
    if os.path.exists(r.saida):
        raise SystemExit("%s já existe: o teste roda uma vez só" % r.saida)
    out = _rodar(prot["dados"]["dir"], ("teste", "teste_ood"), r.saida, r.processos)
    out["protocolo_sha256"] = _sha(os.path.join(r.protocolo, "protocolo.json"))
    rss = max(out["rss_mb"]["proprio"], out["rss_mb"]["filhos"])
    out["portao_no_teste"] = A.portao_a(out["teste"], out["teste_ood"], rss)
    json.dump(out, open(os.path.join(r.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(out["portao_no_teste"], indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("dados"); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, default=1); a.add_argument("--processos", type=int, default=4)
    a = sub.add_parser("a-dev"); a.add_argument("--dados", required=True); a.add_argument("--saida", required=True); a.add_argument("--processos", type=int, default=4)
    a = sub.add_parser("a-portao"); a.add_argument("--dev-dir", required=True)
    a = sub.add_parser("a-congelar"); a.add_argument("--dados", required=True); a.add_argument("--dev-dir", required=True); a.add_argument("--saida", required=True)
    a = sub.add_parser("a-teste"); a.add_argument("--protocolo", required=True); a.add_argument("--saida", required=True); a.add_argument("--processos", type=int, default=4)
    r = ap.parse_args(argv)
    {"dados": cmd_dados, "a-dev": cmd_a_dev, "a-portao": cmd_a_portao, "a-congelar": cmd_a_congelar, "a-teste": cmd_a_teste}[r.cmd](r)


if __name__ == "__main__":
    sys.exit(main())

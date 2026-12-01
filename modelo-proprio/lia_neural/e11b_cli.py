"""CLI do E11b (docs/avaliacao/E11.md §8 e adendo §12). Só roda depois do portão A.
  python -m lia_neural.e11b_cli dados   --dados-a DIR --portao-a ARQ --saida DIR [--n 6000] [--processos 6]
  python -m lia_neural.e11b_cli treinar --dados-b DIR --saida DIR --semente K --variante completo|sem_pedido|sem_estado|sem_feedback
  python -m lia_neural.e11b_cli dev     --dados-a DIR --modelos DIR --saida DIR [--processos 4]   (dev e dev_ood; nunca o teste)
  python -m lia_neural.e11b_cli portao  --dev-dir DIR"""
import argparse, hashlib, json, os, random, resource, sys, time
from multiprocessing import Pool

from . import e5_programas as P, e11_avaliacao as A, e11_tarefas as T, e11b_ambiente as E

PARTES_AVAL = ("dev", "dev_ood", "teste", "teste_ood")
BLOCO = 100
NOMES_FIXOS = {q: "n%s" % q for q in ("f", "xs", "k", "m", "d", "x", "i", "a", "s")}


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(cam):
    return hashlib.sha256(open(cam, "rb").read()).hexdigest()


def _ler(cam):
    return [json.loads(l) for l in open(cam)]


def esqueletos_avaliacao():
    """esqueletos possíveis de TODAS as famílias das partições de avaliação, calculados das definições das famílias
    (nomes e constantes canonizados pelo P.esqueleto) — sem ler nenhum arquivo de avaliação"""
    out = set()
    c = {"cp": 3, "ct": 2, "cs": 0}
    for fam in T.familias():
        if T.particao_familia(fam) in PARTES_AVAL:
            t = fam.split("|")[0]
            cc = dict(c, cs=int(fam.split("|")[2][1:]) if fam.split("|")[2].startswith("c") else 0)
            for est in T.ESTRUTURAS[t]:
                out.add(P.esqueleto(T.referencia(fam, est, NOMES_FIXOS, cc)))
    return out


def _bloco(args):
    semente, b, n, cache, esq = args
    ts, desc = T.gerar_particao("treino", n, semente * 1000 + b)
    exs, mantidas = [], []
    for t in ts:
        if t["esqueleto"] in esq:
            desc["esqueleto_de_avaliacao"] = desc.get("esqueleto_de_avaliacao", 0) + 1
            continue
        mantidas.append(t)
        for rep in range(2):
            passos, fim = E.trajetoria_especialista(t, random.Random("%s|traj|%d" % (t["id"], rep)), cache)
            for est, a, alvo in passos:
                if alvo:
                    amb = E.Ambiente(t, cache)
                    exs.append({"tarefa": t["id"], "familia": t["familia"], "visao": _visao(amb, est), "alvo": a})
    return b, mantidas, exs, desc


def _visao(amb, est):
    from . import e11b_modelo as MO
    return MO.visao(amb, est)


def _dev_passos(args):
    t, cache = args
    passos, _ = E.trajetoria_especialista(t, random.Random("%s|devtraj" % t["id"]), cache)
    amb = E.Ambiente(t, cache)
    return [{"tarefa": t["id"], "familia": t["familia"], "visao": _visao(amb, est), "alvo": a} for est, a, alvo in passos if alvo]


def cmd_dados(r):
    pa = json.load(open(r.portao_a))
    if not pa.get("passa"):
        raise SystemExit("portão A não passou: sem E11b")
    if os.path.exists(r.saida):
        raise SystemExit("%s já existe" % r.saida)
    t0 = time.time()
    cache = os.path.join(r.saida, "cache")
    esq = esqueletos_avaliacao()
    nb = (r.n + BLOCO - 1) // BLOCO
    jobs = [(r.semente, b, min(BLOCO, r.n - b * BLOCO), cache, esq) for b in range(nb)]
    with Pool(r.processos) as pool:
        res = pool.map(_bloco, jobs)
    ts, exs, desc = [], [], {}
    for b, m, e, d in sorted(res, key=lambda x: x[0]):
        ts += m; exs += e
        for k, v in d.items():
            desc[k] = desc.get(k, 0) + v
    dev = _ler(os.path.join(r.dados_a, "dev.jsonl"))
    dvo = _ler(os.path.join(r.dados_a, "dev_ood.jsonl"))
    erros = T.sem_vazamento({"treino": ts, "dev": dev, "dev_ood": dvo})
    if erros:
        raise SystemExit("vazamento: %s" % erros)
    with Pool(r.processos) as pool:
        devp = [x for xs in pool.map(_dev_passos, [(t, cache) for t in dev]) for x in xs]
    os.makedirs(r.saida, exist_ok=True)
    for nome, xs in (("treino_tarefas", ts), ("treino_passos", exs), ("dev_passos", devp)):
        with open(os.path.join(r.saida, nome + ".jsonl"), "w") as f:
            for x in xs:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
    import collections
    man = {"versao": E.VERSAO, "semente": r.semente, "tarefas": len(ts), "familias": len({t["familia"] for t in ts}), "passos_treino": len(exs),
           "passos_dev": len(devp), "acoes_treino": dict(collections.Counter(x["alvo"]["acao"] for x in exs)), "descartes": desc,
           "hash_tarefas": T.hash_part(ts), "sha256": {n: _sha(os.path.join(r.saida, n + ".jsonl")) for n in ("treino_tarefas", "treino_passos", "dev_passos")},
           "dados_a_manifesto": _sha(os.path.join(r.dados_a, "manifesto.json")), "segundos": round(time.time() - t0, 1), "rss_mb": _rss(),
           "origem": "gerador sintético e11_tarefas (sem dados externos); trajetórias do especialista determinístico e11b_ambiente"}
    json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(man, ensure_ascii=False))


def cmd_treinar(r):
    from . import e11b_modelo as MO
    tr = _ler(os.path.join(r.dados_b, "treino_passos.jsonl"))
    dv = _ler(os.path.join(r.dados_b, "dev_passos.jsonl"))
    MO.treinar(tr, dv, r.saida, r.semente, r.variante, passos=r.passos)


# ------------------------------------------------------------------ avaliação no dev
_G = {}


def _init(cache, modelos):
    import torch
    torch.set_num_threads(1)
    _G["cache"] = cache
    _G["modelos"] = modelos
    _G["redes"] = {}


def _politica(nome):
    from . import e11b_modelo as MO
    if nome == "regras":
        return E.politica_regras
    if nome == "busca":
        return E.politica_busca
    if nome == "aleatorio":
        return E.politica_aleatoria(1)
    if nome not in _G["redes"]:
        rede, vocab, var = MO.carregar(os.path.join(_G["modelos"], nome))
        _G["redes"][nome] = MO.politica(rede, vocab, var)
    return _G["redes"][nome]


def _episodios(args):
    t, nomes = args
    out = {}
    for nm in nomes:
        d = E.episodio(t, _politica(nm), _G["cache"])
        out[nm] = E.medir(t, d, _G["cache"])
    return out


SIMPLES = ("regras", "busca", "aleatorio")


def sistemas(modelos):
    return list(SIMPLES) + sorted(d for d in os.listdir(modelos) if os.path.exists(os.path.join(modelos, d, "politica.pt")))


def _rodar(dados, parts, modelos, saida, processos):
    os.makedirs(saida, exist_ok=True)
    nomes = sistemas(modelos)
    out = {"sistemas": nomes}
    for part in parts:
        ts = _ler(os.path.join(dados, part + ".jsonl"))
        t0 = time.time()
        with Pool(processos, initializer=_init, initargs=(os.path.join(saida, "cache"), modelos)) as pool:
            rs = pool.map(_episodios, [(t, nomes) for t in ts], chunksize=2)
        res = {nm: [x[nm] for x in rs] for nm in nomes}
        with open(os.path.join(saida, "resultados_%s.json" % part), "w") as f:
            json.dump(res, f)
        out[part] = {nm: resumo_b(v) for nm, v in res.items()}
        out[part]["segundos_parede"] = round(time.time() - t0, 1)
        for nm in nomes:
            print(part, nm, json.dumps(out[part][nm]))
    out["rss_mb"] = _rss()
    return out


def resumo_b(ms):
    n = len(ms)
    pct = lambda a: round(100.0 * a / max(1, n), 2)  # noqa: E731
    det = [m for m in ms if m["determinada"]]
    ind = [m for m in ms if not m["determinada"]]
    d2 = [m for m in ms if m["n_defeitos"] == 2]
    return {"n": n, "estrito_pct": pct(sum(m["sucesso_estrito"] for m in ms)), "falsos_concluidos": sum(m["falso_concluido"] for m in ms),
            "determinadas_ok_pct": round(100.0 * sum(m["sucesso_estrito"] for m in det) / max(1, len(det)), 2),
            "indeterminadas_ok_pct": round(100.0 * sum(m["sucesso_estrito"] for m in ind) / max(1, len(ind)), 2), "n_indeterminadas": len(ind),
            "dois_defeitos_ok_pct": round(100.0 * sum(m["sucesso_estrito"] for m in d2) / max(1, len(d2)), 2),
            "primeira_ok_pct": pct(sum(m["primeira_ok"] for m in ms)), "primeira_sitio_ok_pct": pct(sum(m["primeira_sitio_ok"] for m in ms)),
            "acoes_media": round(sum(m["acoes"] for m in ms) / max(1, n), 2), "invalidas": sum(m["invalidas"] for m in ms),
            "decisoes": {d: sum(m["decisao"] == d for m in ms) for d in ("verificada", "so_visiveis", "abstem", "pedir_contexto", "abster")}}


def cmd_dev(r):
    out = _rodar(r.dados_a, ("dev", "dev_ood"), r.modelos, r.saida, r.processos)
    json.dump(out, open(os.path.join(r.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)


def _dif(rx, ry, chave, filtro=lambda m: True):
    return A.dif_familias([(a["familia"], a[chave], b[chave]) for a, b in zip(rx, ry) if filtro(a)])


def portao_b(res, k):
    """res: {part: {sistema: [medidas]}}; k = semente. Critérios do §8 (fixados antes do treino)."""
    p = "P-completo-s%d" % k
    c, D = {}, {}
    for part in ("dev", "dev_ood"):
        R = res[part]
        melhor = max(SIMPLES, key=lambda nm: (sum(m["sucesso_estrito"] for m in R[nm]), nm))
        D["%s_melhor_simples" % part] = melhor
        D["%s_P_menos_melhor" % part] = _dif(R[p], R[melhor], "sucesso_estrito")
        for nm in SIMPLES:
            D["%s_P_menos_%s" % (part, nm)] = _dif(R[p], R[nm], "sucesso_estrito")
        D["%s_falsos_P" % part] = sum(m["falso_concluido"] for m in R[p])
    R = res["dev"]
    D["dev_P_menos_sem_pedido_primeira"] = _dif(R[p], R["P-sem_pedido-s%d" % k], "primeira_ok")
    D["dev_P_menos_sem_feedback_2def"] = _dif(R[p], R["P-sem_feedback-s%d" % k], "sucesso_estrito", lambda m: m["n_defeitos"] == 2)
    D["dev_P_menos_sem_estado"] = _dif(R[p], R["P-sem_estado-s%d" % k], "sucesso_estrito")
    D["dev_P_menos_sem_feedback"] = _dif(R[p], R["P-sem_feedback-s%d" % k], "sucesso_estrito")
    D["dev_P_menos_sem_pedido"] = _dif(R[p], R["P-sem_pedido-s%d" % k], "sucesso_estrito")
    c["B1_acima_da_melhor_simples_dev"] = D["dev_P_menos_melhor"]["ic95_pp"][0] > 0
    c["B2_acima_da_melhor_simples_dev_ood"] = D["dev_ood_P_menos_melhor"]["ic95_pp"][0] > 0
    c["B3_zero_falsos_concluidos"] = D["dev_falsos_P"] == 0 and D["dev_ood_falsos_P"] == 0
    c["B4_ablacoes_degradam"] = D["dev_P_menos_sem_pedido_primeira"]["ic95_pp"][0] > 0 and D["dev_P_menos_sem_feedback_2def"]["ic95_pp"][0] > 0
    return {"criterios": c, "passa": all(c.values()), "comparacoes": D}


def cmd_portao(r):
    res = {part: json.load(open(os.path.join(r.dev_dir, "resultados_%s.json" % part))) for part in ("dev", "dev_ood")}
    out = {"semente_%d" % k: portao_b(res, k) for k in (1, 2)}
    out["passa"] = all(v["passa"] for v in out.values())
    json.dump(out, open(os.path.join(r.dev_dir, "portao_b.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: (v["criterios"] if isinstance(v, dict) else v) for k, v in out.items()}, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("dados"); a.add_argument("--dados-a", required=True); a.add_argument("--portao-a", required=True); a.add_argument("--saida", required=True)
    a.add_argument("--n", type=int, default=6000); a.add_argument("--semente", type=int, default=1); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("treinar"); a.add_argument("--dados-b", required=True); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, required=True)
    a.add_argument("--variante", required=True); a.add_argument("--passos", type=int, default=6000)
    a = sub.add_parser("dev"); a.add_argument("--dados-a", required=True); a.add_argument("--modelos", required=True); a.add_argument("--saida", required=True)
    a.add_argument("--processos", type=int, default=4)
    a = sub.add_parser("portao"); a.add_argument("--dev-dir", required=True)
    r = ap.parse_args(argv)
    {"dados": cmd_dados, "treinar": cmd_treinar, "dev": cmd_dev, "portao": cmd_portao}[r.cmd](r)


if __name__ == "__main__":
    sys.exit(main())

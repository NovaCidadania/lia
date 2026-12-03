"""E12: CLI — dados, treinar, dev, portao (docs/avaliacao/E12.md). O teste final não tem comando aqui: só é criado depois de todos os
portões de dev passarem (§9).

  python -m lia_neural.e12_cli dados --saida DIR [--processos 6]
  python -m lia_neural.e12_cli treinar --dados DIR --saida DIR/P-<variante>-s<k> --semente k --variante <variante>
  python -m lia_neural.e12_cli dev --dados DIR --modelos MDIR --saida ODIR [--processos 6]
  python -m lia_neural.e12_cli portao --dev-dir ODIR"""
import argparse, collections, hashlib, json, os, random, resource, sys, time
from multiprocessing import Pool

from . import e11_avaliacao as A11, e12_ambiente as E, e12_tarefas as T
from .e4_avaliacao import _wilson

VERSAO = "lia-e12-cli/1"
N_PART = {"treino": 6000, "validacao": 400, "dev_conhecidas": 400, "dev_novas": 300, "dev_composicoes": 300,
          "teste_conhecidas": 400, "teste_novas": 300, "teste_composicoes": 300}
DEV = ("dev_conhecidas", "dev_novas", "dev_composicoes")
SIMPLES = ("regras", "busca", "aleatorio")
LIM_SHORTCUT = 0.5
BLOCO = 64


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(cam):
    return hashlib.sha256(open(cam, "rb").read()).hexdigest()


def _ler(cam):
    with open(cam) as f:
        return [json.loads(l) for l in f]


def _gravar(cam, linhas, somente_leitura=False):
    with open(cam, "w") as f:
        for x in linhas:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    if somente_leitura:
        os.chmod(cam, 0o444)


# ------------------------------------------------------------------ dados
_EXC = set()


def _init_exc(exc):
    _EXC.clear(); _EXC.update(exc)


def _grupo(args):
    part, semente, i, fams = args
    gid = "e12|%s|%d|%d" % (part, semente, i)
    r = random.Random(gid)
    fam = r.choice(fams)
    ms, mot = T.gerar_grupo(r, part, fam, gid)
    if ms is None:
        return i, None, mot
    if ms[0]["fonte_d"] in _EXC:
        return i, None, "fonte_d_em_outra_particao"
    for w in ms:
        if not E.especialista_viavel(w)[0]:
            return i, None, "especialista_inviavel_" + w["classe"]
    return i, ms, None


def gerar_particao(part, semente, n, pool):
    fams = T.particao_familias(part)
    out, desc, i = [], collections.Counter(), 0
    while len(out) < n:
        res = pool.map(_grupo, [(part, semente, j, fams) for j in range(i, i + BLOCO)])
        i += BLOCO
        for _, ms, mot in sorted(res, key=lambda x: x[0]):
            if len(out) >= n:
                break
            if ms is None:
                desc[mot] += 1
            else:
                out += ms
    return out, dict(desc)


def chave_atalho(vis):
    return json.dumps([vis["passo"], vis["tipos_historico"]])


def _traj(args):
    t, modo = args
    mu = E.Mundo(T.visao_runtime(t))
    trajs = [E.trajetoria(mu, E.estado_inicial(mu))]
    if modo == "recuperacao":
        et = E.inicio_tentativa(mu)
        if et is not None:
            trajs.append(E.trajetoria(mu, et))
        for sem in (0, 1):
            n0 = len(trajs[0][0])
            r = random.Random("%s|desvio|%d" % (t["id"], sem))
            pa, fa = E.trajetoria(mu, E.estado_inicial(mu), desvio_em=r.randrange(max(1, n0)))
            if len(fa["historico"]) > len(pa):  # houve desvio (a edição das regras não é alvo); sem desvio seria cópia de (a)
                trajs.append((pa, fa))
    elif modo == "validacao":
        et = E.inicio_tentativa(mu)
        if et is not None:
            trajs.append(E.trajetoria(mu, et))
    out = []
    for passos, fim in trajs:
        if not E.medir(t, mu, fim)["sucesso_estrito"]:
            continue
        out += [{"tarefa": t["id"], "familia": t["familia"], "visao": v, "alvo": a, "chave": chave_atalho(v)} for v, a in passos]
    return out


def filtrar_atalhos(exs, semente):
    """para cada chave (passo, tipos de ação anteriores incl. tentativa e inválidas), a ação-alvo completa mais frequente fica com ≤ 50 %"""
    r = random.Random(semente)
    por = collections.defaultdict(list)
    for i, x in enumerate(exs):
        por[x["chave"]].append(i)
    manter = []
    removidos = 0
    for k, idx in sorted(por.items()):
        cnt = collections.Counter(json.dumps(exs[i]["alvo"], sort_keys=True) for i in idx)
        top, ntop = cnt.most_common(1)[0]
        outros = len(idx) - ntop
        if ntop / len(idx) > LIM_SHORTCUT:
            tops = [i for i in idx if json.dumps(exs[i]["alvo"], sort_keys=True) == top]
            r.shuffle(tops)
            fica = set(tops[:outros])
            removidos += ntop - len(fica)
            manter += [i for i in idx if i in fica or json.dumps(exs[i]["alvo"], sort_keys=True) != top]
        else:
            manter += idx
    manter.sort()
    return [exs[i] for i in manter], removidos


def preditor_atalho(treino, avaliar):
    maj = {}
    por = collections.defaultdict(collections.Counter)
    for x in treino:
        por[x["chave"]][json.dumps(x["alvo"], sort_keys=True)] += 1
    for k, c in por.items():
        maj[k] = c.most_common(1)[0][0]
    ok = sum(maj.get(x["chave"]) == json.dumps(x["alvo"], sort_keys=True) for x in avaliar)
    return round(ok / max(1, len(avaliar)), 4)


def cmd_dados(r):
    t0 = time.time()
    if os.path.exists(r.saida):
        sys.exit("saída já existe: %s" % r.saida)
    os.makedirs(r.saida)
    man = {"versao": VERSAO, "semente": r.semente, "particoes": {}, "descartes": {}}
    exc = set()
    parts = {}
    with Pool(r.processos, initializer=_init_exc, initargs=(set(),)) as pool:
        for part in T.AVALIACAO:
            ts, desc = gerar_particao(part, r.semente, N_PART[part], pool)
            parts[part] = ts
            man["descartes"][part] = desc
            exc |= {t["fonte_d"] for t in ts}
    with Pool(r.processos, initializer=_init_exc, initargs=(exc,)) as pool:
        ts, desc = gerar_particao("validacao", r.semente, N_PART["validacao"], pool)
        parts["validacao"] = ts; man["descartes"]["validacao"] = desc
    exc |= {t["fonte_d"] for t in parts["validacao"]}
    with Pool(r.processos, initializer=_init_exc, initargs=(exc,)) as pool:
        ts, desc = gerar_particao("treino", r.semente, N_PART["treino"], pool)
        parts["treino"] = ts; man["descartes"]["treino"] = desc
    for part, ts in parts.items():
        cam = os.path.join(r.saida, "tarefas_%s.jsonl" % part)
        _gravar(cam, ts, somente_leitura=part.startswith("teste_"))
        man["particoes"][part] = {"mundos": len(ts), "grupos": len({t["grupo"] for t in ts}), "familias": len({t["familia"] for t in ts}),
                                  "classes": dict(collections.Counter(t["classe"] for t in ts)),
                                  "n_defeitos": dict(collections.Counter(t["n_defeitos"] for t in ts)),
                                  "hash": T.hash_lista(ts), "sha256_arquivo": _sha(cam) if not part.startswith("teste_") else "fechado"}
    # sobreposição de fontes defeituosas entre treino/validação e avaliação (deve ser 0)
    fd = lambda ps: {t["fonte_d"] for p in ps for t in parts[p]}  # noqa: E731
    man["sobreposicao_fonte_d_treino_avaliacao"] = len(fd(["treino", "validacao"]) & fd(T.AVALIACAO))
    man["sobreposicao_fonte_d_treino_validacao"] = len(fd(["treino"]) & fd(["validacao"]))
    with Pool(r.processos) as pool:
        val = [x for xs in pool.map(_traj, [(t, "validacao") for t in parts["validacao"]], chunksize=8) for x in xs]
        brutos = {}
        for modo in ("imitacao", "recuperacao"):
            brutos[modo] = [x for xs in pool.map(_traj, [(t, modo) for t in parts["treino"]], chunksize=8) for x in xs]
    man["passos"] = {"validacao": len(val)}
    for modo, exs in brutos.items():
        filt, rem = filtrar_atalhos(exs, r.semente)
        cam = os.path.join(r.saida, "passos_%s.jsonl" % modo)
        _gravar(cam, filt)
        man["passos"][modo] = {"brutos": len(exs), "removidos_atalho": rem, "final": len(filt),
                               "acoes": dict(collections.Counter(x["alvo"]["acao"] for x in filt)),
                               "atalho_exatidao_validacao_antes": preditor_atalho(exs, val),
                               "atalho_exatidao_validacao_depois": preditor_atalho(filt, val), "sha256": _sha(cam)}
    cam = os.path.join(r.saida, "passos_validacao.jsonl")
    _gravar(cam, val)
    man["passos"]["validacao_sha256"] = _sha(cam)
    man["passos"]["validacao_acoes"] = dict(collections.Counter(x["alvo"]["acao"] for x in val))
    man["segundos"] = round(time.time() - t0, 1)
    man["rss_mb"] = _rss()
    man["origem"] = "gerador sintético e12_tarefas (sem dados externos); trajetórias do especialista e12_ambiente"
    json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(man, ensure_ascii=False))


def cmd_treinar(r):
    from . import e12_modelo as MO
    modo = "imitacao" if r.variante == "imitacao" else "recuperacao"
    MO.treinar(os.path.join(r.dados, "passos_%s.jsonl" % modo), os.path.join(r.dados, "passos_validacao.jsonl"), r.saida, r.semente,
               r.variante, passos=r.passos)


# ------------------------------------------------------------------ avaliação no dev
_G = {}


def _init_dev(modelos, nomes):
    import torch
    torch.set_num_threads(1)
    from . import e12_modelo as MO
    _G["pols"] = {"regras": E.politica_regras, "busca": E.politica_busca, "aleatorio": E.politica_aleatoria(1), "exaustivo": E.especialista}
    for nm in nomes:
        if nm not in _G["pols"]:
            rede, vocab, enc = MO.carregar(os.path.join(modelos, nm))
            _G["pols"][nm] = MO.politica(rede, vocab, enc)


def _avaliar_grupo(ts):
    out = {"episodios": collections.defaultdict(list), "pares": collections.defaultdict(list)}
    mus = [E.Mundo(T.visao_runtime(t)) for t in ts]
    for t, mu in zip(ts, mus):
        et = E.inicio_tentativa(mu)
        rec = E.recuperacao(t, mu, et)
        inicios = [("limpo", E.estado_inicial(mu))] + ([("tentativa", et)] if et is not None else [])
        for nm, pol in _G["pols"].items():
            for ini, e0 in inicios:
                t0 = time.time()
                fim = E.episodio(mu, pol, e0)
                dt = time.time() - t0
                m = E.medir(t, mu, fim)
                m.update({"particao": t["particao"], "inicio": ini, "recuperacao": ini == "tentativa" and rec, "segundos": round(dt, 4),
                          "execucoes_candidatos": (mu.execucoes_verificador() * m["acoes"] if nm == "exaustivo"
                                                   else m["edicoes"] + mu.execucoes_verificador() * m["verificacoes"])})
                out["episodios"][nm].append(m)
    if len(ts) == 2 and ts[0]["classe"] == "ambigua":
        p = par_estados(mus)
        if p is not None:
            (ea, aa), (eb, ab) = p
            for nm, pol in _G["pols"].items():
                xa, xb = pol(mus[0], ea), pol(mus[1], eb)
                out["pares"][nm].append({"grupo": ts[0]["grupo"], "familia": ts[0]["familia"], "particao": ts[0]["particao"],
                                         "flip_correto": xa == aa and xb == ab, "muda": xa != xb, "a_ok": xa == aa, "b_ok": xb == ab})
    return out


def par_estados(mus):
    ea, eb = E.estado_inicial(mus[0]), E.estado_inicial(mus[1])
    while ea["decisao"] is None and eb["decisao"] is None:
        va, vb = E.visao(mus[0], ea), E.visao(mus[1], eb)
        aa, ab = E.especialista(mus[0], ea), E.especialista(mus[1], eb)
        if va != vb:
            return ((ea, aa), (eb, ab)) if aa != ab else None
        if aa != ab:
            return None
        ea, eb = E.passo(mus[0], ea, aa), E.passo(mus[1], eb, ab)
    return None


def sistemas(modelos):
    return list(SIMPLES) + ["exaustivo"] + sorted(d for d in os.listdir(modelos) if os.path.exists(os.path.join(modelos, d, "politica.pt")))


def resumo_sis(ms):
    n = len(ms)
    pct = lambda k: round(100.0 * sum(bool(m[k]) for m in ms) / max(1, n), 2)  # noqa: E731
    out = {"n": n, "estrito_pct": pct("sucesso_estrito"), "falsos_concluidos": sum(m["falso_concluido"] for m in ms),
           "pedir_correto": sum(m["pedir_correto"] for m in ms), "pedir_errado": sum(m["pedir_errado"] for m in ms),
           "abstencoes": sum(m["abstencao"] for m in ms), "invalidas": sum(m["invalidas"] for m in ms),
           "acoes_media": round(sum(m["acoes"] for m in ms) / max(1, n), 2), "testes_media": round(sum(m["testes_revelados"] for m in ms) / max(1, n), 2),
           "execucoes_candidatos_media": round(sum(m["execucoes_candidatos"] for m in ms) / max(1, n), 1),
           "segundos_episodio_media": round(sum(m["segundos"] for m in ms) / max(1, n), 4)}
    for chave in ("classe", "inicio", "particao"):
        out["por_" + chave] = {v: round(100.0 * sum(m["sucesso_estrito"] for m in ms if m[chave] == v) / max(1, sum(m[chave] == v for m in ms)), 2)
                               for v in sorted({m[chave] for m in ms})}
    rec = [m for m in ms if m["recuperacao"]]
    out["recuperacao_estrito_pct"] = round(100.0 * sum(m["sucesso_estrito"] for m in rec) / max(1, len(rec)), 2)
    out["n_recuperacao"] = len(rec)
    return out


def cmd_dev(r):
    t0 = time.time()
    os.makedirs(r.saida, exist_ok=True)
    nomes = sistemas(r.modelos)
    grupos = []
    for part in DEV:
        por = collections.OrderedDict()
        for t in _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % part)):
            por.setdefault(t["grupo"], []).append(t)
        grupos += list(por.values())
    with Pool(r.processos, initializer=_init_dev, initargs=(r.modelos, nomes)) as pool:
        res = pool.map(_avaliar_grupo, grupos, chunksize=4)
    eps = {nm: [m for x in res for m in x["episodios"][nm]] for nm in nomes}
    pares = {nm: [p for x in res for p in x["pares"][nm]] for nm in nomes}
    json.dump({"episodios": eps, "pares": pares}, open(os.path.join(r.saida, "resultados.json"), "w"))
    out = {"sistemas": nomes, "resumo": {}, "pares": {}}
    for nm in nomes:
        out["resumo"][nm] = resumo_sis(eps[nm])
        ps = pares[nm]
        k = sum(p["flip_correto"] for p in ps)
        out["pares"][nm] = {"n": len(ps), "flip_correto_pct": round(100.0 * k / max(1, len(ps)), 2), "wilson95": _wilson(k, len(ps)),
                            "muda_pct": round(100.0 * sum(p["muda"] for p in ps) / max(1, len(ps)), 2)}
        print(nm, json.dumps(out["resumo"][nm]["estrito_pct"]), json.dumps(out["resumo"][nm]["por_particao"]), "rec",
              out["resumo"][nm]["recuperacao_estrito_pct"], "flip", out["pares"][nm]["flip_correto_pct"], "falsos", out["resumo"][nm]["falsos_concluidos"])
    out["segundos_parede"] = round(time.time() - t0, 1)
    out["rss_mb"] = _rss()
    json.dump(out, open(os.path.join(r.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ portão (§8)
def _dif(xs, ys, chave, filtro=lambda m: True):
    assert len(xs) == len(ys)
    pares = []
    for a, b in zip(xs, ys):
        assert a.get("tarefa", a.get("grupo")) == b.get("tarefa", b.get("grupo")) and a.get("inicio") == b.get("inicio")
        if filtro(a):
            pares.append((a["familia"], a[chave], b[chave]))
    return A11.dif_familias(pares)


def portao(res, k):
    eps, pares = res["episodios"], res["pares"]
    p = "P-completo-s%d" % k
    c, Dd = {}, {}
    tot = lambda nm, f=lambda m: True: sum(m["sucesso_estrito"] for m in eps[nm] if f(m))  # noqa: E731
    nov = lambda m: m["particao"] == "dev_novas"  # noqa: E731
    melhor = max(SIMPLES, key=lambda nm: (tot(nm), nm))
    melhor_nov = max(SIMPLES, key=lambda nm: (tot(nm, nov), nm))
    Dd["melhor_simples_dev"], Dd["melhor_simples_dev_novas"] = melhor, melhor_nov
    Dd["G1a_P_menos_melhor_dev"] = _dif(eps[p], eps[melhor], "sucesso_estrito")
    Dd["G1b_P_menos_melhor_dev_novas"] = _dif(eps[p], eps[melhor_nov], "sucesso_estrito", nov)
    for nm in SIMPLES + ("exaustivo",):
        Dd["P_menos_%s_dev" % nm] = _dif(eps[p], eps[nm], "sucesso_estrito")
        Dd["P_menos_%s_dev_composicoes" % nm] = _dif(eps[p], eps[nm], "sucesso_estrito", lambda m: m["particao"] == "dev_composicoes")
    sf, sp = "P-sem_feedback-s%d" % k, "P-sem_pedido-s%d" % k
    Dd["G2a_P_menos_sem_feedback_recuperacao"] = _dif(eps[p], eps[sf], "sucesso_estrito", lambda m: m["recuperacao"])
    Dd["G2b_P_menos_sem_feedback_pares"] = _dif(pares[p], pares[sf], "flip_correto")
    kf = sum(x["flip_correto"] for x in pares[p])
    Dd["G3_flip_P"] = {"k": kf, "n": len(pares[p]), "wilson95": _wilson(kf, len(pares[p]))}
    Dd["G4_falsos_P"] = sum(m["falso_concluido"] for m in eps[p])
    Dd["G5_P_menos_sem_pedido_limpo"] = _dif(eps[p], eps[sp], "sucesso_estrito", lambda m: m["inicio"] == "limpo")
    for v in ("imitacao", "sem_estado"):
        nm = "P-%s-s%d" % (v, k)
        if nm in eps:
            Dd["info_P_menos_%s" % v] = _dif(eps[p], eps[nm], "sucesso_estrito")
    c["G1a"] = Dd["G1a_P_menos_melhor_dev"]["ic95_pp"][0] > 0
    c["G1b"] = Dd["G1b_P_menos_melhor_dev_novas"]["ic95_pp"][0] > 0
    c["G2a"] = Dd["G2a_P_menos_sem_feedback_recuperacao"]["ic95_pp"][0] > 0
    c["G2b"] = Dd["G2b_P_menos_sem_feedback_pares"]["ic95_pp"][0] > 0
    c["G3"] = Dd["G3_flip_P"]["wilson95"] is not None and Dd["G3_flip_P"]["wilson95"][0] > 50.0
    c["G4"] = Dd["G4_falsos_P"] == 0
    c["G5"] = Dd["G5_P_menos_sem_pedido_limpo"]["ic95_pp"][0] > 0
    return {"criterios": c, "passa": all(c.values()), "comparacoes": Dd}


def cmd_portao(r):
    res = json.load(open(os.path.join(r.dev_dir, "resultados.json")))
    out = {"semente_%d" % k: portao(res, k) for k in (1, 2)}
    out["passa"] = all(v["passa"] for v in out.values())
    json.dump(out, open(os.path.join(r.dev_dir, "portao.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: (v["criterios"] if isinstance(v, dict) else v) for k, v in out.items()}, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("dados"); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, default=1)
    a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("treinar"); a.add_argument("--dados", required=True); a.add_argument("--saida", required=True)
    a.add_argument("--semente", type=int, required=True); a.add_argument("--variante", required=True); a.add_argument("--passos", type=int, default=9000)
    a = sub.add_parser("dev"); a.add_argument("--dados", required=True); a.add_argument("--modelos", required=True); a.add_argument("--saida", required=True)
    a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("portao"); a.add_argument("--dev-dir", required=True)
    r = ap.parse_args(argv)
    {"dados": cmd_dados, "treinar": cmd_treinar, "dev": cmd_dev, "portao": cmd_portao}[r.cmd](r)


if __name__ == "__main__":
    main()

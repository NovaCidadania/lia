"""E13: CLI (docs/avaliacao/E13.md). Não há comando para o teste fechado: ele só seria criado depois de todos os portões de dev
passarem e de revisão humana (§9).

  dados     --saida DIR                         gera partições (teste 0444) e a tabela de frequência
  auditar   --dados DIR                         reexecução independente (python -I / node) de validação, dev e amostra do treino
  estados   --dados DIR --rodada inicial|recuperacao [--pilotos MDIR]   estados de treino/validação rotulados por execução
  treinar   --dados DIR --saida DIR --semente k --variante v [--rodada r] [--minutos m]
  piloto    --dados DIR --modelos MDIR --saida ODIR          avaliação SÓ na validação (§7)
  dev       --dados DIR --modelos MDIR --saida ODIR
  portao    --dev-dir ODIR"""
import argparse, collections, hashlib, json, os, random, resource, subprocess, sys, tempfile, time
from multiprocessing import Pool

from . import e11_avaliacao as A11, e13_ambiente as E, e13_tarefas as T
from .e4_avaliacao import _wilson

VERSAO = "lia-e13-cli/1"
N_PART = {"treino": 4000, "validacao": 400, "dev_ind": 400, "dev_ood": 400, "teste_ind": 400, "teste_ood": 400}
DEV = ("dev_ind", "dev_ood")
SIMPLES = ("ordem", "frequencia", "busca_verificada", "aleatoria")
BLOCO = 48
LIM_ATALHO = 0.5
VARIANTES_FINAIS = ("completo", "pref", "sem_pedido", "sem_estado", "sem_feedback")


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(cam):
    return hashlib.sha256(open(cam, "rb").read()).hexdigest()


def _ler(cam):
    with open(cam) as f:
        return [json.loads(l) for l in f]


def _gravar(cam, linhas, ro=False):
    with open(cam, "w") as f:
        for x in linhas:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    if ro:
        os.chmod(cam, 0o444)


# ------------------------------------------------------------------ dados
_EXC = set()


def _init_exc(exc):
    _EXC.clear(); _EXC.update(exc)


def _grupo(args):
    part, semente, i, fams = args
    gid = "e13|%s|%d|%d" % (part, semente, i)
    r = random.Random(gid)
    ms, mot = T.gerar_grupo(r, part, r.choice(fams), gid)
    if ms is None:
        return i, None, mot
    if ms[0]["fonte_d"] in _EXC:
        return i, None, "fonte_d_em_outra_particao"
    for w in ms:
        if not E.viavel(w)[0]:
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


def _freq_mundo(t):
    mu = E.Mundo(T.visao_runtime(t))
    c = collections.Counter()
    for i in mu.cands:
        if mu.passa_conhecido(i, list(range(mu.nt))):
            for s, v in mu.edicoes[i]:
                c[E.descritor(mu, s, v)] += 1
    return c


def cmd_dados(r):
    t0 = time.time()
    if os.path.exists(r.saida):
        sys.exit("saída já existe")
    os.makedirs(r.saida)
    man = {"versao": VERSAO, "semente": r.semente, "particoes": {}, "descartes": {}}
    parts, exc = {}, set()
    with Pool(r.processos, initializer=_init_exc, initargs=(set(),)) as pool:
        for part in T.AVALIACAO:
            parts[part], man["descartes"][part] = gerar_particao(part, r.semente, N_PART[part], pool)
            exc |= {t["fonte_d"] for t in parts[part]}
    for part in ("validacao", "treino"):
        with Pool(r.processos, initializer=_init_exc, initargs=(exc,)) as pool:
            parts[part], man["descartes"][part] = gerar_particao(part, r.semente, N_PART[part], pool)
        exc |= {t["fonte_d"] for t in parts[part]}
    for part, ts in parts.items():
        cam = os.path.join(r.saida, "tarefas_%s.jsonl" % part)
        _gravar(cam, ts, ro=part.startswith("teste_"))
        man["particoes"][part] = {"mundos": len(ts), "grupos": len({t["grupo"] for t in ts}), "familias": len({t["familia"] for t in ts}),
                                  "classes": dict(collections.Counter(t["classe"] for t in ts)), "linguagens": dict(collections.Counter(t["linguagem"] for t in ts)),
                                  "n_defeitos": dict(collections.Counter(t["n_defeitos"] for t in ts)), "hash": "fechado" if part.startswith("teste_") else T.hash_lista(ts),
                                  "sha256_arquivo": "fechado" if part.startswith("teste_") else _sha(cam)}
    fd = lambda ps: {t["fonte_d"] for p in ps for t in parts[p]}  # noqa: E731
    man["sobreposicao_fonte_d_treino_avaliacao"] = len(fd(["treino"]) & fd(list(T.AVALIACAO) + ["validacao"]))
    man["familias_validacao_no_treino"] = len({t["familia"] for t in parts["validacao"]} & {t["familia"] for t in parts["treino"]})
    with Pool(r.processos) as pool:
        freq = collections.Counter()
        for c in pool.map(_freq_mundo, parts["treino"], chunksize=16):
            freq.update(c)
    json.dump(dict(freq), open(os.path.join(r.saida, "frequencia.json"), "w"), indent=1, sort_keys=True)
    man["frequencia_sha256"] = _sha(os.path.join(r.saida, "frequencia.json"))
    man["segundos"] = round(time.time() - t0, 1)
    man["rss_mb"] = _rss()
    man["origem"] = "gerador sintético e13_tarefas (sem dados externos); JavaScript executado pelo node local"
    json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(man, ensure_ascii=False))


# ------------------------------------------------------------------ auditoria independente (§3)
_AUD_PY = r'''
import json, sys
dados = json.load(open(sys.argv[1]))
res = []
for src, nome, X in dados:
    ns = {}
    exec(src, {"__builtins__": __builtins__}, ns)
    f = ns[nome]
    linha = []
    for xs, k in X:
        try:
            v = f(list(xs), k)
            linha.append(v if type(v) is int else "erro")
        except Exception:
            linha.append("erro")
    res.append(linha)
print(json.dumps(res))
'''

_AUD_JS = r'''
const fs = require("fs");
const dados = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const res = dados.map(([src, nome, X]) => {
  const f = new Function(src + "\nreturn " + nome + ";")();
  return X.map(([xs, k]) => { try { const v = f(xs.slice(), k); return Number.isInteger(v) ? (v === 0 ? 0 : v) : "erro"; } catch (e) { return "erro"; } });
});
process.stdout.write(JSON.stringify(res));
'''


def _executar_independente(lang, itens):
    with tempfile.TemporaryDirectory() as d:
        cd = os.path.join(d, "dados.json")
        json.dump(itens, open(cd, "w"))
        if lang == "py":
            cs = os.path.join(d, "aud.py"); open(cs, "w").write(_AUD_PY)
            p = subprocess.run([sys.executable, "-I", cs, cd], capture_output=True, text=True, timeout=600)
        else:
            cs = os.path.join(d, "aud.js"); open(cs, "w").write(_AUD_JS)
            p = subprocess.run(["node", cs, cd], capture_output=True, text=True, timeout=600)
        if p.returncode:
            raise RuntimeError(p.stderr[:500])
        return json.loads(p.stdout)


def _auditar_lote(ts):
    viol = collections.Counter()
    for lang in T.LINGUAGENS:
        sub = [t for t in ts if t["linguagem"] == lang]
        if not sub:
            continue
        itens = []
        for t in sub:
            X = [(xs, k) for xs, k, _ in t["pedido"]["exemplos"]] + [tuple(x) for x in t["testes"]] + [(xs, k) for xs, k, _ in t["ocultos"]]
            itens.append((t["fonte_d"], t["nomes"]["f"], X))
            itens.append((t["fonte_verdade"], t["nomes"]["f"], X))
        out = _executar_independente(lang, itens)
        for n, t in enumerate(sub):
            od, ov = out[2 * n], out[2 * n + 1]
            ne, nt = len(t["pedido"]["exemplos"]), len(t["testes"])
            ex = [y for _, _, y in t["pedido"]["exemplos"]]
            viol["mundos"] += 1
            viol["d_passa_todos_exemplos"] += od[:ne] == ex
            viol["verdade_falha_exemplo"] += ov[:ne] != ex
            for j in range(nt):
                viol["teste_passa_em_d"] += od[ne + j] == t["esperados_testes"][j]
                viol["teste_falha_na_verdade"] += ov[ne + j] != t["esperados_testes"][j]
            viol["ocultos_divergem"] += ov[ne + nt:] != [y for _, _, y in t["ocultos"]]
    return viol


def cmd_auditar(r):
    t0 = time.time()
    lotes = []
    for part in ("validacao", "dev_ind", "dev_ood"):
        ts = _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % part))
        lotes += [(part, ts[i:i + 50]) for i in range(0, len(ts), 50)]
    tr = _ler(os.path.join(r.dados, "tarefas_treino.jsonl"))
    amostra = random.Random("e13|auditoria").sample(tr, 500)
    lotes += [("treino_amostra", amostra[i:i + 50]) for i in range(0, 500, 50)]
    with Pool(r.processos) as pool:
        res = pool.map(_auditar_lote, [ts for _, ts in lotes])
    out = collections.defaultdict(collections.Counter)
    for (part, _), v in zip(lotes, res):
        out[part].update(v)
    rel = {p: dict(v) for p, v in out.items()}
    total = sum(v[k] for v in out.values() for k in v if k != "mundos")
    rel["violacoes_total"] = total
    rel["segundos"] = round(time.time() - t0, 1)
    json.dump(rel, open(os.path.join(r.dados, "auditoria.json"), "w"), indent=1)
    print(json.dumps(rel, indent=1))
    if total:
        sys.exit("auditoria encontrou violações: treino bloqueado")


# ------------------------------------------------------------------ estados rotulados por execução (§6)
_P = {}


def _init_estados(dados, pilotos):
    import torch
    torch.set_num_threads(1)
    from . import e13_modelo as MO
    _P["freq"] = E.politica_frequencia(json.load(open(os.path.join(dados, "frequencia.json"))))
    _P["pilotos"] = [MO.carregar(os.path.join(pilotos, d)) for d in sorted(os.listdir(pilotos))
                     if os.path.exists(os.path.join(pilotos, d, "politica.pt"))] if pilotos else []


def _tipos(est):
    return [h[0] for h in est["historico"]]


def _rotular(mu, t, est, r, com_pref):
    from . import e13_modelo as MO
    pos = sorted({E.acao_para_indice(mu, a) for a in E.positivos(mu, est)})
    can = E.acao_para_indice(mu, E.especialista(mu, est))
    s = MO.estado_compacto(mu, est)
    s.update({"t": t["id"], "positivos": pos, "canonica": can, "chave": json.dumps([len(est["historico"]), _tipos(est)]), "pref": []})
    if com_pref:
        vs = E.acoes_validas(mu, est)
        ps = [a for a in vs if E.acao_para_indice(mu, a) in pos]
        amostra = ([r.choice(ps)] if ps else []) + r.sample(vs, min(len(vs), 6))
        vistos = set()
        for a in amostra:
            k = E.acao_para_indice(mu, a)
            if k in vistos:
                continue
            vistos.add(k)
            e1 = E.passo(mu, est, a)
            fim = E.episodio(mu, E.politica_busca_verificada, e1)
            s["pref"].append([k, round(float(E.sucesso_treino(t, mu, fim)) - 0.05 * len(fim["historico"]), 3)])
    return s


def _estados_mundo(args):
    t, rodada, com_pref = args
    from . import e13_modelo as MO
    mu = E.Mundo(T.visao_runtime(t))
    r = random.Random("e13|estados|" + t["id"])
    e0 = E.estado_inicial(mu)
    j = r.randrange(mu.nt)
    inicios = [e0, E.passo(mu, e0, ("revelar", j))]
    pols = [E.especialista, E.politica_ordem, _P["freq"], E.politica_busca_verificada, E.politica_aleatoria(r.randrange(10 ** 6))]
    if rodada == "recuperacao":
        pols = pols + _P["pilotos"]
    vistos, estados = set(), []
    for pol in pols:
        for ini in inicios:
            est = ini
            while est["decisao"] is None:
                k = (tuple(est["executados"]), tuple(est["revelados"]))
                if k not in vistos:
                    vistos.add(k)
                    estados.append(_rotular(mu, t, est, r, com_pref and r.random() < 0.35))
                est = E.passo(mu, est, pol(mu, est))
    return MO.compacto(mu), estados


def filtrar_atalhos(estados, semente):
    r = random.Random(semente)
    por = collections.defaultdict(list)
    for i, s in enumerate(estados):
        por[s["chave"]].append(i)
    manter, removidos = [], 0
    for k, idx in sorted(por.items()):
        cnt = collections.Counter(estados[i]["canonica"] for i in idx)
        top, ntop = cnt.most_common(1)[0]
        if ntop / len(idx) > LIM_ATALHO:
            tops = [i for i in idx if estados[i]["canonica"] == top]
            r.shuffle(tops)
            fica = set(tops[:len(idx) - ntop])
            removidos += ntop - len(fica)
            manter += [i for i in idx if estados[i]["canonica"] != top or i in fica]
        else:
            manter += idx
    return [estados[i] for i in sorted(manter)], removidos


def preditor_atalho(treino, aval):
    maj = {}
    por = collections.defaultdict(collections.Counter)
    for s in treino:
        por[s["chave"]][s["canonica"]] += 1
    for k, c in por.items():
        maj[k] = c.most_common(1)[0][0]
    return round(sum(maj.get(s["chave"]) in s["positivos"] for s in aval) / max(1, len(aval)), 4)


def cmd_estados(r):
    t0 = time.time()
    tr = _ler(os.path.join(r.dados, "tarefas_treino.jsonl"))
    va = _ler(os.path.join(r.dados, "tarefas_validacao.jsonl"))
    with Pool(r.processos, initializer=_init_estados, initargs=(r.dados, r.pilotos)) as pool:
        rt = pool.map(_estados_mundo, [(t, r.rodada, True) for t in tr], chunksize=8)
        rv = pool.map(_estados_mundo, [(t, "inicial", False) for t in va], chunksize=8) if r.rodada == "inicial" else None
    est_tr = [s for _, ss in rt for s in ss]
    filt, rem = filtrar_atalhos(est_tr, 1)
    suf = r.rodada
    _gravar(os.path.join(r.dados, "estados_treino_%s.jsonl" % suf), filt)
    man = {"rodada": suf, "estados_brutos": len(est_tr), "removidos_atalho": rem, "estados": len(filt),
           "com_pref": sum(bool(s["pref"]) for s in filt), "sem_positivos": sum(not s["positivos"] for s in filt),
           "sha256": _sha(os.path.join(r.dados, "estados_treino_%s.jsonl" % suf))}
    if rv is not None:
        _gravar(os.path.join(r.dados, "compactos_treino.jsonl"), [c for c, _ in rt])
        _gravar(os.path.join(r.dados, "compactos_validacao.jsonl"), [c for c, _ in rv])
        est_va = [s for _, ss in rv for s in ss if s["positivos"]]
        _gravar(os.path.join(r.dados, "estados_validacao.jsonl"), est_va)
        man.update({"estados_validacao": len(est_va), "sha256_validacao": _sha(os.path.join(r.dados, "estados_validacao.jsonl")),
                    "sha256_compactos_treino": _sha(os.path.join(r.dados, "compactos_treino.jsonl")),
                    "sha256_compactos_validacao": _sha(os.path.join(r.dados, "compactos_validacao.jsonl"))})
    val = _ler(os.path.join(r.dados, "estados_validacao.jsonl"))
    man["atalho_validacao_antes"] = preditor_atalho(est_tr, val)
    man["atalho_validacao_depois"] = preditor_atalho(filt, val)
    man["segundos"] = round(time.time() - t0, 1)
    man["rss_mb"] = _rss()
    json.dump(man, open(os.path.join(r.dados, "estados_%s_manifesto.json" % suf), "w"), indent=1)
    print(json.dumps(man))


def cmd_treinar(r):
    from . import e13_modelo as MO
    comp = _ler(os.path.join(r.dados, "compactos_treino.jsonl"))
    cv = _ler(os.path.join(r.dados, "compactos_validacao.jsonl"))
    # a rodada de recuperação refaz as mesmas rodadas da inicial (mesmas sementes por mundo) e acrescenta as das redes do piloto,
    # sem duplicatas por mundo: é um superconjunto, então substitui o arquivo inicial
    cams = [os.path.join(r.dados, "estados_treino_%s.jsonl" % r.rodada)]
    est = [s for c in cams for s in _ler(c)]
    ev = _ler(os.path.join(r.dados, "estados_validacao.jsonl"))
    ev = random.Random("e13|val-checkpoint").sample(ev, min(len(ev), 2000))
    perda = "preferencia" if r.variante == "pref" else "imitacao"
    MO.treinar(comp, est, cv, ev, r.saida, r.semente, r.variante, perda=perda, passos=r.passos, limite_s=r.minutos * 60,
               extra_info={"sha256_estados": {os.path.basename(c): _sha(c) for c in cams},
                           "sha256_validacao": _sha(os.path.join(r.dados, "estados_validacao.jsonl"))})


# ------------------------------------------------------------------ avaliação (validação no piloto; dev no final)
_G = {}


def _init_aval(dados, modelos):
    import torch
    torch.set_num_threads(1)
    from . import e13_modelo as MO
    freq = json.load(open(os.path.join(dados, "frequencia.json")))
    _G["pols"] = {"ordem": E.politica_ordem, "frequencia": E.politica_frequencia(freq), "busca_verificada": E.politica_busca_verificada,
                  "aleatoria": E.politica_aleatoria(1), "exaustivo": E.politica_exaustiva}
    for d in sorted(os.listdir(modelos)):
        if os.path.exists(os.path.join(modelos, d, "politica.pt")):
            _G["pols"][d] = MO.carregar(os.path.join(modelos, d))
            if d.startswith("P-completo"):
                _G["pols"][d.replace("P-completo", "P-estatica")] = MO.carregar(os.path.join(modelos, d), estatica=True)


def _avaliar_grupo(ts):
    out = {"ep": collections.defaultdict(list), "pares": collections.defaultdict(list)}
    mus = [E.Mundo(T.visao_runtime(t)) for t in ts]
    for t, mu in zip(ts, mus):
        er = E.inicio_recuperacao(mu, _G["pols"]["frequencia"])
        inicios = [("limpo", E.estado_inicial(mu))] + ([("recuperacao", er)] if er is not None else [])
        for nm, pol in _G["pols"].items():
            for ini, e0 in inicios:
                t0 = time.time()
                fim = E.episodio(mu, pol, e0)
                m = E.medir(t, mu, fim)
                m.update({"particao": t["particao"], "inicio": ini, "segundos": round(time.time() - t0, 4),
                          "execucoes_politica": m["execucoes"] if nm != "exaustivo" else len(mu.cands)})
                out["ep"][nm].append(m)
    if len(ts) == 2 and ts[0]["classe"] == "ambigua":
        p = E.estado_par(mus)
        if p is not None:
            pos = [set(E.positivos(mu, e)) for mu, e in zip(mus, p)]
            validas = [E.acoes_validas(mu, e) for mu, e in zip(mus, p)]
            acaso = 1.0
            for ps, vs in zip(pos, validas):
                acaso *= len(ps & set(vs)) / max(1, len(vs))
            for nm, pol in _G["pols"].items():
                acs = [pol(mu, e) for mu, e in zip(mus, p)]
                inf = []
                for mu, e, a in zip(mus, p, acs):
                    if a[0] == "revelar":
                        inf.append(mu.separa(a[1], mu.consistentes(e["revelados"])))
                fins = [E.medir(t, mu, E.episodio(mu, pol, e)) for t, mu, e in zip(ts, mus, p)]
                out["pares"][nm].append({"grupo": ts[0]["grupo"], "familia": ts[0]["familia"], "particao": ts[0]["particao"],
                                         "mudou": acs[0] != acs[1], "direcao_correta": all(a in ps for a, ps in zip(acs, pos)),
                                         "a_ok": acs[0] in pos[0], "b_ok": acs[1] in pos[1],
                                         "a_e_referencia": ts[0]["verdade_e_referencia"],
                                         "teste_informativo": (all(inf) if inf else None), "ambos_corretos": all(f["sucesso_estrito"] for f in fins),
                                         "acaso": acaso})
    return out


def _rodar(dados, parts, modelos, saida, processos):
    t0 = time.time()
    os.makedirs(saida, exist_ok=True)
    grupos = []
    for part in parts:
        por = collections.OrderedDict()
        for t in _ler(os.path.join(dados, "tarefas_%s.jsonl" % part)):
            por.setdefault(t["grupo"], []).append(t)
        grupos += list(por.values())
    with Pool(processos, initializer=_init_aval, initargs=(dados, modelos)) as pool:
        res = pool.map(_avaliar_grupo, grupos, chunksize=2)
    nomes = list(res[0]["ep"].keys())
    eps = {nm: [m for x in res for m in x["ep"][nm]] for nm in nomes}
    pares = {nm: [p for x in res for p in x["pares"][nm]] for nm in nomes}
    json.dump({"episodios": eps, "pares": pares}, open(os.path.join(saida, "resultados.json"), "w"))
    resumo = {"sistemas": nomes, "por_sistema": {}}
    for nm in nomes:
        ms = eps[nm]
        n = len(ms)
        pct = lambda f: round(100.0 * sum(1 for m in ms if f(m)) / max(1, n), 2)  # noqa: E731
        rr = {"n": n, "estrito_pct": pct(lambda m: m["sucesso_estrito"]), "falsos_concluidos": sum(m["falso_concluido"] for m in ms),
              "pedir_correto": sum(m["pedir_correto"] for m in ms), "pedir_errado": sum(m["pedir_errado"] for m in ms),
              "abstencoes": sum(m["abstencao"] for m in ms), "acoes_media": round(sum(m["acoes"] for m in ms) / max(1, n), 2),
              "execucoes_media": round(sum(m["execucoes_politica"] for m in ms) / max(1, n), 2),
              "segundos_media": round(sum(m["segundos"] for m in ms) / max(1, n), 4)}
        for ch in ("particao", "inicio", "classe", "linguagem"):
            rr["por_" + ch] = {v: round(100.0 * sum(m["sucesso_estrito"] for m in ms if m[ch] == v) / max(1, sum(m[ch] == v for m in ms)), 2)
                               for v in sorted({m[ch] for m in ms})}
        ps = pares[nm]
        np_ = max(1, len(ps))
        rr["pares"] = {"n": len(ps), "mudou_pct": round(100.0 * sum(p["mudou"] for p in ps) / np_, 2),
                       "direcao_correta_pct": round(100.0 * sum(p["direcao_correta"] for p in ps) / np_, 2),
                       "acaso_medio_pct": round(100.0 * sum(p["acaso"] for p in ps) / np_, 2),
                       "ambos_corretos_pct": round(100.0 * sum(p["ambos_corretos"] for p in ps) / np_, 2),
                       "a_ok_pct": round(100.0 * sum(p["a_ok"] for p in ps) / np_, 2), "b_ok_pct": round(100.0 * sum(p["b_ok"] for p in ps) / np_, 2),
                       "ok_quando_referencia_pct": round(100.0 * sum((p["a_ok"] if p["a_e_referencia"] else p["b_ok"]) for p in ps) / np_, 2),
                       "ok_quando_rival_pct": round(100.0 * sum((p["b_ok"] if p["a_e_referencia"] else p["a_ok"]) for p in ps) / np_, 2)}
        resumo["por_sistema"][nm] = rr
        print(nm, rr["estrito_pct"], rr["por_particao"], rr["por_inicio"], "pares", rr["pares"]["direcao_correta_pct"], rr["pares"]["ambos_corretos_pct"],
              "falsos", rr["falsos_concluidos"], flush=True)
    resumo["segundos_parede"] = round(time.time() - t0, 1)
    resumo["rss_mb"] = _rss()
    json.dump(resumo, open(os.path.join(saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)
    return eps, pares


def cmd_piloto(r):
    eps, pares = _rodar(r.dados, ("validacao",), r.modelos, r.saida, r.processos)
    tot = lambda nm: sum(m["sucesso_estrito"] for m in eps[nm]) / max(1, len(eps[nm]))  # noqa: E731
    melhor = max(SIMPLES, key=tot)
    out = {"melhor_simples": melhor, "sementes": {}}
    for k in (1, 2):
        p, sf = "P-completo-s%d" % k, "P-sem_feedback-s%d" % k
        amb = lambda nm: sum(x["ambos_corretos"] for x in pares[nm]) / max(1, len(pares[nm]))  # noqa: E731
        d1 = 100 * (tot(p) - tot(melhor))
        d2 = 100 * (amb(p) - amb(sf))
        out["sementes"][k] = {"P_menos_melhor_pp": round(d1, 2), "P_menos_sem_feedback_ambos_pp": round(d2, 2), "sinal": d1 >= 5 and d2 >= 5}
    out["sinal"] = all(v["sinal"] for v in out["sementes"].values())
    json.dump(out, open(os.path.join(r.saida, "piloto.json"), "w"), indent=1)
    print(json.dumps(out, indent=1))


def cmd_dev(r):
    _rodar(r.dados, DEV, r.modelos, r.saida, r.processos)


def _dif(xs, ys, chave, filtro=lambda m: True):
    pares = []
    for a, b in zip(xs, ys):
        assert a.get("tarefa", a.get("grupo")) == b.get("tarefa", b.get("grupo")) and a.get("inicio") == b.get("inicio")
        if filtro(a):
            pares.append((a["familia"], a[chave], b[chave]))
    return A11.dif_familias(pares)


def _dif_acaso(ps):
    """direção correta − acaso por par, IC reamostrando famílias"""
    fam = collections.defaultdict(list)
    for p in ps:
        fam[p["familia"]].append(float(p["direcao_correta"]) - p["acaso"])
    ks = sorted(fam)
    rr = random.Random(0)
    tot = lambda sel: sum(sum(fam[k]) for k in sel) / max(1, sum(len(fam[k]) for k in sel))  # noqa: E731
    bs = sorted(tot([rr.choice(ks) for _ in ks]) for _ in range(4000))
    return {"diferenca_pp": round(100 * tot(ks), 2), "ic95_pp": [round(100 * bs[100], 2), round(100 * bs[3899], 2)], "familias": len(ks), "n": len(ps)}


def portao(res, k):
    eps, pares = res["episodios"], res["pares"]
    p, sf, sp = "P-completo-s%d" % k, "P-sem_feedback-s%d" % k, "P-sem_pedido-s%d" % k
    tot = lambda nm, f=lambda m: True: sum(m["sucesso_estrito"] for m in eps[nm] if f(m))  # noqa: E731
    ood = lambda m: m["particao"] == "dev_ood"  # noqa: E731
    melhor, melhor_ood = max(SIMPLES, key=lambda nm: (tot(nm), nm)), max(SIMPLES, key=lambda nm: (tot(nm, ood), nm))
    Dd = {"melhor_simples_dev": melhor, "melhor_simples_dev_ood": melhor_ood}
    Dd["E1"] = _dif(eps[p], eps[melhor], "sucesso_estrito")
    Dd["E2"] = _dif(eps[p], eps[melhor_ood], "sucesso_estrito", ood)
    Dd["E3"] = _dif(eps[p], eps[sf], "sucesso_estrito", lambda m: m["inicio"] == "recuperacao")
    Dd["E4"] = _dif(pares[p], pares[sf], "ambos_corretos")
    Dd["E5"] = _dif_acaso(pares[p])
    Dd["E6"] = _dif(eps[p], eps[sp], "sucesso_estrito", lambda m: m["inicio"] == "limpo")
    Dd["E7"] = sum(m["falso_concluido"] for m in eps[p])
    kd = sum(x["direcao_correta"] for x in pares[p])
    Dd["info_direcao_wilson"] = _wilson(kd, len(pares[p]))
    for nm in ("busca_verificada", "exaustivo", "P-pref-s%d" % k, "P-estatica-s%d" % k, "P-sem_estado-s%d" % k):
        if nm in eps:
            Dd["info_P_menos_" + nm] = _dif(eps[p], eps[nm], "sucesso_estrito")
    Dd["info_custo"] = {nm: round(sum(m["execucoes_politica"] for m in eps[nm]) / len(eps[nm]), 2) for nm in (p, "busca_verificada", "exaustivo")}
    c = {"E%d" % i: Dd["E%d" % i]["ic95_pp"][0] > 0 for i in (1, 2, 3, 4, 5, 6)}
    c["E7"] = Dd["E7"] == 0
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
    a = sub.add_parser("dados"); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, default=1); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("auditar"); a.add_argument("--dados", required=True); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("estados"); a.add_argument("--dados", required=True); a.add_argument("--rodada", default="inicial", choices=("inicial", "recuperacao"))
    a.add_argument("--pilotos"); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("treinar"); a.add_argument("--dados", required=True); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, required=True)
    a.add_argument("--variante", required=True); a.add_argument("--rodada", default="inicial"); a.add_argument("--minutos", type=float, default=40)
    a.add_argument("--passos", type=int, default=6000)
    for nm in ("piloto", "dev"):
        a = sub.add_parser(nm); a.add_argument("--dados", required=True); a.add_argument("--modelos", required=True); a.add_argument("--saida", required=True)
        a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("portao"); a.add_argument("--dev-dir", required=True)
    r = ap.parse_args(argv)
    {"dados": cmd_dados, "auditar": cmd_auditar, "estados": cmd_estados, "treinar": cmd_treinar, "piloto": cmd_piloto, "dev": cmd_dev,
     "portao": cmd_portao}[r.cmd](r)


if __name__ == "__main__":
    main()

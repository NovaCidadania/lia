"""E15: CLI.

  dados    --saida DIR                         gera teste (fechado, sem tabela/oculto) → dev → validação → treino
  auditar  --dados DIR                         auditoria independente (§10); bloqueia o treino se houver violação
  estados  --dados DIR                         exemplos de imitação (tarefas de treino com tabela + mutações auto-supervisionadas)
  treinar  --dados DIR --saida M --semente S [--variante V] [--minutos 15] [--inicial init|M2]
  rl       --dados DIR --saida M --semente S --recompensa terminal|progresso|custo [--ini M2] [--minutos 15]
  parser   --dados DIR --saida M --semente S [--minutos 10]
  avaliar  --dados DIR --particoes validacao|dev --modelos M1,M2,... [--parsers P1,...] --saida ODIR
  piloto   --resultado ODIR/resultados.json

Nenhum comando lê os arquivos teste_* depois de escrevê-los."""
import argparse, collections, glob, hashlib, json, os, random, resource, subprocess, sys, time
from multiprocessing import Pool, Queue

from . import e15_ambiente as A, e15_funcoes as FN, e15_lexer as X, e15_repos as R, e15_tarefas as T

ARQ = {"treino": "tarefas_treino.jsonl", "validacao": "tarefas_validacao.jsonl", "dev_ood": "tarefas_dev_ood.jsonl"}
ALVO_REPO = {("lia", "treino"): 300, ("lia", "validacao"): 60, ("le", "dev_ood"): 60, ("sweduc", "dev_ood"): 60, ("mk", "teste"): 80}
WORKERS = {"lia": 6, "le": 4, "sweduc": 4, "mk": 6}
MAX_TENTATIVAS = {"lia": 1500, "le": 900, "sweduc": 900, "mk": 1200}


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _gravar(caminho, ts, fechado=False):
    with open(caminho, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    if fechado:
        os.chmod(caminho, 0o444)


def ler(dados, part):
    assert not part.startswith("teste"), "partições de teste ficam fechadas"
    return [json.loads(l) for l in open(os.path.join(dados, ARQ[part]))]


# ------------------------------------------------------------------ geração: workers
_W = {}


def _init_repo(repo, fila, base_ok):
    R.instalar_sigterm()
    _W["n"] = fila.get(); _W["repo"] = repo; _W["base_ok"] = base_ok
    R.resetar(repo, _W["n"])


def _job_repo(args):
    part, rel_pool, semente, com_tabela = args
    r = random.Random(semente)
    rel = r.choice(rel_pool)
    try:
        t, mot = T.gerar_repo(_W["repo"], part, rel, r, _W["n"], _W["base_ok"], com_tabela)
    except Exception as ex:  # noqa: BLE001
        R.resetar(_W["repo"], _W["n"])
        return None, "excecao:" + type(ex).__name__
    return t, mot


def gerar_repo_part(repo, part, rel_pool, alvo, log, com_tabela=True):
    n = WORKERS[repo]
    for i in range(n):
        R.worktree(repo, i)
    R.resetar(repo, 0)
    base = R.executar(repo, 0, None, None, R.suites_todas(repo))
    base_ok = sorted(k for k, v in base["testes"].items() if v)
    fila = Queue()
    for i in range(n):
        fila.put(i)
    ts, mot = {}, collections.Counter()
    t0 = time.time()
    with Pool(n, initializer=_init_repo, initargs=(repo, fila, base_ok)) as pool:
        jobs = ((part, rel_pool, "e15|%s|%s|%d" % (repo, part, i), com_tabela) for i in range(MAX_TENTATIVAS[repo]))
        for t, m in pool.imap_unordered(_job_repo, jobs):
            mot[m or "ok"] += 1
            if t and t["id"] not in ts:
                ts[t["id"]] = t
            if sum(mot.values()) % 25 == 0:
                log("%s %s tentativas=%d tarefas=%d %.0fs %s" % (repo, part, sum(mot.values()), len(ts), time.time() - t0, dict(mot)))
            if len(ts) >= alvo:
                pool.terminate()
                break
    for i in range(n):
        R.resetar(repo, i)
    lst = sorted(ts.values(), key=lambda t: t["id"])[:alvo]
    return lst, {"tentativas": sum(mot.values()), "motivos": dict(mot), "segundos": round(time.time() - t0), "testes_base_ok": len(base_ok),
                 "testes_base_total": len(base["testes"])}


def _job_funcao(args):
    kind, pid, part, n_max = args
    ps = FN.carregar_humaneval() if kind == "he" else FN.carregar_mbpp()
    p = next(x for x in ps if str(x["task_id"]) == pid)
    try:
        return T.gerar_funcao(p, kind, part, random.Random("e15|%s|%s" % (kind, pid)), n_max)
    except Exception as ex:  # noqa: BLE001
        return [], ["excecao:" + type(ex).__name__]


def gerar_funcoes(kind, part_alvo, n_max, procs=6):
    if kind == "he":
        ids = [p["task_id"] for p in FN.carregar_humaneval() if FN.particao_humaneval(p["task_id"]) == part_alvo]
    else:
        ids = [str(m["task_id"]) for m in FN.carregar_mbpp() if FN.particao_mbpp(m["task_id"]) == part_alvo]
    part = {"teste_he": "teste", "teste_mbpp": "teste"}.get(part_alvo, part_alvo)
    ts, mot = [], collections.Counter()
    t0 = time.time()
    with Pool(procs) as pool:
        for lst, ms in pool.imap_unordered(_job_funcao, [(kind, i, part, n_max) for i in ids]):
            ts += lst; mot.update(ms)
    ts.sort(key=lambda t: t["id"])
    return ts, {"problemas": len(ids), "tarefas": len(ts), "motivos": dict(mot), "segundos": round(time.time() - t0)}


def _fechar(t):
    """teste: sem tabela visível nem oculto"""
    t = dict(t); t["tabela"] = None; t["oculto"] = None
    return t


def cmd_dados(a):
    os.makedirs(a.saida, exist_ok=True)
    log = lambda s: print(s, flush=True)  # noqa: E731
    man = {"versao": T.VERSAO, "origem": "mutações de um token (catálogo E15) em código real; HumanEval (MIT) e MBPP (CC-BY-4.0)",
           "bases": {k: v["base"] for k, v in R.REPOS.items()}, "particoes": {}, "teste": {}}
    t_ini = time.time()
    par = os.path.join(a.saida, "parcial")
    os.makedirs(par, exist_ok=True)

    def parte(nome, fn):
        """retomada: cada peça já concluída fica em parcial/<nome>.json (dev/validação/treino; nunca o teste)"""
        cam = os.path.join(par, nome + ".json")
        if os.path.exists(cam):
            d = json.load(open(cam)); log("%s: retomado (%d tarefas)" % (nome, len(d["ts"])))
            return d["ts"], d["info"]
        ts, info = fn()
        json.dump({"ts": ts, "info": info}, open(cam, "w"), ensure_ascii=False)
        return ts, info
    # 1) teste (fechado); se já existe, não é lido nem regenerado
    cam_t = os.path.join(a.saida, "tarefas_teste.jsonl")
    cam_ti = os.path.join(par, "teste_info.json")
    if not os.path.exists(cam_t):
        mk, inf = gerar_repo_part("mk", "teste", R.fontes("mk"), ALVO_REPO[("mk", "teste")], log, com_tabela=False)
        he_t, inf2 = gerar_funcoes("he", "teste_he", 2)
        mb_t, inf3 = gerar_funcoes("mbpp", "teste_mbpp", 1)
        _gravar(cam_t, [_fechar(t) for t in mk + he_t + mb_t], fechado=True)
        json.dump({"mk": {"tarefas": len(mk), **inf}, "he": {"tarefas": len(he_t), **inf2}, "mbpp": {"tarefas": len(mb_t), **inf3},
                   "nota": "arquivo 0444, sem tabela e sem oculto; hash não calculado"}, open(cam_ti, "w"), ensure_ascii=False)
        log("teste fechado: mk=%d he=%d mbpp=%d" % (len(mk), len(he_t), len(mb_t)))
    else:
        log("teste fechado já existe: não lido, não regenerado")
    man["teste"] = json.load(open(cam_ti)) if os.path.exists(cam_ti) else {"nota": "ver log"}
    # 2) dev
    le, i_le = parte("le_dev_ood", lambda: gerar_repo_part("le", "dev_ood", R.fontes("le"), ALVO_REPO[("le", "dev_ood")], log))
    sw, i_sw = parte("sweduc_dev_ood", lambda: gerar_repo_part("sweduc", "dev_ood", R.fontes("sweduc"), ALVO_REPO[("sweduc", "dev_ood")], log))
    he_d, i_he = parte("he_dev_ood", lambda: gerar_funcoes("he", "dev_ood", 2))
    # 3) validação
    lv, i_lv = parte("lia_validacao", lambda: gerar_repo_part("lia", "validacao", T.LIA_VALIDACAO, ALVO_REPO[("lia", "validacao")], log))
    mv, i_mv = parte("mbpp_validacao", lambda: gerar_funcoes("mbpp", "validacao", 2))
    # 4) treino
    lt, i_lt = parte("lia_treino", lambda: gerar_repo_part("lia", "treino", T.LIA_TREINO, ALVO_REPO[("lia", "treino")], log))
    mt, i_mt = parte("mbpp_treino", lambda: gerar_funcoes("mbpp", "treino", 2))
    for part, ts, infos in (("dev_ood", le + sw + he_d, {"le": i_le, "sweduc": i_sw, "he": i_he}),
                            ("validacao", lv + mv, {"lia": i_lv, "mbpp": i_mv}), ("treino", lt + mt, {"lia": i_lt, "mbpp": i_mt})):
        cam = os.path.join(a.saida, ARQ[part])
        _gravar(cam, ts)
        man["particoes"][part] = {"tarefas": len(ts), "por_fonte": dict(collections.Counter(t["fonte"] for t in ts)),
                                  "clusters": len({t["cluster"] for t in ts}), "por_classe_correcao": dict(collections.Counter(t["mutacao"]["classe"] for t in ts)),
                                  "candidatos_medio": round(sum(len(t["candidatos"]) for t in ts) / max(1, len(ts)), 1),
                                  "hash": T.hash_lista(ts), "sha256_arquivo": _sha(cam), "geracao": infos}
        log("%s: %d tarefas" % (part, len(ts)))
    freq = collections.Counter(t["mutacao"]["classe"] for t in lt + mt)
    json.dump(dict(freq), open(os.path.join(a.saida, "frequencia.json"), "w"))
    man["frequencia_classes_treino"] = dict(freq)
    man["segundos"] = round(time.time() - t_ini); man["rss_mb"] = _rss()
    json.dump(man, open(os.path.join(a.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ auditoria (§10)
def _audita_repo(args):
    t, n, base_ok, refazer = args
    repo = t["fonte"]
    v = collections.Counter()
    orig_path = os.path.join(R.worktree(repo, n), t["caminho"])
    orig = open(orig_path, encoding="utf8").read()
    if R.h(orig) != t["original_sha"]:
        v["original_difere_base"] += 1
    # patch D → original aplica e é a reversão
    corr = next(c for c in t["candidatos"] if c["chave"] == t["correcao"])
    if X.aplicar(t["d"], corr) != orig:
        v["correcao_nao_reverte"] += 1
    ok, df = R.validar_patch(repo, t["caminho"], t["d"])
    if not ok:
        v["patch_d_nao_aplica"] += 1
    if all(t["d_res"]["vis"]):
        v["d_passa_visiveis"] += 1
    for k in refazer:
        c = next(c for c in t["candidatos"] if c["chave"] == k)
        un = t["contrato"]["unidades"]
        res = R.filtrar_visiveis(repo, R.executar(repo, n, t["caminho"], X.aplicar(t["d"], c), un if repo == "lia" else ["*"],
                                                  un if repo in ("le", "sweduc") else None), un)
        vis = [bool(res["testes"].get(x, False)) and res["compila"] for x in t["contrato"]["testes"]]
        if vis != t["tabela"][k]["vis"]:
            v["tabela_inconsistente"] += 1
    return dict(v)


def _init_aud(repo, fila):
    R.instalar_sigterm(); _W["n"] = fila.get(); R.resetar(repo, _W["n"])


def _job_aud(args):
    return _audita_repo((args[0], _W["n"], None, args[1]))


def _audita_funcao(t):
    v = collections.Counter()
    corr = next(c for c in t["candidatos"] if c["chave"] == t["correcao"])
    if X.aplicar(t["d"], corr) != t["original"]:
        v["correcao_nao_reverte"] += 1
    r = FN.executar([t["original"], t["d"]], t["contrato"]["testes"])
    if not all(o for o, _ in r[0]):
        v["original_falha_visivel"] += 1
    if all(o for o, _ in r[1]):
        v["d_passa_visiveis"] += 1
    return dict(v)


def cmd_auditar(a):
    r = random.Random("e15|auditoria")
    rel = {"particoes": {}}
    clusters = {}
    for part in ("treino", "validacao", "dev_ood"):
        ts = ler(a.dados, part)
        clusters[part] = {t["cluster"] for t in ts}
        v = collections.Counter()
        fun = [t for t in ts if t["fonte"] in ("mbpp", "he")]
        with Pool(6) as pool:
            for x in pool.imap_unordered(_audita_funcao, fun):
                v.update(x)
        for repo in sorted({t["fonte"] for t in ts} - {"mbpp", "he"}):
            rts = [t for t in ts if t["fonte"] == repo]
            amostra = rts if part != "treino" else r.sample(rts, min(len(rts), 80))
            jobs = [(t, r.sample(sorted(t["tabela"]), max(1, len(t["tabela"]) // 20))) for t in amostra]
            fila = Queue()
            for i in range(WORKERS[repo]):
                fila.put(i); R.worktree(repo, i)
            R.worktree(repo, 99)  # criada antes do pool: evita corrida entre workers em validar_patch
            with Pool(WORKERS[repo], initializer=_init_aud, initargs=(repo, fila)) as pool:
                for x in pool.imap_unordered(_job_aud, jobs):
                    v.update(x)
            for i in range(WORKERS[repo]):
                v["worktree_suja"] += 0 if R.worktree_limpa(repo, i) else 1
        rel["particoes"][part] = dict(v)
    ov = sum(len(clusters[a_] & clusters[b]) for a_, b in (("treino", "validacao"), ("treino", "dev_ood"), ("validacao", "dev_ood")))
    rel["sobreposicao_clusters"] = ov
    rel["he_no_treino"] = sum(1 for c in clusters["treino"] | clusters["validacao"] if c.startswith("he|"))
    rel["violacoes_total"] = ov + rel["he_no_treino"] + sum(sum(v.values()) for v in rel["particoes"].values())
    json.dump(rel, open(os.path.join(a.dados, "auditoria.json"), "w"), indent=1)
    print(json.dumps(rel, indent=1))
    if rel["violacoes_total"]:
        print("auditoria encontrou violações: treino bloqueado"); sys.exit(2)


# ------------------------------------------------------------------ estabilidade (§12.3)
def _estab_repo(args):
    t, n, base_ok, rep = args
    repo = t["fonte"]
    rel, V, un = t["caminho"], t["contrato"]["testes"], t["contrato"]["unidades"]
    suites_vis = un if repo == "lia" else ["*"]
    arqs_vis = un if repo in ("le", "sweduc") else None
    div = []
    for _ in range(rep):
        rd = R.filtrar_visiveis(repo, R.executar(repo, n, rel, t["d"], suites_vis, arqs_vis), un)
        if [bool(rd["testes"].get(x, False)) and rd["compila"] for x in V] != [bool(v) for v in t["d_res"]["vis"]]:
            div.append(("D", "vis"))
        for c in t["candidatos"]:
            k = c["chave"]; novo = X.aplicar(t["d"], c)
            res = R.filtrar_visiveis(repo, R.executar(repo, n, rel, novo, suites_vis, arqs_vis), un)
            vis = [bool(res["testes"].get(x, False)) and res["compila"] for x in V]
            if vis != t["tabela"][k]["vis"] or res["compila"] != t["tabela"][k]["compila"]:
                div.append((k, "vis")); continue
            if all(vis):
                full = R.executar(repo, n, rel, novo, R.suites_de(repo, rel))
                escopo = [x for x in base_ok if (repo != "lia" or x.split("::")[0] in R.suites_de(repo, rel))]
                oc = full["compila"] and all(full["testes"].get(x, False) for x in escopo)
                if oc != t["oculto"][k]:
                    div.append((k, "oculto"))
    return t["id"], div


def _job_estab(args):
    t, rep = args
    return _estab_repo((t, _W["n"], _W["base_ok"], rep))


def cmd_estabilidade(a):
    import shutil
    rel = {}
    for part in ("dev_ood", "validacao", "treino"):
        cam = os.path.join(a.dados, ARQ[part])
        ts = ler(a.dados, part)
        instaveis = {}
        for repo in sorted({t["fonte"] for t in ts} - {"mbpp", "he"}):
            rts = [t for t in ts if t["fonte"] == repo]
            n = WORKERS[repo]
            for i in range(n):
                R.worktree(repo, i)
            R.resetar(repo, 0)
            base = R.executar(repo, 0, None, None, R.suites_todas(repo))
            base_ok = sorted(k for k, v in base["testes"].items() if v)
            fila = Queue()
            for i in range(n):
                fila.put(i)
            t0 = time.time(); feitos = 0
            with Pool(n, initializer=_init_repo, initargs=(repo, fila, base_ok)) as pool:
                for tid, div in pool.imap_unordered(_job_estab, [(t, a.repeticoes) for t in rts]):
                    feitos += 1
                    if div:
                        instaveis[tid] = div
                    if feitos % 20 == 0:
                        print("%s %s %d/%d instáveis=%d %.0fs" % (part, repo, feitos, len(rts), len(instaveis), time.time() - t0), flush=True)
            for i in range(n):
                R.resetar(repo, i)
        bkp = cam + ".pre-estabilidade"
        if not os.path.exists(bkp):
            shutil.copy2(cam, bkp)
        mant = [t for t in ts if t["id"] not in instaveis]
        _gravar(cam, mant)
        rel[part] = {"antes": len(ts), "removidas": len(instaveis), "depois": len(mant),
                     "removidas_por_fonte": dict(collections.Counter(i.split("|")[0] for i in instaveis)),
                     "por_fonte_depois": dict(collections.Counter(t["fonte"] for t in mant)),
                     "ids": {k: v[:5] for k, v in sorted(instaveis.items())}, "hash": T.hash_lista(mant), "sha256_arquivo": _sha(cam)}
        print(part, json.dumps({k: v for k, v in rel[part].items() if k != "ids"}, ensure_ascii=False), flush=True)
    json.dump(rel, open(os.path.join(a.dados, "estabilidade.json"), "w"), indent=1, ensure_ascii=False)
    m = os.path.join(a.dados, "manifesto.json"); man = json.load(open(m))
    man["estabilidade"] = {k: {x: v[x] for x in ("antes", "removidas", "depois", "removidas_por_fonte", "hash")} for k, v in rel.items()}
    json.dump(man, open(m, "w"), indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ estados de imitação
def _autossup(arquivos, r, n, pedido_fn):
    out = []
    for _ in range(n):
        cam, src, L, ped, regiao = r.choice(arquivos)
        eds = X.edicoes(src, L, regiao)
        if not eds:
            continue
        e = r.choice(eds); d = X.aplicar(src, e)
        jan = T.janela_para(r, e["linha"], len(d.splitlines())) if L != "py" else regiao
        cands = X.edicoes(d, L, jan)
        inv = X.chave(X.inversa(d, e))
        if len(cands) < T.MIN_CANDIDATOS or not any(X.chave(c) == inv for c in cands):
            continue
        tv = {"id": "auto|%s|%d|%s" % (cam, e["pos"], e["novo"]), "fonte": "auto", "particao": "treino", "cluster": cam, "linguagem": L,
              "caminho": cam, "pedido": ped, "contrato": {"testes": []}, "d": d, "janela": jan, "candidatos": [T._cand_publico(c) for c in cands],
              "tabela": {}, "d_res": {"compila": True, "vis": [], "msgs": []}}
        out.append((tv, [], inv))
    return out


def cmd_estados(a):
    from . import e15_modelo as MO
    r = random.Random("e15|estados")
    tr = ler(a.dados, "treino")
    exs = []
    for t in tr:
        exs += MO.estados_tabela(t, r)
    n_tab = len(exs)
    arqs = []
    base = R.worktree("lia", 0)
    for rel_ in T.LIA_TREINO:
        arqs.append((rel_, open(os.path.join(base, rel_), encoding="utf8").read(), "c", "Arquivo pertinente: %s" % rel_, None))
    for m in FN.carregar_mbpp():
        if FN.particao_mbpp(m["task_id"]) == "treino":
            c = m["code"].replace("\r\n", "\n")
            arqs.append(("mbpp_%d.py" % m["task_id"], c, "py", m["text"], [1, len(c.splitlines())]))
    exs += _autossup(arqs, r, a.autossup, None)
    with open(os.path.join(a.dados, "estados_treino.jsonl"), "w") as f:
        for tv, ks, cor in exs:
            f.write(json.dumps([tv, ks, cor], ensure_ascii=False) + "\n")
    man = {"estados": len(exs), "de_tabelas_treino": n_tab, "autossupervisionados": len(exs) - n_tab,
           "sha256": _sha(os.path.join(a.dados, "estados_treino.jsonl"))}
    json.dump(man, open(os.path.join(a.dados, "estados_manifesto.json"), "w"), indent=1)
    print(json.dumps(man))


def _ler_estados(dados):
    return [tuple(json.loads(l)) for l in open(os.path.join(dados, "estados_treino.jsonl"))]


# ------------------------------------------------------------------ validação para checkpoint
def val_fn_de(dados, n=None):
    vs = ler(dados, "validacao")
    if n:
        vs = random.Random("e15|val-ckpt").sample(vs, min(n, len(vs)))
    mundos = [(t, A.Mundo(T.visao_runtime(t))) for t in vs]

    def f(pol):
        return round(sum(A.medir(t, A.episodio(mu, pol))["sucesso_estrito"] for t, mu in mundos) / len(mundos), 4)
    return f


def cmd_treinar(a):
    from . import e15_modelo as MO
    exs = _ler_estados(a.dados)
    os.makedirs(a.saida, exist_ok=True)
    logf = open(os.path.join(a.saida, "log.jsonl"), "a")

    def log(s):
        print(s, flush=True); logf.write(s + "\n"); logf.flush()
    rede = None
    if a.inicial == "nenhum":
        import torch
        torch.manual_seed(a.semente); rede = MO.Rede()
        MO.salvar(rede, a.saida, {"versao": "lia-e15-modelo/1", "variante": a.variante, "modo": "sem_treino", "semente": a.semente})
        print("rede sem treino salva"); return
    meta = MO.treinar_imitacao(exs, val_fn_de(a.dados, a.n_val), a.saida, a.semente, a.variante, a.minutos, log=log)
    meta["sha256_estados"] = _sha(os.path.join(a.dados, "estados_treino.jsonl"))
    json.dump(meta, open(os.path.join(a.saida, "treino.json"), "w"), indent=1)


def cmd_rl(a):
    from . import e15_modelo as MO
    mundos = [A.Mundo(T.visao_runtime(t)) for t in ler(a.dados, "treino")]  # só a visão do runtime fica em memória
    rede = None
    origem = "init"
    if a.ini:
        pol, _ = MO.carregar(a.ini); rede = pol.rede; origem = os.path.basename(a.ini.rstrip("/"))
    os.makedirs(a.saida, exist_ok=True)
    logf = open(os.path.join(a.saida, "log.jsonl"), "a")

    def log(s):
        print(s, flush=True); logf.write(s + "\n"); logf.flush()
    MO.treinar_rl(mundos, val_fn_de(a.dados, a.n_val), a.saida, a.semente, a.recompensa, rede, a.minutos, log=log, origem=origem)


def cmd_parser(a):
    from . import e15_parser as P
    r = random.Random("e15|parser|%d" % a.semente)
    mb = FN.carregar_mbpp()
    tr = [x for x in (P.docstring_sintetica(m, r) for m in mb if FN.particao_mbpp(m["task_id"]) == "treino" for _ in range(6)) if x]
    rv = random.Random("e15|parser-val")
    va = [x for x in (P.docstring_sintetica(m, rv) for m in mb if FN.particao_mbpp(m["task_id"]) == "validacao") if x]
    os.makedirs(a.saida, exist_ok=True)
    meta = P.treinar_rotulador(tr, va, a.saida, a.semente, a.minutos, log=lambda s: print(s, flush=True))
    print(json.dumps(meta))


# ------------------------------------------------------------------ avaliação
def _sistemas_base(freq):
    return {"aleatoria": lambda: A.politica_aleatoria(7), "regras": lambda: A.politica_regras, "busca": lambda: A.politica_busca,
            "frequencia": lambda: A.politica_frequencia(freq)}


SIMPLES = ("aleatoria", "regras", "busca", "frequencia")


def cmd_avaliar(a):
    from . import e15_modelo as MO
    parts = ["validacao"] if a.particoes == "validacao" else ["dev_ood"]
    ts = [t for p in parts for t in ler(a.dados, p)]
    freq = json.load(open(os.path.join(a.dados, "frequencia.json")))
    sist = {k: f() for k, f in _sistemas_base(freq).items()}
    for d in (a.modelos.split(",") if a.modelos else []):
        for sub in sorted(glob.glob(d)):
            if os.path.exists(os.path.join(sub, "politica.pt")):
                pol, meta = MO.carregar(sub)
                sist[os.path.basename(sub.rstrip("/"))] = pol
                for v in (a.ablacoes.split(",") if a.ablacoes and meta.get("modo") != "sem_treino" else []):
                    p2, _ = MO.carregar(sub); p2.variante = v
                    sist[os.path.basename(sub.rstrip("/")) + "@" + v] = p2
    eps, exaust, lat = [], [], collections.defaultdict(list)
    t0 = time.time()
    for t in ts:
        tv = T.visao_runtime(t)
        mu = A.Mundo(tv)
        if t.get("segundos_execucao"):
            lat[t["fonte"]].append(sum(t["segundos_execucao"]) / len(t["segundos_execucao"]))
        c, k = A.custo_exaustivo(mu)
        exaust.append({"tarefa": t["id"], "fonte": t["fonte"], "cluster": t["cluster"], "execucoes": c,
                       "sucesso_estrito": k == t["correcao"] and t["oculto"].get(k) is True, "falso_concluido": k is not None and t["oculto"].get(k) is not True})
        rec = A.inicio_recuperacao(mu)
        for nome, pol in sist.items():
            s0 = time.time()
            e = A.medir(t, A.episodio(mu, pol)); e["sistema"] = nome; e["segundos_politica"] = round(time.time() - s0, 4); eps.append(e)
            if rec is not None and rec["decisao"] is None:
                e = A.medir(t, A.episodio(mu, pol, dict(rec)), "recuperacao"); e["sistema"] = nome; eps.append(e)
    os.makedirs(a.saida, exist_ok=True)
    res = {"particoes": parts, "episodios": eps, "exaustivo": exaust, "latencia_execucao_real_s": {k: round(sum(v) / len(v), 3) for k, v in lat.items()},
           "segundos": round(time.time() - t0)}
    if a.parsers is not None:
        res["interpretacao"] = avaliar_interpretacao(a.particoes, a.parsers)
    json.dump(res, open(os.path.join(a.saida, "resultados.json"), "w"))
    resumo = resumir(res)
    json.dump(resumo, open(os.path.join(a.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(resumo["sistemas"], indent=0, ensure_ascii=False)[:6000])


def resumir(res):
    por = collections.defaultdict(list)
    for e in res["episodios"]:
        por[e["sistema"]].append(e)
    out = {}
    for s, es in sorted(por.items()):
        lim = [e for e in es if e["inicio"] == "limpo"]
        rec = [e for e in es if e["inicio"] == "recuperacao"]
        d = {"n": len(lim), "estrito_pct": round(100 * sum(e["sucesso_estrito"] for e in lim) / max(1, len(lim)), 2),
             "plausivel_pct": round(100 * sum(e["sucesso_plausivel"] for e in lim) / max(1, len(lim)), 2),
             "falsos": sum(e["falso_concluido"] for e in es), "execucoes_media": round(sum(e["execucoes"] for e in lim) / max(1, len(lim)), 2),
             "recuperacao_estrito_pct": round(100 * sum(e["sucesso_estrito"] for e in rec) / max(1, len(rec)), 2), "n_recuperacao": len(rec),
             "abstencao_pct": 0.0,
             "curva": [round(100 * sum(1 for e in lim if e["sucesso_estrito"] and e["passo_conclusao"] <= k) / max(1, len(lim)), 1) for k in range(1, A.ORCAMENTO + 1)],
             "por_fonte": {f: round(100 * sum(e["sucesso_estrito"] for e in lim if e["fonte"] == f) / max(1, sum(e["fonte"] == f for e in lim)), 2)
                           for f in sorted({e["fonte"] for e in lim})}}
        out[s] = d
    ex = res["exaustivo"]
    out["exaustivo"] = {"n": len(ex), "estrito_pct": round(100 * sum(e["sucesso_estrito"] for e in ex) / max(1, len(ex)), 2),
                        "falsos": sum(e["falso_concluido"] for e in ex), "execucoes_media": round(sum(e["execucoes"] for e in ex) / max(1, len(ex)), 2)}
    return {"sistemas": out, "latencia_execucao_real_s": res.get("latencia_execucao_real_s"), "interpretacao": res.get("interpretacao", {}).get("resumo")}


def avaliar_interpretacao(particoes, parsers):
    from . import e15_parser as P
    if particoes == "validacao":
        rv = random.Random("e15|parser-val")
        itens = [(x["doc"], x["entry"], x["ouro"], "mbpp-val") for x in (P.docstring_sintetica(m, rv) for m in FN.carregar_mbpp()
                                                                      if FN.particao_mbpp(m["task_id"]) == "validacao") if x]
    else:
        itens = []
        for p in FN.carregar_humaneval():
            if FN.particao_humaneval(p["task_id"]) == "dev_ood":
                ouro = sorted(set(a + " => " + o for a, o in FN.contrato_ouro_he(p)))
                itens.append((FN.docstring_he(p), p["entry_point"], ouro, p["task_id"]))
    sist = {"doctest": P.parser_doctest, "regras": P.parser_regras}
    for d in (parsers.split(",") if parsers else []):
        for sub in sorted(glob.glob(d)):
            if os.path.exists(os.path.join(sub, "rotulador.pt")):
                rede = P.carregar_rotulador(sub)
                sist["neural-" + os.path.basename(sub.rstrip("/"))] = (lambda rd: (lambda doc, entry: P.parse_neural(rd, doc, entry)))(rede)
    linhas, resumo = [], {}
    for nome, f in sist.items():
        ex = tp = fp = fn_ = 0
        for doc, entry, ouro, pid in itens:
            out = f(doc, entry)
            so, sg = set(out), set(ouro)
            ex += so == sg; tp += len(so & sg); fp += len(so - sg); fn_ += len(sg - so)
            linhas.append({"parser": nome, "problema": pid, "exato": so == sg, "saida": sorted(so), "ouro": sorted(sg)})
        resumo[nome] = {"n": len(itens), "contrato_exato_pct": round(100 * ex / max(1, len(itens)), 2),
                        "precisao": round(tp / max(1, tp + fp), 4), "revocacao": round(tp / max(1, tp + fn_), 4)}
    return {"resumo": resumo, "itens": linhas}


def cmd_piloto(a):
    res = json.load(open(a.resultado))
    resumo = resumir(res)["sistemas"]
    print(json.dumps({k: (v["estrito_pct"], v.get("falsos"), v.get("execucoes_media")) for k, v in resumo.items()}, indent=0))


def main():
    ap = argparse.ArgumentParser(prog="e15")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("dados"); s.add_argument("--saida", required=True)
    s = sub.add_parser("auditar"); s.add_argument("--dados", required=True)
    s = sub.add_parser("estabilidade"); s.add_argument("--dados", required=True); s.add_argument("--repeticoes", type=int, default=2)
    s = sub.add_parser("estados"); s.add_argument("--dados", required=True); s.add_argument("--autossup", type=int, default=6000)
    s = sub.add_parser("treinar"); s.add_argument("--dados", required=True); s.add_argument("--saida", required=True)
    s.add_argument("--semente", type=int, required=True); s.add_argument("--variante", default="completo"); s.add_argument("--minutos", type=float, default=15)
    s.add_argument("--inicial", default="imitacao", choices=("imitacao", "nenhum")); s.add_argument("--n-val", type=int, default=None)
    s = sub.add_parser("rl"); s.add_argument("--dados", required=True); s.add_argument("--saida", required=True); s.add_argument("--semente", type=int, required=True)
    s.add_argument("--recompensa", required=True, choices=("terminal", "progresso", "custo")); s.add_argument("--ini"); s.add_argument("--minutos", type=float, default=15)
    s.add_argument("--n-val", type=int, default=None)
    s = sub.add_parser("parser"); s.add_argument("--dados", required=True); s.add_argument("--saida", required=True); s.add_argument("--semente", type=int, required=True)
    s.add_argument("--minutos", type=float, default=10)
    s = sub.add_parser("avaliar"); s.add_argument("--dados", required=True); s.add_argument("--particoes", required=True, choices=("validacao", "dev"))
    s.add_argument("--modelos"); s.add_argument("--ablacoes"); s.add_argument("--parsers"); s.add_argument("--saida", required=True)
    s = sub.add_parser("piloto"); s.add_argument("--resultado", required=True)
    a = ap.parse_args()
    {"dados": cmd_dados, "auditar": cmd_auditar, "estabilidade": cmd_estabilidade, "estados": cmd_estados, "treinar": cmd_treinar, "rl": cmd_rl, "parser": cmd_parser,
     "avaliar": cmd_avaliar, "piloto": cmd_piloto}[a.cmd](a)


if __name__ == "__main__":
    main()

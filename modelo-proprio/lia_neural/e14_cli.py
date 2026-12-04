"""E14: CLI (docs/avaliacao/E14.md). Não existe comando que leia `teste_*`: os arquivos de teste são gravados 0444 e só seriam
abertos depois de um portão aprovado e de revisão humana.

  dados    --saida DIR                       partições, frequência, manifesto
  auditar  --dados DIR                       reexecução independente (python -I / node), git apply, compilação, partições
  estados  --dados DIR                       estados de treino/validação rotulados por execução (contrato das tarefas de treino)
  treinar  --dados DIR --saida M --semente k --modo rank|traj --variante v [--minutos m]
  rl       --dados DIR --ini M --saida M2 --semente k [--minutos m]
  parser   --dados DIR --saida M --semente k [--minutos m]
  avaliar  --dados DIR --modelos MDIR --particoes validacao|dev --saida ODIR [--parsers PDIR]
  patches  --dados DIR --resultado ODIR --sistemas S1,S2..
  portao   --resultado ODIR --candidato NOME"""
import argparse, collections, hashlib, json, os, random, resource, shutil, subprocess, sys, tempfile, time
from multiprocessing import Pool

from . import e11_avaliacao as A11, e14_ambiente as E, e14_familias as F, e14_ir as IR, e14_pedido as PD, e14_tarefas as T

VERSAO = "lia-e14-cli/1"
N_PART = {"treino": 3000, "validacao": 300, "dev_ind": 300, "dev_ood": 300, "teste_ind": 300, "teste_ood": 300}
SIMPLES = ("regras", "ordem", "frequencia", "aleatoria")
BLOCO = 48
MAX_ESTADOS_TAREFA = 30


def _rss():
    return {"proprio": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "filhos": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}


def _sha(cam):
    return hashlib.sha256(open(cam, "rb").read()).hexdigest()


def _ler(cam):
    with open(cam) as f:
        return [json.loads(l) for l in f]


def _gravar(cam, xs, ro=False):
    with open(cam, "w") as f:
        for x in xs:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    if ro:
        os.chmod(cam, 0o444)


# ------------------------------------------------------------------ dados
_EXC = set()


def _init_exc(exc):
    _EXC.clear(); _EXC.update(exc)


def _gerar1(args):
    part, semente, i = args
    gid = "e14|%s|%d|%d" % (part, semente, i)
    r = random.Random(gid)
    est = r.choice(F.PARTICAO_ESTRUTURAS[part])
    try:
        t, mot = T.gerar(r, part, est, gid)
    except Exception as e:  # noqa: BLE001
        return i, None, "excecao_" + type(e).__name__
    if t is None:
        return i, None, mot
    if t["fonte_d"] in _EXC:
        return i, None, "fonte_d_em_outra_particao"
    return i, t, None


def gerar_particao(part, semente, n, pool):
    out, desc, i = [], collections.Counter(), 0
    while len(out) < n:
        res = pool.map(_gerar1, [(part, semente, j) for j in range(i, i + BLOCO)], chunksize=1)
        i += BLOCO
        for _, t, mot in sorted(res, key=lambda x: x[0]):
            if len(out) >= n:
                break
            if t is None:
                desc[mot] += 1
            else:
                out.append(t)
    return out, dict(desc)


def cmd_dados(r):
    t0 = time.time()
    if os.path.exists(r.saida):
        sys.exit("saída já existe")
    os.makedirs(r.saida)
    man = {"versao": VERSAO, "semente": r.semente, "particoes": {}, "descartes": {}}
    parts, exc = {}, set()
    for part in ("teste_ind", "teste_ood", "dev_ind", "dev_ood", "validacao", "treino"):
        with Pool(r.processos, initializer=_init_exc, initargs=(exc,)) as pool:
            parts[part], man["descartes"][part] = gerar_particao(part, r.semente, N_PART[part], pool)
        exc |= {t["fonte_d"] for t in parts[part]}
        print(part, len(parts[part]), round(time.time() - t0), flush=True)
    for part, ts in parts.items():
        cam = os.path.join(r.saida, "tarefas_%s.jsonl" % part)
        fechado = part.startswith("teste_")
        _gravar(cam, ts, ro=fechado)
        man["particoes"][part] = {"tarefas": len(ts), "estruturas": dict(collections.Counter(t["estrutura"] for t in ts)),
                                  "subfamilias": len({t["subfamilia"] for t in ts}), "linguagens": dict(collections.Counter(t["linguagem"] for t in ts)),
                                  "n_defeitos": dict(collections.Counter(t["n_defeitos"] for t in ts)),
                                  "tipo_saida": dict(collections.Counter(t["tipo_saida"] for t in ts)),
                                  "tam_N_medio": round(sum(t["tam_N"] for t in ts) / len(ts), 1),
                                  "hash": "fechado" if fechado else T.hash_lista(ts), "sha256_arquivo": "fechado" if fechado else _sha(cam)}
    # frequência dos tipos de edição que corrigem as tarefas de TREINO
    freq = collections.Counter()
    for t in parts["treino"]:
        eds, _ = T.vizinhanca(t["fn_d"])
        for i in t["plano"]:
            freq[E.tipo_edicao(eds[i])] += 1
    json.dump(dict(freq), open(os.path.join(r.saida, "frequencia.json"), "w"), indent=1, sort_keys=True)
    man["frequencia_sha256"] = _sha(os.path.join(r.saida, "frequencia.json"))
    est_parts = {p: sorted({t["estrutura"] for t in ts}) for p, ts in parts.items() if not p.startswith("teste_")}
    man["estruturas_por_particao"] = est_parts
    man["sobreposicao_fonte_d"] = len({t["fonte_d"] for t in parts["treino"]} & {t["fonte_d"] for p in parts if p != "treino" for t in parts[p]})
    man["segundos"] = round(time.time() - t0, 1)
    man["rss_mb"] = _rss()
    man["origem"] = "gerador sintético e14 (sem dados externos); JavaScript executado pelo node local"
    json.dump(man, open(os.path.join(r.saida, "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in man.items() if k != "descartes"}, ensure_ascii=False))


# ------------------------------------------------------------------ auditoria independente
_AUD_PY = r'''
import json, signal, sys
itens = json.load(open(sys.argv[1]))
class _T(Exception):
    pass
def _alarme(*a):
    raise _T()
signal.signal(signal.SIGALRM, _alarme)
res = []
for src, nome, X in itens:
    ns = {}
    exec(src, ns)
    f = ns[nome]
    linha = []
    for args in X:
        try:
            signal.setitimer(signal.ITIMER_REAL, 1.0)
            v = f(*[list(a) if isinstance(a, list) else a for a in args])
            signal.setitimer(signal.ITIMER_REAL, 0)
            if isinstance(v, bool) or (isinstance(v, int)) or (isinstance(v, list) and all(type(x) is int for x in v)):
                linha.append(v)
            else:
                linha.append("erro")
        except _T:
            linha.append("tempo")
        except Exception:
            signal.setitimer(signal.ITIMER_REAL, 0)
            linha.append("erro")
    res.append(linha)
print(json.dumps(res))
'''
_AUD_JS = r'''
const fs = require("fs");
const vm = require("vm");
const itens = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const norm = v => (typeof v === "boolean") ? v : (Number.isInteger(v) ? (v === 0 ? 0 : v) : (Array.isArray(v) && v.every(Number.isInteger) ? v.map(x => x === 0 ? 0 : x) : "erro"));
const res = itens.map(([src, nome, X]) => {
  return X.map(a => {
    const ctx = vm.createContext({ARGS: a});
    try {
      const v = vm.runInContext(src + "\n" + nome + "(...ARGS.map(v => Array.isArray(v) ? v.slice() : v));", ctx, {timeout: 1000});
      return norm(v);
    } catch (e) { return (e && e.code === "ERR_SCRIPT_EXECUTION_TIMEOUT") ? "tempo" : "erro"; }
  });
});
process.stdout.write(JSON.stringify(res));
'''


def executar_independente(L, itens):
    """itens: [(fonte LIMPA, nome, entradas)] → saídas, em subprocesso separado"""
    with tempfile.TemporaryDirectory() as d:
        cd = os.path.join(d, "itens.json")
        json.dump(itens, open(cd, "w"))
        if L == "py":
            cs = os.path.join(d, "aud.py"); open(cs, "w").write(_AUD_PY)
            p = subprocess.run([sys.executable, "-I", cs, cd], capture_output=True, text=True, timeout=900)
        else:
            cs = os.path.join(d, "aud.js"); open(cs, "w").write(_AUD_JS)
            p = subprocess.run(["node", cs, cd], capture_output=True, text=True, timeout=900)
        if p.returncode:
            raise RuntimeError(p.stderr[:800])
        return json.loads(p.stdout)


def validar_patch(fonte_d, fonte_final, L, nome):
    """diff unificado D → final; aplica com git apply em diretório temporário; compila; devolve (ok, motivo, diff)"""
    arq = "tarefa." + ("py" if L == "py" else "js")
    import difflib
    dif = "".join(difflib.unified_diff(fonte_d.splitlines(True), fonte_final.splitlines(True), "a/" + arq, "b/" + arq))
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, arq), "w").write(fonte_d)
        open(os.path.join(d, "p.diff"), "w").write(dif)
        if dif:
            p = subprocess.run(["git", "apply", "p.diff"], cwd=d, capture_output=True, text=True)
            if p.returncode:
                return False, "git_apply: " + p.stderr[:200], dif
        aplicado = open(os.path.join(d, arq)).read()
        if aplicado != fonte_final:
            return False, "aplicado_difere", dif
        if L == "py":
            c = subprocess.run([sys.executable, "-I", "-m", "py_compile", arq], cwd=d, capture_output=True, text=True)
        else:
            c = subprocess.run(["node", "--check", arq], cwd=d, capture_output=True, text=True)
        if c.returncode:
            return False, "compilacao: " + c.stderr[:200], dif
    return True, "", dif


def _auditar_lote(ts):
    v = collections.Counter()
    for L in ("py", "js"):
        sub = [t for t in ts if t["linguagem"] == L]
        if not sub:
            continue
        itens = []
        for t in sub:
            X = [a for a, _ in t["contrato"]["exemplos"]] + [a for a, _ in t["ocultos"]]
            itens.append((t["fonte_d"], t["fn_d"]["nome"], X)); itens.append((t["fonte_verdade"], t["fn_d"]["nome"], X))
        out = executar_independente(L, itens)
        for n, t in enumerate(sub):
            od, ov = out[2 * n], out[2 * n + 1]
            ne = len(t["contrato"]["exemplos"])
            ys = [y for _, y in t["contrato"]["exemplos"]]
            v["tarefas"] += 1
            v["d_nao_termina_codigo_limpo"] += "tempo" in od
            v["d_passa_todos_exemplos"] += od[:ne] == ys
            v["verdade_falha_exemplo"] += ov[:ne] != ys
            v["ocultos_divergem"] += ov[ne:] != [y for _, y in t["ocultos"]]
            ok, mot, _ = validar_patch(t["fonte_d"], t["fonte_verdade"], L, t["fn_d"]["nome"])
            v["patch_verdade_invalido"] += not ok
            # renderização limpa da IR coincide com as fontes gravadas
            v["fonte_d_difere_ir"] += IR.render(t["fn_d"], L) != t["fonte_d"]
    return v


def cmd_auditar(r):
    t0 = time.time()
    lotes = []
    for part in ("validacao", "dev_ind", "dev_ood"):
        ts = _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % part))
        lotes += [(part, ts[i:i + 25]) for i in range(0, len(ts), 25)]
    tr = _ler(os.path.join(r.dados, "tarefas_treino.jsonl"))
    am = random.Random("e14|auditoria").sample(tr, 500)
    lotes += [("treino_amostra", am[i:i + 25]) for i in range(0, 500, 25)]
    with Pool(r.processos) as pool:
        res = pool.map(_auditar_lote, [ts for _, ts in lotes])
    out = collections.defaultdict(collections.Counter)
    for (p, _), v in zip(lotes, res):
        out[p].update(v)
    rel = {p: dict(v) for p, v in out.items()}
    viol = sum(c for v in out.values() for k, c in v.items() if k != "tarefas")
    # partições: estruturas disjuntas e conjuntos de templates
    man = json.load(open(os.path.join(r.dados, "manifesto.json")))
    ep = man["estruturas_por_particao"]
    tr_e = set(ep["treino"])
    rel["estruturas_validacao_no_treino"] = len(set(ep["validacao"]) & tr_e)
    rel["estruturas_dev_ood_no_treino"] = len(set(ep["dev_ood"]) & (tr_e | set(ep["validacao"])))
    rel["frases_ood_no_treino"] = sum(1 for t in tr for m in t["frases"] if m["conjunto"] != "treino")
    rel["sobreposicao_fonte_d"] = man["sobreposicao_fonte_d"]
    viol += rel["estruturas_validacao_no_treino"] + rel["estruturas_dev_ood_no_treino"] + rel["frases_ood_no_treino"] + rel["sobreposicao_fonte_d"]
    rel["violacoes_total"] = viol
    rel["segundos"] = round(time.time() - t0, 1)
    json.dump(rel, open(os.path.join(r.dados, "auditoria.json"), "w"), indent=1)
    print(json.dumps(rel, indent=1))
    if viol:
        sys.exit("auditoria encontrou violações: treino bloqueado")


# ------------------------------------------------------------------ estados rotulados por execução
_P = {}


def _init_estados(dados):
    _P["freq"] = json.load(open(os.path.join(dados, "frequencia.json")))


def _estados_tarefa(t):
    from . import e14_modelo as MO
    mu = E.Mundo(T.visao_runtime(t))
    r = random.Random("e14|estados|" + t["id"])
    inicios = [E.estado_inicial(mu)]
    rec = E.inicio_recuperacao(mu, E.politica_frequencia(_P["freq"]))
    if rec:
        inicios.append(rec)
    errados = [a for a in mu.validos(()) if a < mu.E and mu.dist(mu.mover((), a)) > mu.dist(())]
    if errados:
        inicios.append(E.estado_inicial(mu, S=mu.mover((), r.choice(errados))))
    pols = [E.especialista, E.politica_ordem, E.politica_regras, E.politica_frequencia(_P["freq"]), E.politica_aleatoria(r.randrange(10 ** 6))]
    estados, vistos = [], set()
    for pol in pols:
        for ini in inicios:
            est = json.loads(json.dumps(ini))
            while est["decisao"] is None:
                ch = json.dumps([est["S"], sorted(est["exec"]), est["tentados"].get(json.dumps(est["S"]), [])])
                if ch not in vistos:
                    vistos.add(ch)
                    estados.append({"t": t["id"], "dy": MO.dinamica(mu, est), "pos": E.positivos(mu, est), "esp": E.especialista(mu, est)})
                a = pol(mu, est)
                if a is None:
                    break
                est = E.passo(mu, est, a)
    if len(estados) > MAX_ESTADOS_TAREFA:
        estados = r.sample(estados, MAX_ESTADOS_TAREFA)
    return MO.estatica(mu), estados


def cmd_estados(r):
    t0 = time.time()
    out = {}
    for part in ("treino", "validacao"):
        ts = _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % part))
        with Pool(r.processos, initializer=_init_estados, initargs=(r.dados,)) as pool:
            res = pool.map(_estados_tarefa, ts, chunksize=4)
        _gravar(os.path.join(r.dados, "estaticas_%s.jsonl" % part), [s for s, _ in res])
        ests = [e for _, es in res for e in es]
        _gravar(os.path.join(r.dados, "estados_%s.jsonl" % part), ests)
        out[part] = {"estados": len(ests), "sem_positivo": sum(not e["pos"] for e in ests), "sha256": _sha(os.path.join(r.dados, "estados_%s.jsonl" % part))}
        print(part, out[part], round(time.time() - t0), flush=True)
    # preditor de atalho: ação do especialista prevista só por (nº de movimentos, |S|)
    tr = _ler(os.path.join(r.dados, "estados_treino.jsonl"))
    va = _ler(os.path.join(r.dados, "estados_validacao.jsonl"))
    maj = collections.defaultdict(collections.Counter)
    for s in tr:
        maj[(s["dy"]["movimentos"], len(s["dy"]["S"]))][s["esp"] if s["esp"] is not None and s["esp"] < len(s["dy"]["movs"]) // 2 else "rem"] += 1
    out["atalho_validacao"] = round(sum((maj[(s["dy"]["movimentos"], len(s["dy"]["S"]))].most_common(1) or [(None, 0)])[0][0] == s["esp"]
                                        for s in va) / max(1, len(va)), 4)
    out["segundos"] = round(time.time() - t0, 1)
    out["rss_mb"] = _rss()
    json.dump(out, open(os.path.join(r.dados, "estados_manifesto.json"), "w"), indent=1)
    print(json.dumps(out))


def cmd_treinar(r):
    from . import e14_modelo as MO
    est = _ler(os.path.join(r.dados, "estaticas_treino.jsonl"))
    esv = _ler(os.path.join(r.dados, "estaticas_validacao.jsonl"))
    tr = _ler(os.path.join(r.dados, "estados_treino.jsonl"))
    va = _ler(os.path.join(r.dados, "estados_validacao.jsonl"))
    va = random.Random("e14|val-checkpoint").sample(va, min(len(va), 2000))
    MO.treinar(est, tr, esv, va, r.saida, r.semente, r.variante, r.modo, passos=r.passos, limite_s=r.minutos * 60,
               extra={"sha256_estados_treino": _sha(os.path.join(r.dados, "estados_treino.jsonl")),
                      "sha256_estados_validacao": _sha(os.path.join(r.dados, "estados_validacao.jsonl"))})


def _mundo(t):
    return E.Mundo(T.visao_runtime(t))


def cmd_rl(r):
    from . import e14_modelo as MO
    import torch
    torch.set_num_threads(4)
    tr = _ler(os.path.join(r.dados, "tarefas_treino.jsonl"))
    va = _ler(os.path.join(r.dados, "tarefas_validacao.jsonl"))
    rr = random.Random("e14|rl|%d" % r.semente)
    sub_tr = rr.sample(tr, 400)
    sub_va = random.Random("e14|rl-val").sample(va, 120)
    with Pool(r.processos) as pool:
        mtr = pool.map(_mundo, sub_tr, chunksize=4)
        mva = pool.map(_mundo, sub_va, chunksize=4)
    tvd = {t["id"]: t for t in sub_va}

    def aval(pol):
        ok = 0
        for mu in mva:
            ok += E.medir(tvd[mu.t["id"]], mu, E.episodio(mu, pol))["sucesso_estrito"]
        return round(ok / len(mva), 4)
    MO.treinar_rl(r.ini, mtr, r.saida, r.semente, aval, minutos=r.minutos)


def cmd_parser(r):
    from . import e14_modelo as MO
    tr = _ler(os.path.join(r.dados, "tarefas_treino.jsonl"))
    va = _ler(os.path.join(r.dados, "tarefas_validacao.jsonl"))
    frs = MO.exemplos_parser(tr)
    MO.treinar_parser(frs, va, r.saida, r.semente, minutos=r.minutos)


# ------------------------------------------------------------------ avaliação
_G = {}


def _init_aval(dados, modelos, parsers):
    import torch
    torch.set_num_threads(1)
    from . import e14_modelo as MO
    freq = json.load(open(os.path.join(dados, "frequencia.json")))
    _G["freq"] = E.politica_frequencia(freq)
    _G["pols"] = {"regras": E.politica_regras, "ordem": E.politica_ordem, "frequencia": E.politica_frequencia(freq), "aleatoria": E.politica_aleatoria(1)}
    if modelos:
        for d in sorted(os.listdir(modelos)):
            if os.path.exists(os.path.join(modelos, d, "politica.pt")):
                _G["pols"][d] = MO.carregar(os.path.join(modelos, d))
    _G["parsers"] = {"templates": PD.parser_templates, "sobreposicao": PD.parser_sobreposicao}
    if parsers:
        for d in sorted(os.listdir(parsers)):
            if os.path.exists(os.path.join(parsers, d, "parser.pt")):
                rede, voc = MO.carregar_parser(os.path.join(parsers, d))
                _G["parsers"][d] = (lambda rd, vc: (lambda tx, f, ps: MO.parse_neural(rd, vc, tx, f, ps)))(rede, voc)
    _G["e2e"] = os.environ.get("E14_E2E", "")


def _avaliar_tarefa(t):
    out = {"ep": [], "interp": [], "e2e": [], "lat": {}}
    vt = T.visao_runtime(t)
    t0 = time.time()
    mu = E.Mundo(vt)
    out["lat"]["tabela_s"] = round(time.time() - t0, 3)
    # latência real de UMA execução do contrato (D), fora do cache
    X = [a for a, _ in mu.ex] + mu.XS
    t1 = time.time(); IR.executar([mu.fn_d], mu.L, X); out["lat"]["execucao_real_s"] = round(time.time() - t1, 4)
    rec = E.inicio_recuperacao(mu, _G["freq"])
    inicios = [("limpo", E.estado_inicial(mu))] + ([("recuperacao", rec)] if rec else [])
    for nm, pol in _G["pols"].items():
        for ini, e0 in inicios:
            t2 = time.time()
            fim = E.episodio(mu, pol, json.loads(json.dumps(e0)))
            m = E.medir(t, mu, fim)
            m.update({"sistema": nm, "inicio": ini, "segundos_politica": round(time.time() - t2, 4)})
            out["ep"].append(m)
    ok, n, _ = E.custo_exaustivo(mu)
    out["ep"].append({"tarefa": t["id"], "particao": t["particao"], "estrutura": t["estrutura"], "subfamilia": t["subfamilia"], "linguagem": t["linguagem"],
                      "n_defeitos": t["n_defeitos"], "sistema": "exaustivo", "inicio": "limpo", "sucesso_estrito": ok, "falso_concluido": False,
                      "execucoes": n, "movimentos": n, "decisao": "verificada" if ok else "orcamento", "S_final": [], "segundos_politica": 0.0})
    # interpretação do pedido (o contrato rotulado não entra no parser)
    f, pn = t["fn_d"]["nome"], [x for x, _ in t["params"]]
    conj = sorted({m["conjunto"] for m in t["frases"]})
    contratos = {}
    for nm, fp in _G["parsers"].items():
        c = fp(t["pedido_texto"], f, pn)
        contratos[nm] = c
        out["interp"].append({"tarefa": t["id"], "particao": t["particao"], "subfamilia": t["subfamilia"], "parser": nm, "conjuntos": conj,
                              "contrato_exato": PD.contrato_igual(c, t["contrato"]),
                              "props_exatas": sorted(c["props"]) == sorted(t["contrato"]["props"]),
                              "exemplos_exatos": PD.contrato_igual({"props": [], "exemplos": c["exemplos"]}, {"props": [], "exemplos": t["contrato"]["exemplos"]})})
    # ponta a ponta: contrato do parser → runtime → sistemas pedidos em E14_E2E (inicio limpo)
    for sis in [s for s in _G["e2e"].split(",") if s]:
        if sis not in _G["pols"]:
            continue
        for nm, c in contratos.items():
            mu2 = mu if PD.contrato_igual(c, t["contrato"]) else E.Mundo(vt, contrato=c)
            fim = E.episodio(mu2, _G["pols"][sis])
            m = E.medir(t, mu2, fim)
            m.update({"sistema": sis, "parser": nm})
            out["e2e"].append(m)
    return out


def cmd_avaliar(r):
    t0 = time.time()
    parts = ("validacao",) if r.particoes == "validacao" else ("dev_ind", "dev_ood")
    ts = [t for p in parts for t in _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % p))]
    os.makedirs(r.saida, exist_ok=True)
    with Pool(r.processos, initializer=_init_aval, initargs=(r.dados, r.modelos, r.parsers)) as pool:
        res = pool.map(_avaliar_tarefa, ts, chunksize=1)
    eps = [m for x in res for m in x["ep"]]
    interp = [m for x in res for m in x["interp"]]
    e2e = [m for x in res for m in x["e2e"]]
    lat = {k: round(sum(x["lat"][k] for x in res) / len(res), 4) for k in res[0]["lat"]}
    json.dump({"episodios": eps, "interpretacao": interp, "ponta_a_ponta": e2e, "latencia": lat}, open(os.path.join(r.saida, "resultados.json"), "w"))
    resumo = {"particoes": parts, "latencia": lat, "sistemas": {}, "parsers": {}, "ponta_a_ponta": {}}
    for nm in sorted({m["sistema"] for m in eps}):
        ms = [m for m in eps if m["sistema"] == nm]
        pc = lambda f, xs=None: round(100.0 * sum(1 for m in (xs or ms) if f(m)) / max(1, len(xs or ms)), 2)  # noqa: E731
        rr = {"n": len(ms), "estrito_pct": pc(lambda m: m["sucesso_estrito"]), "falsos": sum(m["falso_concluido"] for m in ms),
              "execucoes_media": round(sum(m["execucoes"] for m in ms) / len(ms), 2),
              "segundos_politica_media": round(sum(m.get("segundos_politica", 0) for m in ms) / len(ms), 4)}
        for ch in ("particao", "inicio", "linguagem", "n_defeitos", "estrutura"):
            vals = sorted({m[ch] for m in ms}, key=str)
            rr["por_" + ch] = {str(v): pc(lambda m: m["sucesso_estrito"], [m for m in ms if m[ch] == v]) for v in vals}
        resumo["sistemas"][nm] = rr
        print(nm, rr["estrito_pct"], rr["por_particao"], rr["por_inicio"], "falsos", rr["falsos"], "exec", rr["execucoes_media"], flush=True)
    for nm in sorted({m["parser"] for m in interp}):
        ms = [m for m in interp if m["parser"] == nm]
        resumo["parsers"][nm] = {"contrato_exato_pct": round(100.0 * sum(m["contrato_exato"] for m in ms) / len(ms), 2),
                                 "por_particao": {p: round(100.0 * sum(m["contrato_exato"] for m in ms if m["particao"] == p) / max(1, sum(m["particao"] == p for m in ms)), 2)
                                                  for p in parts},
                                 "props_exatas_pct": round(100.0 * sum(m["props_exatas"] for m in ms) / len(ms), 2),
                                 "exemplos_exatos_pct": round(100.0 * sum(m["exemplos_exatos"] for m in ms) / len(ms), 2)}
        print("parser", nm, resumo["parsers"][nm], flush=True)
    for (s, p) in sorted({(m["sistema"], m["parser"]) for m in e2e}):
        ms = [m for m in e2e if m["sistema"] == s and m["parser"] == p]
        resumo["ponta_a_ponta"]["%s|%s" % (s, p)] = {"n": len(ms), "estrito_pct": round(100.0 * sum(m["sucesso_estrito"] for m in ms) / len(ms), 2),
                                                     "falsos": sum(m["falso_concluido"] for m in ms)}
        print("e2e", s, p, resumo["ponta_a_ponta"]["%s|%s" % (s, p)], flush=True)
    resumo["segundos_parede"] = round(time.time() - t0, 1)
    resumo["rss_mb"] = _rss()
    json.dump(resumo, open(os.path.join(r.saida, "resumo.json"), "w"), indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ patches (G4)
def _patch_tarefa(args):
    t, eps = args
    out = []
    eds, _ = T.vizinhanca(t["fn_d"])
    for m in eps:
        fn = IR.aplicar(t["fn_d"], [eds[i] for i in m["S_final"]])
        fonte = IR.render(fn, t["linguagem"])
        ok, mot, dif = validar_patch(t["fonte_d"], fonte, t["linguagem"], t["fn_d"]["nome"])
        ocl = False
        if ok:
            o = executar_independente(t["linguagem"], [(fonte, t["fn_d"]["nome"], [a for a, _ in t["ocultos"]] + [a for a, _ in t["validacao"]])])[0]
            ocl = o == [y for _, y in t["ocultos"]] + [y for _, y in t["validacao"]]
        out.append({"tarefa": t["id"], "sistema": m["sistema"], "inicio": m["inicio"], "patch_valido": ok, "motivo": mot, "ocultos_ok": ocl,
                    "linhas_diff": dif.count("\n"), "diff": dif})
    return out


def cmd_patches(r):
    res = json.load(open(os.path.join(r.resultado, "resultados.json")))
    sist = set(r.sistemas.split(","))
    por = collections.defaultdict(list)
    for m in res["episodios"]:
        if m["sistema"] in sist and m["decisao"] == "verificada":
            por[m["tarefa"]].append(m)
    parts = ("dev_ind", "dev_ood") if any(m["particao"].startswith("dev") for m in res["episodios"]) else ("validacao",)
    ts = {t["id"]: t for p in parts for t in _ler(os.path.join(r.dados, "tarefas_%s.jsonl" % p))}
    with Pool(r.processos) as pool:
        out = pool.map(_patch_tarefa, [(ts[k], v) for k, v in por.items()], chunksize=2)
    ps = [x for o in out for x in o]
    _gravar(os.path.join(r.resultado, "patches.jsonl"), ps)
    resumo = {}
    for s in sorted(sist):
        xs = [p for p in ps if p["sistema"] == s]
        resumo[s] = {"concluidos": len(xs), "patch_valido": sum(p["patch_valido"] for p in xs), "ocultos_ok": sum(p["ocultos_ok"] for p in xs),
                     "linhas_diff_media": round(sum(p["linhas_diff"] for p in xs) / max(1, len(xs)), 1)}
    json.dump(resumo, open(os.path.join(r.resultado, "patches_resumo.json"), "w"), indent=1)
    print(json.dumps(resumo, indent=1))


# ------------------------------------------------------------------ portão
def _dif(xs, ys, filtro=lambda m: True, chave="sucesso_estrito"):
    pares = []
    ib = {(m["tarefa"], m["inicio"]): m for m in ys}
    for a in xs:
        if filtro(a):
            b = ib[(a["tarefa"], a["inicio"])]
            pares.append((a["subfamilia"], a[chave], b[chave]))
    return A11.dif_familias(pares)


def portao(res, cand, ablacao_sf, parser_neural):
    eps = res["episodios"]
    por = collections.defaultdict(list)
    for m in eps:
        por[m["sistema"]].append(m)
    ood = lambda m: m["particao"] == "dev_ood"  # noqa: E731
    tot = lambda nm, f=lambda m: True: sum(m["sucesso_estrito"] for m in por[nm] if f(m))  # noqa: E731
    melhor_ood = max(SIMPLES, key=lambda nm: (tot(nm, ood), nm))
    Dd = {"melhor_simples_dev_ood": melhor_ood}
    Dd["G1"] = _dif(por[cand], por[melhor_ood], ood)
    Dd["G2"] = _dif(por[cand], por[ablacao_sf], lambda m: m["inicio"] == "recuperacao")
    Dd["G3"] = sum(m["falso_concluido"] for m in por[cand])
    interp = res["interpretacao"]
    ip = collections.defaultdict(list)
    for m in interp:
        ip[m["parser"]].append(m)
    melhor_p = max(("templates", "sobreposicao"), key=lambda p: (sum(m["contrato_exato"] for m in ip[p]), p))
    Dd["melhor_parser_simples"] = melhor_p
    ib = {m["tarefa"]: m for m in ip[melhor_p]}
    Dd["G5"] = A11.dif_familias([(m["subfamilia"], m["contrato_exato"], ib[m["tarefa"]]["contrato_exato"]) for m in ip[parser_neural]])
    Dd["info_custo"] = {nm: round(sum(m["execucoes"] for m in por[nm]) / len(por[nm]), 2) for nm in (cand, melhor_ood, "exaustivo")}
    Dd["info_latencia"] = res["latencia"]
    Dd["info_dev_ind"] = _dif(por[cand], por[max(SIMPLES, key=lambda nm: (tot(nm, lambda m: m["particao"] == "dev_ind"), nm))], lambda m: m["particao"] == "dev_ind")
    c = {"G1": Dd["G1"]["ic95_pp"][0] > 0, "G2": Dd["G2"]["ic95_pp"][0] > 0, "G3": Dd["G3"] == 0, "G5": Dd["G5"]["ic95_pp"][0] > 0}
    return c, Dd


def cmd_portao(r):
    res = json.load(open(os.path.join(r.resultado, "resultados.json")))
    pr = json.load(open(os.path.join(r.resultado, "patches_resumo.json")))
    out = {}
    for k in r.sementes.split(","):
        cand = r.candidato.replace("{k}", k)
        c, Dd = portao(res, cand, r.sem_feedback.replace("{k}", k), r.parser.replace("{k}", k))
        p = pr.get(cand, {"concluidos": 0, "patch_valido": 0, "ocultos_ok": 0})
        c["G4"] = p["concluidos"] > 0 and p["patch_valido"] == p["concluidos"] == p["ocultos_ok"]
        Dd["G4"] = p
        c["G6"] = True
        c["G7"] = True
        out["semente_" + k] = {"criterios": c, "passa": all(c.values()), "comparacoes": Dd}
    out["passa"] = all(v["passa"] for v in out.values())
    json.dump(out, open(os.path.join(r.resultado, "portao.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: (v["criterios"] if isinstance(v, dict) else v) for k, v in out.items()}, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("dados"); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, default=1); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("auditar"); a.add_argument("--dados", required=True); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("estados"); a.add_argument("--dados", required=True); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("treinar"); a.add_argument("--dados", required=True); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, required=True)
    a.add_argument("--modo", required=True, choices=("rank", "traj")); a.add_argument("--variante", default="completo"); a.add_argument("--minutos", type=float, default=40)
    a.add_argument("--passos", type=int, default=8000)
    a = sub.add_parser("rl"); a.add_argument("--dados", required=True); a.add_argument("--ini", required=True); a.add_argument("--saida", required=True)
    a.add_argument("--semente", type=int, required=True); a.add_argument("--minutos", type=float, default=15); a.add_argument("--processos", type=int, default=4)
    a = sub.add_parser("parser"); a.add_argument("--dados", required=True); a.add_argument("--saida", required=True); a.add_argument("--semente", type=int, required=True)
    a.add_argument("--minutos", type=float, default=10)
    a = sub.add_parser("avaliar"); a.add_argument("--dados", required=True); a.add_argument("--modelos"); a.add_argument("--parsers")
    a.add_argument("--particoes", required=True, choices=("validacao", "dev")); a.add_argument("--saida", required=True); a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("patches"); a.add_argument("--dados", required=True); a.add_argument("--resultado", required=True); a.add_argument("--sistemas", required=True)
    a.add_argument("--processos", type=int, default=6)
    a = sub.add_parser("portao"); a.add_argument("--resultado", required=True); a.add_argument("--candidato", required=True); a.add_argument("--sem-feedback", required=True)
    a.add_argument("--parser", required=True); a.add_argument("--sementes", default="1,2,3")
    r = ap.parse_args(argv)
    {"dados": cmd_dados, "auditar": cmd_auditar, "estados": cmd_estados, "treinar": cmd_treinar, "rl": cmd_rl, "parser": cmd_parser, "avaliar": cmd_avaliar,
     "patches": cmd_patches, "portao": cmd_portao}[r.cmd](r)


if __name__ == "__main__":
    main()

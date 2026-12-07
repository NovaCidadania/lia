"""E16: CLI. Subcomandos: manifesto (proveniência do E15, sem abrir o teste fechado), recursos, dados, treinar, avaliar, resumo.
Nada aqui lê, abre ou calcula hash de tarefas_teste.jsonl do E15; nada toca os repositórios externos."""
import argparse, hashlib, json, os, platform, random, shutil, subprocess, sys, time

BASE = os.path.expanduser("~/.lia/modelo-proprio")
E16 = os.path.join(BASE, "e16")
DADOS = os.path.join(E16, "dados-v1")


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _gravar_novo(caminho, obj, somente_leitura=True):
    if os.path.exists(caminho):
        raise SystemExit("recusado: %s já existe (artefatos não são sobrescritos)" % caminho)
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    if somente_leitura:
        os.chmod(caminho, 0o444)


# ------------------------------------------------------------------ fase 1: proveniência
def cmd_manifesto(a):
    from . import e16_tarefas as T
    d = T.DADOS_E15
    man = json.load(open(os.path.join(d, "manifesto.json")))
    est = json.load(open(os.path.join(d, "estabilidade.json")))
    arqs = {"dev_ood": "tarefas_dev_ood.jsonl", "validacao": "tarefas_validacao.jsonl", "treino": "tarefas_treino.jsonl"}
    out = {"versao": "lia-e16-manifesto-e15/2", "criado": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "diretorio": d,
           "nota_teste": "tarefas_teste.jsonl NÃO foi lido, aberto nem teve hash calculado; gerado antes da correção do executor (E15 §12.1); "
                         "inválido para promoção", "particoes": {}, "discrepancias": []}
    for part, nome in arqs.items():
        p = os.path.join(d, nome)
        atual = _sha(p)
        n = sum(1 for _ in open(p))
        pre = os.path.join(d, nome + ".pre-estabilidade")
        sha_pre = _sha(pre) if os.path.exists(pre) else None
        antigo = man["particoes"][part]["sha256_arquivo"]
        e = est.get(part, {})
        reg = {"arquivo": nome, "linhas": n, "bytes": os.path.getsize(p), "sha256": atual, "sha256_pre_estabilidade": sha_pre,
               "manifesto_antigo_sha256_arquivo": antigo, "manifesto_antigo_tarefas": man["particoes"][part]["tarefas"],
               "estabilidade_depois": e.get("depois"), "estabilidade_sha256_arquivo": e.get("sha256_arquivo")}
        if antigo != atual:
            out["discrepancias"].append({
                "particao": part, "manifesto_antigo": antigo, "atual": atual, "pre_estabilidade": sha_pre,
                "explicacao": ("o manifesto antigo registra o arquivo ANTES do passe de estabilidade (confere com .pre-estabilidade); "
                               "o passe removeu %s tarefas e não regravou sha256_arquivo" % e.get("removidas"))
                if antigo == sha_pre else "NÃO EXPLICADA"})
        out["particoes"][part] = reg
    ep = os.path.join(d, "estados_treino.jsonl")
    em = json.load(open(os.path.join(d, "estados_manifesto.json")))
    out["estados_treino"] = {"sha256": _sha(ep), "linhas": sum(1 for _ in open(ep)), "manifesto": em, "confere": _sha(ep) == em["sha256"]}
    pil = os.path.join(BASE, "e15-piloto")
    ck = {}
    for sub in sorted(os.listdir(pil)):
        for nome in ("melhor.pt", "modelo.pt", "ultimo.pt"):
            p = os.path.join(pil, sub, nome)
            if os.path.isfile(p):
                meta = p + ".json"
                ck[sub + "/" + nome] = {"sha256": _sha(p), "meta_sha256": json.load(open(meta)).get("sha256") if os.path.exists(meta) else None}
    out["checkpoints_piloto"] = ck
    _gravar_novo(os.path.join(E16, "manifesto-e15-v2.json"), out)
    print(json.dumps({k: v for k, v in out.items() if k != "checkpoints_piloto"}, indent=1, ensure_ascii=False))


def cmd_recursos(a):
    mem = {l.split(":")[0]: int(l.split()[1]) // 1024 for l in open("/proc/meminfo") if l.split(":")[0] in ("MemTotal", "MemAvailable", "SwapTotal")}
    du = shutil.disk_usage(os.path.expanduser("~"))
    try:
        import torch
        tor = {"versao": torch.__version__, "cuda": torch.cuda.is_available(), "threads_padrao": torch.get_num_threads()}
    except Exception as e:  # noqa: BLE001
        tor = {"erro": str(e)}
    cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "?")
    pkgs = {}
    for m in ("numpy", "transformers", "peft", "tokenizers", "datasets", "accelerate", "safetensors"):
        try:
            __import__(m); pkgs[m] = True
        except Exception:  # noqa: BLE001
            pkgs[m] = False
    gpu = subprocess.run(["sh", "-c", "lspci | grep -iE 'vga|3d'"], capture_output=True, text=True).stdout.strip().splitlines()
    out = {"medido": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "cpu": cpu, "nucleos_logicos": os.cpu_count(), "mem_mb": mem,
           "disco_livre_gb": du.free >> 30, "python": platform.python_version(), "torch": tor, "pacotes_venv": pkgs, "gpu_pci": gpu,
           "nvidia_smi": subprocess.run(["sh", "-c", "nvidia-smi >/dev/null 2>&1; echo $?"], capture_output=True, text=True).stdout.strip()}
    p = os.path.join(E16, "recursos.json")
    _gravar_novo(p, out, somente_leitura=False)
    print(json.dumps(out, indent=1, ensure_ascii=False))


# ------------------------------------------------------------------ dados
def cmd_dados(a):
    from . import e16_tarefas as T
    if os.path.exists(DADOS):
        raise SystemExit("recusado: %s já existe" % DADOS)
    os.makedirs(DADOS + ".parcial", exist_ok=True)
    man = {"versao": T.VERSAO, "criado": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "particoes": {},
           "fontes": {"mbpp": {"licenca": "CC-BY-4.0", "sha256": _sha(os.path.join(os.path.expanduser("~/.lia/benchmarks/mbpp"), "mbpp.jsonl"))},
                      "e15": {"treino": _sha(os.path.join(T.DADOS_E15, "tarefas_treino.jsonl")),
                              "validacao": _sha(os.path.join(T.DADOS_E15, "tarefas_validacao.jsonl"))}},
           "exclusoes": "MBPP 1–510 (inclui o teste fechado do E15, 11–510), HumanEval inteiro, os cinco repositórios externos, lia (C)"}
    for trilha, fn in (("B", T.tarefas_b), ("A", T.tarefas_a)):
        for part in ("validacao", "treino"):
            t0 = time.time()
            ts, mot = fn(part)
            nome = "%s_%s.jsonl" % (trilha, part)
            p = os.path.join(DADOS + ".parcial", nome)
            with open(p, "w") as f:
                for t in ts:
                    f.write(json.dumps(t, ensure_ascii=False) + "\n")
            man["particoes"][nome] = {"tarefas": len(ts), "clusters": len({t["cluster"] for t in ts}), "descartes": mot, "sha256": _sha(p),
                                      "hash_lista": T.hash_lista(ts), "segundos": round(time.time() - t0, 1)}
            print(nome, man["particoes"][nome], flush=True)
    cl = {k: {json.loads(l)["cluster"] for l in open(os.path.join(DADOS + ".parcial", k))} for k in man["particoes"]}
    man["sobreposicao_clusters_treino_validacao"] = {
        tr: len((cl[tr + "_treino.jsonl"]) & (cl[tr + "_validacao.jsonl"])) for tr in ("A", "B")}
    man["sobreposicao_B_validacao_com_A_treino"] = len(cl["B_validacao.jsonl"] & cl["A_treino.jsonl"])
    man["sobreposicao_A_validacao_com_B_treino"] = len(cl["A_validacao.jsonl"] & cl["B_treino.jsonl"])
    json.dump(man, open(os.path.join(DADOS + ".parcial", "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    os.rename(DADOS + ".parcial", DADOS)
    for n in os.listdir(DADOS):
        os.chmod(os.path.join(DADOS, n), 0o444)
    print(json.dumps(man, indent=1, ensure_ascii=False))


def ler(nome):
    from . import e16_tarefas as T
    man = json.load(open(os.path.join(DADOS, "manifesto.json")))
    ts = [json.loads(l) for l in open(os.path.join(DADOS, nome))]
    if T.hash_lista(ts) != man["particoes"][nome]["hash_lista"]:
        raise SystemExit("dados %s não conferem com o manifesto" % nome)
    return ts


# ------------------------------------------------------------------ treino
def cmd_treinar(a):
    from . import e16_modelo as M, gerador_treino as GT
    bpe = GT.carregar(M.GT_PT)[0].bpe
    tr = ler("A_treino.jsonl") + ler("B_treino.jsonl")
    va = ler("A_validacao.jsonl") + ler("B_validacao.jsonl")
    ex_tr, desc_tr = M.exemplos(tr, bpe, semente=a.semente)
    ex_va, desc_va = M.exemplos(va, bpe, com_feedback=False)
    os.makedirs(a.saida, exist_ok=False)
    log = open(os.path.join(a.saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"exemplos_treino": len(ex_tr), "descartados_treino": desc_tr, "exemplos_val": len(ex_va), "descartados_val": desc_va,
                  "init": a.init, "semente": a.semente, "pid": os.getpid()}))
    meta = M.treinar(a.saida, ex_tr, ex_va, init=a.init, semente=a.semente, minutos=a.minutos, min_passos=a.min_passos, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


# ------------------------------------------------------------------ avaliação
def _sistema(nome, semente):
    from . import e16_tarefas as T
    if nome == "nulo":
        return lambda trilha: T.propositor_nulo
    if nome == "recuperacao":
        p = T.propositor_recuperacao(ler("B_treino.jsonl"))
        return lambda trilha: p
    if nome.startswith("catalogo"):
        p = T.propositor_catalogo(nome.split("-")[1] if "-" in nome else "regras")
        return lambda trilha: p
    raise SystemExit("sistema desconhecido: " + nome)


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R
    torch.set_num_threads(a.threads)
    R.instalar_sigterm()
    ts = ler("%s_%s.jsonl" % (a.trilha, a.particao))
    if a.particao != "validacao":
        raise SystemExit("só a validação é usada no piloto (pré-registro §7)")
    if a.modelo:
        from . import e16_modelo as M, gerador_treino as GT
        modelo, d = GT.carregar(a.modelo)
        prop = M.propositor_modelo(modelo, sem_feedback=a.sem_feedback, semente=a.semente)
        rot = {"modelo": a.modelo, "passo": d["passo"], "sem_feedback": a.sem_feedback}
    else:
        prop = _sistema(a.sistema, a.semente)(a.trilha)
        rot = {"sistema": a.sistema}
    os.makedirs(os.path.dirname(a.saida) or ".", exist_ok=True)
    if os.path.exists(a.saida):
        raise SystemExit("recusado: %s já existe" % a.saida)
    trilha = R.Trilha(a.saida + ".trilha.jsonl")
    res, t0 = [], time.time()
    for i, t in enumerate(ts):
        m = R.episodio(t, prop, orcamento=a.orcamento, trilha=trilha)
        res.append(m)
        if (i + 1) % 10 == 0:
            print("%d/%d verificadas=%d seg=%.0f" % (i + 1, len(ts), sum(r["verificada"] for r in res), time.time() - t0), flush=True)
    json.dump({"rotulo": rot, "trilha": a.trilha, "particao": a.particao, "orcamento": a.orcamento, "resultados": res,
               "segundos": round(time.time() - t0, 1)}, open(a.saida, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(resumo_de(res), ensure_ascii=False))


def resumo_de(res):
    n = len(res)
    f = lambda k: round(100.0 * sum(bool(r[k]) for r in res) / max(1, n), 1)  # noqa: E731
    return {"n": n, "verificada_pct": f("verificada"), "visiveis_ok_pct": f("visiveis_ok"),
            "aplicou_algum_pct": round(100.0 * sum(r["aplicou"] > 0 for r in res) / max(1, n), 1),
            "compilou_algum_pct": round(100.0 * sum(r["compilou"] > 0 for r in res) / max(1, n), 1),
            "propostas_aplicaveis_pct": round(100.0 * sum(r["aplicou"] for r in res) / max(1, sum(r["propostas"] for r in res)), 1),
            "propostas_compilam_pct": round(100.0 * sum(r["compilou"] for r in res) / max(1, sum(r["propostas"] for r in res)), 1),
            "visiveis_ok_independente_falha": sum(bool(r.get("visiveis_ok_independente_falha")) for r in res),
            "falsos_concluidos": sum(bool(r["falso_concluido"]) for r in res), "regressoes": sum(r["regressoes"] for r in res),
            "execucoes_media": round(sum(r["execucoes"] for r in res) / max(1, n), 2),
            "propostas_media": round(sum(r["propostas"] for r in res) / max(1, n), 2),
            "seg_modelo_media": round(sum(r["segundos_modelo"] for r in res) / max(1, n), 2),
            "seg_execucao_media": round(sum(r["segundos_execucao"] for r in res) / max(1, n), 2)}


def bootstrap_pareado(a_res, b_res, n=10000, semente=0):
    """diferença (A − B) em pp de 'verificada', IC 95 % por bootstrap de CLUSTER (problema), tarefas pareadas por id"""
    bi = {r["id"]: r for r in b_res}
    por = {}
    for r in a_res:
        por.setdefault(r["cluster"], []).append((float(r["verificada"]), float(bi[r["id"]]["verificada"])))
    cls = list(por)
    tot = lambda cs: (sum(x - y for c in cs for x, y in por[c]), sum(len(por[c]) for c in cs))  # noqa: E731
    s, k = tot(cls)
    r = random.Random(semente); amostras = []
    for _ in range(n):
        cs = [cls[r.randrange(len(cls))] for _ in cls]
        s2, k2 = tot(cs); amostras.append(100.0 * s2 / k2)
    amostras.sort()
    return {"dif_pp": round(100.0 * s / k, 1), "ic95": [round(amostras[int(0.025 * n)], 1), round(amostras[int(0.975 * n) - 1], 1)],
            "clusters": len(cls), "tarefas": k}


def cmd_resumo(a):
    res = {}
    for p in a.arquivos:
        d = json.load(open(p))
        res[os.path.basename(p).replace(".json", "")] = d["resultados"]
        print(os.path.basename(p), json.dumps(resumo_de(d["resultados"]), ensure_ascii=False))
    for par in a.pares or []:
        x, y = par.split(":")
        print("%s − %s" % (x, y), bootstrap_pareado(res[x], res[y]))


def main():
    ap = argparse.ArgumentParser(prog="e16")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("manifesto"); sp.add_parser("recursos"); sp.add_parser("dados")
    p = sp.add_parser("treinar")
    p.add_argument("--init", choices=["pt", "aleatorio"], required=True); p.add_argument("--semente", type=int, default=1)
    p.add_argument("--minutos", type=float, default=25); p.add_argument("--min-passos", type=int, default=1000); p.add_argument("--saida", required=True)
    p = sp.add_parser("avaliar")
    p.add_argument("--trilha", choices=["A", "B"], required=True); p.add_argument("--particao", default="validacao")
    p.add_argument("--modelo"); p.add_argument("--sistema", default="nulo"); p.add_argument("--sem-feedback", action="store_true")
    p.add_argument("--orcamento", type=int, default=10); p.add_argument("--semente", type=int, default=1); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--saida", required=True)
    p = sp.add_parser("resumo")
    p.add_argument("arquivos", nargs="+"); p.add_argument("--pares", nargs="*")
    a = ap.parse_args()
    {"manifesto": cmd_manifesto, "recursos": cmd_recursos, "dados": cmd_dados, "treinar": cmd_treinar, "avaliar": cmd_avaliar,
     "resumo": cmd_resumo}[a.cmd](a)


if __name__ == "__main__":
    main()

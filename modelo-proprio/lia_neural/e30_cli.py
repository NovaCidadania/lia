"""E30 (docs/avaliacao/E30.md), fase 1 — G1: CE29 contra BASE no holdout reservado do E29.

O holdout é exatamente o registrado no E29 (§4): as 3 células-trio de mapa fora do dev (`e29_cli.trio_holdout`), 3 variantes
× 14 tarefas, mais `teste_in` (9 famílias × 6), semente 29003, gerado uma única vez com o código do E29 (`_gerar`, `_gerar_in`).
Os geradores BASE (SFT27-s) e CE29-s do E29 são congelados (hashes) antes de gerar. RK29 não é avaliado (ranking abandonado).
Busca fixa: SH4 (300 execuções, 60 s), executor próprio por sistema; posição da peça (oracle) só como diagnóstico.

  python -m lia_neural.e30_cli congelar_g1          # hashes de código, pesos, dados e análise do E29
  python -m lia_neural.e30_cli dados_g1             # teste_alvo (126) e teste_in (54), só depois do congelamento
  python -m lia_neural.e30_cli avaliar --particao teste_alvo|teste_in [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e30_cli analisar_g1          # uma vez
"""
import argparse, json, os, random, resource, time

from . import e29_cli as C29

HOME = C29.HOME
BASE = os.environ.get("LIA_E30_BASE") or os.path.join(HOME, "e30")
DADOS = os.path.join(BASE, "dados")
E29 = os.path.join(HOME, "e29")
SEMENTES = C29.SEMENTES
GERADORES_G1 = ("BASE", "CE29")
G1_GANHO = 10.0
G5_MARGEM = -5.0
REPO = C29.REPO
CODIGO = ["lia_neural/e30_cli.py", "../testes/modelo_proprio/teste_e30.py", "../docs/avaliacao/E30_resource_budget.md"] + \
    [c for c in C29.CODIGO if "teste_e29" not in c and "E29_resource" not in c] + ["lia_neural/e29_cli.py"]
ler, _sha, wilson = C29.ler, C29._sha, C29.wilson
suc, fa, nm = C29.suc, C29.fa, C29.nm
_boot = C29._boot


def _gravar_json(nome, x):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


def _json(nome):
    p = os.path.join(BASE, nome)
    return json.load(open(p)) if os.path.exists(p) else None


def _gravar(nome, ts):
    os.makedirs(DADOS, exist_ok=True)
    p = os.path.join(DADOS, nome + ".jsonl")
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    with open(p, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    os.chmod(p, 0o444)
    return {"tarefas": len(ts), "sha256": _sha(p)}


def arquivos_congelados():
    return [os.path.join(REPO, c) for c in CODIGO] + [C29.GEN_BASE[s] for s in SEMENTES] + \
        [C29.ger_path("CE29", s) for s in SEMENTES] + \
        [os.path.join(E29, "dados", p + ".jsonl") for p in ("cur29", "cur_val29", "dev_alvo", "retencao")] + \
        [os.path.join(E29, x) for x in ("c0.json", "analise_dev.json")]


def _congelamento_ok():
    c = _json("congelado_g1.json")
    if not c:
        return "falta congelamento"
    for arq, h in c["hashes"].items():
        if not os.path.exists(arq) or _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_congelar_g1(a):
    arqs = arquivos_congelados()
    falta = [p for p in arqs if not os.path.exists(p)]
    if falta:
        raise SystemExit("recusado: faltam %s" % falta[:3])
    if os.path.exists(os.path.join(E29, "dados", "teste_alvo.jsonl")) or os.path.exists(os.path.join(E29, "congelado.json")):
        raise SystemExit("recusado: o E29 já gerou holdout")
    _gravar_json("congelado_g1.json", {"hashes": {p: _sha(p) for p in arqs}})
    print("congelado: %d arquivos" % len(arqs))


def cmd_dados_g1(a):
    """mesma ordem e semente do E29 (`e29_cli.cmd_dados_teste`): teste_alvo das 3 células, depois teste_in"""
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    F = C29._F()
    r = random.Random(C29.SEM_TESTE)
    vistos = C29._vistos()
    man = {"particoes": {}, "grupos": {}, "celulas": [F.nome(c) for c in C29.trio_holdout()]}
    ts = []
    for cel in C29.trio_holdout():
        for var in C29.variantes(cel):
            x, info = C29._gerar(r, cel, var, C29.N_TESTE_TRIO_VAR, vistos, "teste_alvo", "trio_holdout"); ts += x
            man["grupos"]["teste_alvo|" + C29._chave(cel, var)] = info
    te = {"teste_alvo": ts}
    ts = []
    for f in F.FAM_RET:
        x, info = C29._gerar_in(r, f, C29.N_TESTE_IN, vistos, "teste_in")
        man["grupos"]["teste_in|" + x[0]["celula_e26"]] = info; ts += x
    te["teste_in"] = ts
    man["duplicatas_com_treino"] = {k: C29._dup_treino(v) for k, v in te.items()}
    man["duplicatas_com_qualquer_anterior"] = {k: sum(" ".join(t["tokens"]) in vistos for t in v) for k, v in te.items()}
    for k, v in te.items():
        man["particoes"][k] = _gravar(k, v)
    _gravar_json("dados/manifesto_g1.json", man)
    print(json.dumps({k: man[k] for k in ("particoes", "duplicatas_com_treino")}, indent=1))


def _so_g1():
    """a avaliação do E29 percorre C29.GERADORES; no G1 só BASE e CE29"""
    C29.GERADORES = GERADORES_G1


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    _so_g1()
    if a.arquivo is None:
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    suf = "" if a.partes == 1 else ".parte%d" % a.parte
    dst = os.path.join(BASE, "aval", a.particao + suf + (".smoke%d" % a.limite if a.limite else "") + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    if not os.path.exists(src):
        raise SystemExit("recusado: partição %s não gerada" % a.particao)
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = C29._carregar()
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        t = dict(t)
        t.setdefault("celula_e26", t.get("celula"))
        if a.arquivo:
            t["particao"] = a.particao
        regs.append(C29.avaliar_tarefa(t, mods, cob=a.particao == "teste_alvo"))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


def _ler_aval(p):
    import glob
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def estrato(r):
    return "%s|%s" % (r["celula"], r.get("variante"))


def dif_cv(regs, ga, gb):
    """ga − gb: agregado = média das 3 sementes por tarefa, bootstrap pareado estratificado por célula × variante"""
    a_, b_ = nm(ga), nm(gb)
    ag = _boot([(estrato(r), sum(suc(r, a_(s)) - suc(r, b_(s)) for s in SEMENTES) / len(SEMENTES)) for r in regs])
    ps = {s: _boot([(estrato(r), suc(r, a_(s)) - suc(r, b_(s))) for r in regs]) for s in SEMENTES}
    return {"agregado": ag, "por_semente": ps}


def gate_g1(rc, ri):
    d = dif_cv(rc, "CE29", "BASE")
    g5 = {}
    for c in sorted({r["celula"] for r in ri}):
        rs = [r for r in ri if r["celula"] == c]
        g5[c] = C29.pool(rs, lambda r, s: suc(r, nm("CE29")(s)) - suc(r, nm("BASE")(s)))
    ag = d["agregado"]
    return {"G1": {"CE29_menos_BASE": d, "passa": ag["dif_pp"] >= G1_GANHO and ag["ic95"][0] > 0},
            "G5_teste_in": {"por_familia": g5, "passa": all(v["ic95"][0] >= G5_MARGEM for v in g5.values())}}


def cmd_analisar_g1(a):
    rc, ri = _ler_aval("teste_alvo"), _ler_aval("teste_in")
    if not rc or not ri:
        raise SystemExit("faltam avaliações do holdout")
    if len(rc) != 126 or len(ri) != 54:
        raise SystemExit("recusado: avaliação incompleta (%d, %d)" % (len(rc), len(ri)))
    R = gate_g1(rc, ri)
    R["tabelas"] = {"teste_alvo": C29.tabela(rc), "teste_in": C29.tabela(ri)}
    R["por_celula"] = {c: dif_cv([r for r in rc if r["celula"] == c], "CE29", "BASE") for c in sorted({r["celula"] for r in rc})}
    R["por_variante"] = {v: dif_cv([r for r in rc if r.get("variante") == v], "CE29", "BASE") for v in sorted({r.get("variante") for r in rc})}
    R["comparacoes"] = {}
    for p, rg in (("teste_alvo", rc), ("teste_in", ri)):
        x = {"CE29−A0": C29.dif(rg, "CE29", "A0"), "BASE−A0": C29.dif(rg, "BASE", "A0")}
        for g in GERADORES_G1:
            for c in ("centro", "N0", "C0"):
                x["%s−%s" % (g, c)] = C29.pool(rg, lambda r, s, g=g, c=c: suc(r, nm(g)(s)) - suc(r, c))
        R["comparacoes"][p] = x
    R["fa"] = {p: {"por_tarefa_CE29_menos_BASE": {s: C29.comparar_fa(rg, nm("CE29")(s), nm("BASE")(s)) for s in SEMENTES},
                   "entre_aceitos": {g: C29.fa_entre(rg, nm(g)) for g in GERADORES_G1}} for p, rg in (("teste_alvo", rc), ("teste_in", ri))}
    R["diag_posicao_oracle"] = C29.diag_pos(rc)
    _gravar_json("analise_g1.json", R)
    print(json.dumps({k: R[k] for k in ("G1", "G5_teste_in")}, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("congelar_g1", "dados_g1", "analisar_g1"):
        sp.add_parser(n)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True, choices=["teste_alvo", "teste_in"])
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: tarefas de outro arquivo (dados já consumidos)")
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()

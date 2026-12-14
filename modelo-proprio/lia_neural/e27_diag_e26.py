"""E27 fase 0: auditoria dos programas aceitos no dev do E26 (consumido; só diagnóstico).

Reproduz a busca SH4-S-s (mesma lista F4, mesma pontuação, mesma ordem, mesma semente da busca) nas tarefas do
dev_comb do E26 em que algum SH4-S aceitou algo, guarda o programa aceito e confere a reprodução contra os registros.

  python -m lia_neural.e27_diag_e26 rodar --parte P --partes N
  python -m lia_neural.e27_diag_e26 juntar
"""
import argparse, glob, json, os, random, resource, time

from . import e26_cli as C

SAIDA = os.path.join(os.path.expanduser("~/.lia/modelo-proprio/e27"), "diag_e26")


def tarefas():
    regs = {r["id"]: r for r in C._ler_aval("dev_comb")}
    ts = [t for t in C.ler(os.path.join(C.DADOS, "dev_comb.jsonl"))
          if any(regs[t["id"]]["sistemas"]["SH4-S-s%d" % s]["b300"]["aceitou"] for s in C.SEMENTES)]
    return ts, regs


def rodar_tarefa(t, mods):
    from . import e22_busca as B, e22_fluxo as F22, e25_fluxo as F
    capt = {}
    orig = B._resultado

    def res(t_, orc, ordem, esb):
        capt["aceito"] = orc.aceito
        return orig(t_, orc, ordem, esb)
    B._resultado = res
    try:
        listas = {s: F.Fluxo(mods["G"]["S"][s], t) for s in C.SEMENTES}
        ex = B.Executor(t)
        rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
        ords = {k: B.ordem_esbocos(t, ("pecas", mods["divp"][k]), rr) for k in (1, 2)}
        on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
        for v in listas.values():
            prep = []
            for o in [ords[1][0], ords[2][0], on]:
                for ch in B._esbocos(v, o, B.S_ESBOCOS, None):
                    if ch not in prep:
                        v.de4(ch); prep.append(ch)
        out = {}
        for s in C.SEMENTES:
            vis = F.Vista(listas[s], "f4")
            pt = B.Pontuadores(vis)
            o1, b1 = ords[C.A[s]]
            capt.clear()
            x = B.iterativa(vis, ex, pt, o1, b1, ("gen", mods["G"]["S"][s]), C.LAMBDA_H, C.M_H, C.R_H, semente="SH4-S-s%d" % s)
            out["SH4-S-s%d" % s] = {"b300": x["b300"], "top1": x["top1"],
                                    "aceito": capt["aceito"][1] if capt.get("aceito") else None,
                                    "execucao": capt["aceito"][0] if capt.get("aceito") else None}
        return out
    finally:
        B._resultado = orig


def cmd_rodar(a):
    import torch
    torch.set_num_threads(2)
    os.makedirs(SAIDA, exist_ok=True)
    dst = os.path.join(SAIDA, "parte%d.json" % a.parte)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    ts, regs = tarefas()
    ts = ts[a.parte::a.partes][:a.limite or None]
    mods = C._carregar(["S"])
    out, t0 = [], time.time()
    for i, t in enumerate(ts):
        x = rodar_tarefa(t, mods)
        rep = {k: (v["b300"] == regs[t["id"]]["sistemas"][k]["b300"]) for k, v in x.items()}
        out.append({"id": t["id"], "celula": t["celula_e26"], "sistemas": x, "reproduz": rep})
        print("%d/%d %.0fs rss %d MB reproduz %s" % (i + 1, len(ts), time.time() - t0,
              resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, all(rep.values())), flush=True)
    json.dump(out, open(dst, "w"), indent=1)


# ------------------------------------------------------------------ análise dos aceitos
def _ifs(e, acc):
    """todos os nós IF (em qualquer profundidade)"""
    if isinstance(e, list):
        if e and e[0] == "IF":
            acc.append(e)
        for x in e:
            _ifs(x, acc)
    return acc


def _chamadas(e, acc):
    if isinstance(e, list):
        if e and e[0] in ("ABS", "MIN", "MAX"):
            acc.append(e)
        for x in e[1:]:
            _chamadas(x, acc)
    return acc


def mutantes_candidato(ast):
    """mutantes genéricos do candidato (não dependem da referência nem da célula): para cada IF, condição -> TRUE e
    condição -> NOT condição; para cada chamada ABS/MIN/MAX, chamada -> argumento mais profundo"""
    from . import e23_tarefas as F23, e26_tarefas as F
    out = []
    for nd in _ifs(ast, []):
        for novo in ("TRUE", ["NOT", nd[1]]):
            out.append(("guarda", F._subst_eq(ast, nd[1], novo)))
    for cm in _chamadas(ast, []):
        out.append(("chamada", F._subst_eq(ast, cm, max(cm[1:], key=F23.prof))))
    return out


def filtro_mutacao(t, toks):
    """-> (rejeita, motivo): rejeita se algum mutante do candidato também passa nos visíveis (a peça não é
    determinada pelos exemplos); mutante inválido/que falha na execução conta como 'morto'"""
    from . import e17_dsl as D, e17_tarefas as T17, e18_tarefas as T, e20_busca as S20
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(toks, *sig)
    for tipo, m in mutantes_candidato(ast):
        try:
            mt = T.canon(T17.serializar(m))
        except Exception:
            continue
        if mt == list(toks):
            continue
        try:
            if S20.passa_visiveis(t, mt):
                return True, tipo
        except Exception:
            continue
    return False, None


def _tem_guarda(toks):
    return "IF" in toks


def cmd_analisar(a):
    from . import e20_tarefas as E
    dev = {t["id"]: t for t in C.ler(os.path.join(C.DADOS, "dev_comb.jsonl"))}
    rs = [r for f in sorted(glob.glob(os.path.join(SAIDA, "parte*.json"))) for r in json.load(open(f))]
    linhas, n_rep = [], 0
    for r in rs:
        t = dev[r["id"]]
        ref_sk = E.esboco_de_tokens(t["tokens"])
        for k, x in r["sistemas"].items():
            n_rep += r["reproduz"][k]
            if not x["aceito"]:
                continue
            toks = x["aceito"]
            sk = E.esboco_de_tokens(toks)
            rej, mot = filtro_mutacao(t, toks)
            linhas.append({"id": r["id"], "celula": r["celula"], "sistema": k, "correto": x["b300"]["sucesso"],
                           "esboco_ref": ref_sk, "esboco_cand": sk, "mesmo_esboco": sk == ref_sk,
                           "ref_guarda": _tem_guarda(t["tokens"]), "cand_guarda": _tem_guarda(toks),
                           "top1": x["top1"], "rejeita_mutacao": rej, "motivo": mot, "cand": " ".join(toks),
                           "ref": " ".join(t["tokens"])})
    # referência: o filtro não pode rejeitar a própria referência (por construção do teste discriminante)
    ref_rej = sum(filtro_mutacao(dev[i], dev[i]["tokens"])[0] for i in {r["id"] for r in rs})

    def tab(ls):
        ok = [l for l in ls if l["correto"]]; fa = [l for l in ls if not l["correto"]]
        return {"aceitos": len(ls), "corretos": len(ok), "falsos": len(fa),
                "falsos_sem_guarda_da_ref": sum(l["ref_guarda"] and not l["cand_guarda"] for l in fa),
                "falsos_esboco_diferente": sum(not l["mesmo_esboco"] for l in fa),
                "corretos_esboco_diferente": sum(not l["mesmo_esboco"] for l in ok),
                "filtro_rejeita_falsos": sum(l["rejeita_mutacao"] for l in fa),
                "filtro_rejeita_corretos": sum(l["rejeita_mutacao"] for l in ok)}
    out = {"tarefas": len(rs), "reproducao_b300": "%d/%d" % (n_rep, 3 * len(rs)), "referencias_rejeitadas": ref_rej,
           "total": tab(linhas), "por_semente": {k: tab([l for l in linhas if l["sistema"] == k]) for k in sorted({l["sistema"] for l in linhas})},
           "linhas": linhas}
    json.dump(out, open(os.path.join(SAIDA, "analise.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in out.items() if k != "linhas"}, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("rodar"); p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1)
    p.add_argument("--limite", type=int, default=0)
    sp.add_parser("analisar")
    a = ap.parse_args()
    {"rodar": cmd_rodar, "analisar": cmd_analisar}[a.cmd](a)


if __name__ == "__main__":
    main()

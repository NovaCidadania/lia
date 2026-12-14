"""E28 fase 0b (docs/avaliacao/E28.md §0): o sinal de execução reconhece a peça certa dentro do contexto?

Só em dados JÁ CONSUMIDOS do E27 (dev_alvo e teste_alvo), gerador SFT27-s1, casos em que a SH4 falhou e a cobertura
oracle por peça achou as peças (o diagnóstico usa a referência: é só para decidir o desenho da busca, não é medida de
sistema). Para cada buraco cuja peça oracle não é a 1ª do gerador:
  - posição da peça oracle na ordem do gerador (logprob);
  - posição pelo sinal de execução no contexto guloso (outros buracos no 1º do gerador): os candidatos do buraco são
    executados um a um e ordenados por sinal (desempate pela ordem do gerador), para ex e dens;
  - o mesmo no contexto oracle (outros buracos com as peças oracle): teto do que uma busca por coordenadas veria se os
    outros buracos já estivessem certos.
Execuções aqui não contam orçamento (diagnóstico).

  python -m lia_neural.e28_sinal [--limite N]
"""
import argparse, glob, json, os, random, statistics as st

HOME = os.path.expanduser("~/.lia/modelo-proprio")
E27 = os.path.join(HOME, "e27")
SAIDA = os.path.join(HOME, "e28", "diag_e27")
TETO_CANDS = 400


def main():
    import torch
    from . import e20_tarefas as E, e21_buracos as H, e22_busca as B, e25_fluxo as F, e27_cli as C, e28_busca as Z
    ap = argparse.ArgumentParser(); ap.add_argument("--limite", type=int, default=0); a = ap.parse_args()
    torch.set_num_threads(2)
    mods = C._carregar(["SFT27"])
    m = mods["G"]["SFT27"][1]
    casos = []
    for p in ("dev_alvo", "teste_alvo"):
        ts = {json.loads(x)["id"]: json.loads(x) for x in open(os.path.join(E27, "dados", p + ".jsonl"))}
        for f in sorted(glob.glob(os.path.join(E27, "aval", p + ".parte*.json"))):
            for r in json.load(open(f))["registros"]:
                if r["cob4_SFT27-s1"]["cob_eq"] and not r["sistemas"]["SH4-SFT27-s1"]["b300"]["aceitou"]:
                    casos.append((p, ts[r["id"]]))
    if a.limite:
        casos = casos[:a.limite]
    linhas = []
    for p, t in casos:
        fl = F.Fluxo(m, t)
        v = F.Vista(fl, "f4")
        pont = B.Pontuadores(v)
        ex = B.Executor(t)
        ch = E.esboco_de_tokens(t["tokens"])
        f = v.de(ch)
        if f is None:
            continue
        cob = F.cobertura_pos(fl, "f4")
        if not cob["cob_eq"]:
            continue
        nb = len(f["cands"])
        g = [pont.escores("gen", m, ch, i) for i in range(nb)]
        og = [sorted(range(len(gi)), key=lambda j: (-gi[j], j)) for gi in g]
        orac = cob["pos"]                                         # índice na lista F4 da peça oracle por buraco
        gul = [og[i][0] for i in range(nb)]
        for i in range(nb):
            if orac[i] == gul[i]:
                continue
            rk_gen = og[i].index(orac[i])
            res = {"particao": p, "id": t["id"], "celula": t["celula_e26"], "buraco": i, "n_cands": len(og[i]),
                   "pos_gen": rk_gen}
            for nome_ctx, ctx in (("gul", gul), ("orac", orac)):
                cand = og[i][:TETO_CANDS]
                if orac[i] not in cand:
                    continue
                sc = {}
                for j in cand:
                    es = [f["cands"][k][ctx[k] if k != i else j] for k in range(nb)]
                    toks = H.montar(f["sk"], es)
                    if not B.valido(v, toks):
                        sc[j] = None
                        continue
                    _passa, _ac, tr = ex.rodar(toks)
                    sc[j] = {s: Z.sinal(s, tr) for s in Z.SINAIS}
                for s in Z.SINAIS:
                    val = [j for j in cand if sc[j] is not None]
                    if orac[i] not in val:
                        res["pos_%s_%s" % (s, nome_ctx)] = None
                        continue
                    ordj = sorted(val, key=lambda j: (-sc[j][s], og[i].index(j)))
                    res["pos_%s_%s" % (s, nome_ctx)] = ordj.index(orac[i])
                    res["sinal_%s_%s" % (s, nome_ctx)] = round(sc[orac[i]][s], 3)
                    res["sinal_%s_%s_gul" % (s, nome_ctx)] = round(sc[ctx[i]][s], 3) if sc.get(ctx[i]) else None
            linhas.append(res)
        print(p, t["id"], "buracos fundos", sum(1 for x in linhas if x["id"] == t["id"]), flush=True)
    os.makedirs(SAIDA, exist_ok=True)
    json.dump(linhas, open(os.path.join(SAIDA, "sinal_linhas.json"), "w"))
    out = {"n_buracos": len(linhas), "n_tarefas": len({x["id"] for x in linhas})}
    for k in ("pos_gen", "pos_ex_gul", "pos_dens_gul", "pos_ex_orac", "pos_dens_orac"):
        xs = [x[k] for x in linhas if x.get(k) is not None]
        out[k] = {"n": len(xs), "mediana": st.median(xs) if xs else None, "top1": sum(x == 0 for x in xs),
                  "top5": sum(x < 5 for x in xs), "top20": sum(x < 20 for x in xs)}
    json.dump(out, open(os.path.join(SAIDA, "sinal.json"), "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()

"""E28 fase 0 (docs/avaliacao/E28.md §0): onde a busca SH4 do E27 perde, medido em dados JÁ CONSUMIDOS do E27
(dev_alvo e teste_alvo; registros de avaliação gravados, nada é reavaliado).

Para cada tarefa × semente × gerador (BASE, SFT27):
  - posição do esboço da referência na ordem DIV-P da linhagem A[s] (a mesma ordem que a SH4 usou; a busca visita as
    S_ESBOCOS = 3 primeiras que têm fluxo);
  - cobertura oracle por peça (`cob4_*`, com vazamento da referência: esboço da referência e referência nos outros buracos)
    e a pior posição das peças;
  - sucesso @300 da SH4.
Classes (diagnóstico, não gate): sucesso; esboço da referência fora dos 3 visitados; dentro, mas peça fora da lista F4;
dentro e coberto (falha de ordem/combinação). Uma falha com esboço diferente ainda pode ter programa equivalente noutro
esboço; isso não é medido aqui.

  python -m lia_neural.e28_diag_e27
"""
import glob, json, os, random, statistics as st

import torch

HOME = os.path.expanduser("~/.lia/modelo-proprio")
E27 = os.path.join(HOME, "e27")
SAIDA = os.path.join(HOME, "e28", "diag_e27")
A = {1: 1, 2: 2, 3: 1}
PARTICOES = ("dev_alvo", "teste_alvo")


def _ordens(t, divp):
    from . import e22_busca as B
    rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
    return {k: B.ordem_esbocos(t, ("pecas", divp[k]), rr)[0] for k in (1, 2)}


def main():
    from . import e20_pecas as P, e20_tarefas as E, e24_cli as C24
    divp = {}
    for k in (1, 2):
        m = P.Pecas(); m.load_state_dict(torch.load(os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt"), weights_only=True)); m.eval()
        divp[k] = m
    linhas = []
    for p in PARTICOES:
        ts = {}
        for x in open(os.path.join(E27, "dados", p + ".jsonl")):
            t = json.loads(x); ts[t["id"]] = t
        regs = [r for f in sorted(glob.glob(os.path.join(E27, "aval", p + ".parte*.json"))) for r in json.load(open(f))["registros"]]
        for r in regs:
            t = ts[r["id"]]
            ref = E.esboco_de_tokens(t["tokens"])
            ords = _ordens(t, divp)
            for s in (1, 2, 3):
                o = ords[A[s]]
                rank = o.index(ref) if ref in o else None
                for g in ("BASE", "SFT27"):
                    c = r["cob4_%s-s%d" % (g, s)]
                    x = r["sistemas"]["SH4-%s-s%d" % (g, s)]
                    pos = c.get("pos") or []
                    linhas.append({"particao": p, "id": r["id"], "celula": r["celula"], "semente": s, "gerador": g,
                                   "rank_esboco_ref": rank, "cob_eq": bool(c.get("cob_eq")),
                                   "pior_pos": max(pos) if pos and all(q is not None for q in pos) else None,
                                   "buracos": len(pos), "sucesso": bool(x["b300"]["sucesso"]),
                                   "aceitou": bool(x["b300"]["aceitou"]), "visitados": x.get("visitados")})
    os.makedirs(SAIDA, exist_ok=True)
    json.dump(linhas, open(os.path.join(SAIDA, "linhas.json"), "w"))
    out = {}
    for p in PARTICOES:
        for g in ("BASE", "SFT27"):
            ls = [l for l in linhas if l["particao"] == p and l["gerador"] == g]
            cl = {"sucesso": 0, "falso_aceite": 0, "esboco_fora_top3": 0, "peca_fora_lista": 0, "coberto_nao_achado": 0}
            pior_cob_nao = []
            for l in ls:
                if l["sucesso"]:
                    cl["sucesso"] += 1
                elif l["aceitou"]:
                    cl["falso_aceite"] += 1
                elif l["rank_esboco_ref"] is None or l["rank_esboco_ref"] >= 3:
                    cl["esboco_fora_top3"] += 1
                elif not l["cob_eq"]:
                    cl["peca_fora_lista"] += 1
                else:
                    cl["coberto_nao_achado"] += 1
                    if l["pior_pos"] is not None:
                        pior_cob_nao.append(l["pior_pos"])
            ranks = [l["rank_esboco_ref"] for l in ls]
            out["%s|%s" % (p, g)] = {
                "n": len(ls), "classes": cl,
                "rank_esboco_ref": {"0": sum(x == 0 for x in ranks), "1-2": sum(x in (1, 2) for x in ranks),
                                    "3-5": sum(x is not None and 3 <= x <= 5 for x in ranks),
                                    ">=6": sum(x is not None and x >= 6 for x in ranks), "fora": sum(x is None for x in ranks)},
                "sucesso_com_esboco_top3": sum(l["sucesso"] for l in ls if l["rank_esboco_ref"] is not None and l["rank_esboco_ref"] < 3),
                "n_esboco_top3": sum(1 for l in ls if l["rank_esboco_ref"] is not None and l["rank_esboco_ref"] < 3),
                "pior_pos_coberto_nao_achado": {"n": len(pior_cob_nao), "mediana": st.median(pior_cob_nao) if pior_cob_nao else None,
                                                "<=3": sum(x <= 3 for x in pior_cob_nao), "4-50": sum(4 <= x <= 50 for x in pior_cob_nao),
                                                ">50": sum(x > 50 for x in pior_cob_nao)}}
    json.dump(out, open(os.path.join(SAIDA, "analise.json"), "w"), indent=1)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()

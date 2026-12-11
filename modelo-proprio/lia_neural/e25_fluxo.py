"""E25: fluxo F4 do E24 + F4n (F4 deduplicada pela normalização segura, e25_norm) e cobertura com POSIÇÃO do equivalente.

cobertura_pos (diagnóstico; lê a referência): por buraco, a posição na lista da primeira expressão exata ou equivalente
(mesma regra do E22: referência nos outros buracos, visíveis + equivalência amostrada em 100 entradas), e se ela também
está na lista F2 do gerador (origem "modelo") ou só na gramática (origem "gramatica").
"""
from . import e17_dsl as D
from . import e20_busca as S20
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e22_fluxo as F22
from . import e24_fluxo as F24
from . import e25_norm as N

Vista = F24.Vista


class Fluxo(F24.Fluxo):
    def de4(self, chave):
        f = super().de4(chave)
        if f is not None and "f4n" not in f:
            pares = [N.dedup(l) for l in f["f4"]]
            f["f4n"] = [p[0] for p in pares]
            f["n_dedup"] = [p[1] for p in pares]
        return f


def cobertura_pos(fl, lista="f4"):
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        return {"cob_eq": False, "cob_exata": False, "pos": [], "origem": []}
    f = fl.de4(ch)
    if f is None:
        return {"cob_eq": False, "cob_exata": False, "pos": [], "origem": []}
    sk, ref = f["sk"], H.buracos(f["sk"], t["tokens"])
    pos, orig, escolha = [], [], []
    for i, (r, c) in enumerate(zip(ref, f[lista])):
        if r in c:
            k, e = c.index(r), r
        else:
            k = e = None
            for j, x in enumerate(c):
                prog = H.montar(sk, ref[:i] + [x] + ref[i + 1:])
                if len(prog) > D.LIM.max_tokens or not D.valido(prog, *fl.sig) or not S20.passa_visiveis(t, prog):
                    continue
                if F22._equiv(t, prog, t["tokens"], "e22-cob-b|%s|%d" % (t["id"], i), 100):
                    k, e = j, x
                    break
        pos.append(k)
        orig.append(None if e is None else ("modelo" if e in f["cands"][i] else "gramatica"))
        escolha.append(e if e is not None else r)
    ok = all(p is not None for p in pos)
    ex = all(r in c for r, c in zip(ref, f[lista]))
    cob = ok and (ex or F22._equiv(t, H.montar(sk, escolha), t["tokens"], "e22-cob|" + t["id"], 300))
    return {"cob_eq": bool(cob), "cob_exata": ex, "pos": pos, "origem": orig, "esboco_ref": [ch[0], list(ch[1])],
            "buracos": len(ref), "buracos_ok_eq": sum(p is not None for p in pos)}

"""E22: fluxo F2 = feixe do gerador E18 por buraco (busca composicional), sem ler a referência.

Para cada esboço visitado:
  * os 12 preenchimentos do E21 (mesma semente) dão o contexto guloso (`gul`, o 1º preenchimento é o argmax) e a frequência
    por buraco (`freq`, usada pelo `centro`);
  * F1 = os candidatos do E21 por buraco (teto 200, ordem fixa a, b, d, c, e, f);
  * FB = para cada buraco i, as W melhores expressões completas sob o gerador E18 s1, decodificadas com feixe (autômato de
    tipos) a partir do contrato + esboço + contexto guloso dos buracos anteriores; ficam só as que montam programa válido
    com o contexto guloso;
  * F2 = FB, seguido dos candidatos de F1 que não estão em FB (sem duplicatas), com teto total MAX_F2 por buraco.
A cobertura (lê a referência, só avaliação) é medida de dois jeitos:
  * exata: cada buraco da referência está na lista do seu buraco, no esboço da referência;
  * equivalente: para cada buraco, algum candidato que, com os demais buracos da referência, é equivalente à referência
    (100 entradas); o programa montado com as escolhas de todos os buracos precisa ser equivalente (300 entradas).
"""
import random
from collections import Counter

import torch

from . import e17_dsl as D
from . import e18_contrato as K
from . import e18_modelo as M
from . import e18_tarefas as T
from . import e20_busca as S20
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e21_busca as B21

VERSAO = "lia-e22-fluxo/1"
K_FLUXO = 12
W_FEIXE = 64
MAX_F2 = 256
MAXLEN_BURACO = 13


@torch.no_grad()
def feixe_buraco(modelo, ids, sig, sk, ctx, i, W=W_FEIXE, maxlen=MAXLEN_BURACO):
    """-> [(tokens, logp)] das expressões completas do buraco i, em ordem de logp (gerador, autômato, sem tokens estruturais)"""
    pre, k = [], 0
    for s in sk:
        if s.startswith("<"):
            if k == i:
                break
            pre += ctx[k]; k += 1
        else:
            pre.append(s)
    a0 = D.Automato(*sig)
    for tok in pre:
        a0.consumir(tok)
    if len(ids) + len(pre) + maxlen >= M.CTX - 1:
        return []
    kv, lg = M._prefixo(modelo, ids)
    p = len(ids)
    for x in pre:
        lg, kv = M._passo(modelo, kv, torch.tensor([M.dsl(x)]), p); p += 1
    vivos = [([], 0.0, a0, 1)]
    fim = []
    for passo in range(maxlen):
        exp = []
        for b, (seq, lp, a, need) in enumerate(vivos):
            perm = [x for x in a.permitidos() if x not in S20._ESTRUT]
            if not perm:
                continue
            l = torch.log_softmax(lg[b, torch.tensor([D.IDX[x] for x in perm])], -1).tolist()
            exp += [(lp + l[j], b, x) for j, x in enumerate(perm)]
        exp.sort(key=lambda z: (-z[0], z[1], z[2]))
        novos, sel = [], []
        for lp, b, x in exp:
            seq, _, a, need = vivos[b]
            n2 = need + ((len(D.OPS[x][1]) - 1) if x in D.OPS else -1)
            if n2 == 0:
                fim.append((lp, seq + [x]))
                continue
            if len(novos) >= W or passo == maxlen - 1:
                continue
            a2 = a.copia(); a2.consumir(x)
            novos.append((seq + [x], lp, a2, n2)); sel.append((b, x))
        if not novos:
            break
        bi = torch.tensor([b for b, _ in sel])
        kv = [(K_.index_select(0, bi), V_.index_select(0, bi)) for K_, V_ in kv]
        lg, kv = M._passo(modelo, kv, torch.tensor([M.dsl(x) for _, x in sel]), p); p += 1
        vivos = novos
    fim.sort(key=lambda z: (-z[0], z[1]))
    out, vis = [], set()
    for lp, s in fim:
        if tuple(s) not in vis:
            vis.add(tuple(s)); out.append((s, lp))
        if len(out) >= W:
            break
    return out


class Fluxo:
    """fluxo comum de uma tarefa (F1 e F2 por esboço). Não lê t["tokens"]."""

    def __init__(self, gerador, t, W=W_FEIXE):
        self.g, self.t, self.W = gerador, t, W
        self.sig = B21.sig_de(t)
        self.ids = M.codificar(K.contrato_de(t, "parser"), t, None)
        self.esb = {}

    def de(self, chave):
        if chave not in self.esb:
            sk = E.ESBOCOS[chave]
            g = torch.Generator().manual_seed(B21.sem("e21-fluxo", self.t["id"], chave) % (2 ** 63))
            fills = S20.preencher(self.g, self.t, self.ids, sk, K_FLUXO, 1.0, g)
            f1 = H.candidatos(self.t, sk, fills)
            if f1 is None:
                self.esb[chave] = None
                return None
            hs = [H.buracos(sk, f) for f in fills]
            gul = hs[0]
            freq = [Counter(tuple(h[i]) for h in hs) for i in range(len(f1))]
            f2 = []
            for i in range(len(f1)):
                vistos, lst = set(), []
                for e, _lp in feixe_buraco(self.g, self.ids, self.sig, sk, gul, i, self.W):
                    prog = H.montar(sk, gul[:i] + [e] + gul[i + 1:])
                    if len(prog) <= D.LIM.max_tokens and D.valido(prog, *self.sig):
                        vistos.add(tuple(e)); lst.append(e)
                for e in f1[i]:
                    if len(lst) >= MAX_F2:
                        break
                    if tuple(e) not in vistos:
                        vistos.add(tuple(e)); lst.append(e)
                f2.append(lst)
            self.esb[chave] = {"sk": sk, "f1": f1, "cands": f2, "gul": gul, "freq": freq, "n_feixe": None}
        return self.esb[chave]


def _equiv(t, a, b, sem, n):
    return T.equivalente(a, b, B21.sig_de(t), random.Random(sem), n)


def cobertura(fl, lista="cands"):
    """lê a referência (avaliação). -> {cob_exata, cob_eq, buracos_ok_exata, buracos_ok_eq, buracos}"""
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        return {"cob_exata": False, "cob_eq": False, "esboco_ref": None}
    f = fl.de(ch)
    if f is None:
        return {"cob_exata": False, "cob_eq": False, "esboco_ref": [ch[0], list(ch[1])], "buracos": 0}
    sk, ref = f["sk"], H.buracos(f["sk"], t["tokens"])
    ls = f[lista]
    ok_ex = [r in c for r, c in zip(ref, ls)]
    escolha, ok_eq = [], []
    for i, (r, c) in enumerate(zip(ref, ls)):
        if r in c:
            escolha.append(r); ok_eq.append(True); continue
        achou = None
        for e in c:
            prog = H.montar(sk, ref[:i] + [e] + ref[i + 1:])
            if len(prog) > D.LIM.max_tokens or not D.valido(prog, *fl.sig) or not S20.passa_visiveis(t, prog):
                continue
            if _equiv(t, prog, t["tokens"], "e22-cob-b|%s|%d" % (t["id"], i), 100):
                achou = e
                break
        escolha.append(achou if achou is not None else r); ok_eq.append(achou is not None)
    cob_eq = all(ok_eq) and (all(ok_ex) or _equiv(t, H.montar(sk, escolha), t["tokens"], "e22-cob|" + t["id"], 300))
    return {"cob_exata": all(ok_ex), "cob_eq": bool(cob_eq), "esboco_ref": [ch[0], list(ch[1])],
            "buracos_ok_exata": sum(ok_ex), "buracos_ok_eq": sum(ok_eq), "buracos": len(ref)}

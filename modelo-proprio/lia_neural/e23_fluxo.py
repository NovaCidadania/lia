"""E23 (docs/avaliacao/E23.md §2): fluxo F3 = F2 do E22 + gramática tipada de expressões por buraco, sem ler a referência.

Por esboço visitado: F2 (E22, feixe W64 do gerador E18 s1 + F1, teto 256) e, por buraco, a lista F3 (e23_gramatica.f3,
teto K_F3, primeiro os 128 primeiros de F2, depois as produções novas da gramática em ordem de logprob do gerador E18 s1 no
contexto guloso, depois o resto de F2). Guarda também, só para diagnóstico, a gramática sem teto (F2 ∪ todas as produções).
A cobertura (lê a referência, só avaliação) é a do E22 (e22_fluxo.cobertura) aplicada a cada lista.
"""
import time

from . import e22_busca as B
from . import e22_fluxo as F
from . import e23_gramatica as G

VERSAO = "lia-e23-fluxo/1"
K_F3 = 1024


class Fluxo(F.Fluxo):
    """F2 (E22, `de`) + F3 (E23, `de3`, materializado só quando um sistema da gramática pede). Não lê t["tokens"]."""

    def de3(self, chave):
        f = self.de(chave)
        if f is None or "f3" in f:
            return f
        t0 = time.time()
        f3, tudo, nnov = [], [], []
        ks, kpos = G.constantes(self.t)
        for i, f2 in enumerate(f["cands"]):
            lst, nv, nov = G.f3(self.t, self.sig, f["sk"], f["gul"], i, f2, ordem="gen", K=K_F3,
                                logp=lambda cs, i=i: B.logp_gen(self.g, self.ids, self.sig, f["sk"], f["gul"], i, cs), devolver_novos=True)
            f3.append(lst); nnov.append(nv)
            tudo.append(f2 + [e for e in nov if e not in f2])
        f["f3"], f["gtudo"], f["n_novos"] = f3, tudo, nnov
        f["f3_256"] = [x[:256] for x in f3]
        f["seg_f3"] = round(time.time() - t0, 2)
        return f


def cobertura(fl, lista):
    return F.cobertura(fl, lista)

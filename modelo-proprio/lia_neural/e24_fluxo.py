"""E24 (docs/avaliacao/E24.md §2–3): fluxo por esboço com o gerador em uso (E18 ou E24) e a lista F4 da gramática G24.

`Fluxo(gerador, t)`: F2 do E22 (feixe W64 do gerador + F1 dos preenchimentos do mesmo gerador, teto 256) e, por buraco, F4
(e24_gramatica.f4, teto MAX_F4, ordem do gerador em uso). Guarda, só para diagnóstico, a lista sem teto ("g4tudo").
Não lê t["tokens"]. A cobertura (lê a referência; só avaliação) é a do E22 aplicada a cada lista.
"""
import time

from . import e22_busca as B
from . import e22_fluxo as F
from . import e24_gramatica as G

VERSAO = "lia-e24-fluxo/1"


class Fluxo(F.Fluxo):
    def de4(self, chave):
        f = self.de(chave)
        if f is None or "f4" in f:
            return f
        t0 = time.time()
        f4, tudo, n23, nnov = [], [], [], []
        for i, f2 in enumerate(f["cands"]):
            lst, a, b, td = G.f4(self.t, self.sig, f["sk"], f["gul"], i, f2,
                                 lambda cs, i=i: B.logp_gen(self.g, self.ids, self.sig, f["sk"], f["gul"], i, cs))
            f4.append(lst); tudo.append(td); n23.append(a); nnov.append(b)
        f["f4"], f["g4tudo"], f["n_e23"], f["n_novas"] = f4, tudo, n23, nnov
        f["seg_f4"] = round(time.time() - t0, 2)
        return f


class Vista:
    """o mesmo fluxo com outra lista no lugar de "cands" (para a busca do E22 sem mudar o código congelado)"""

    def __init__(self, fl, lista):
        self._fl, self._lista, self._c = fl, lista, {}

    def __getattr__(self, k):
        return getattr(self._fl, k)

    def de(self, ch):
        if ch not in self._c:
            f = self._fl.de4(ch)
            self._c[ch] = None if f is None else {**f, "cands": f[self._lista]}
        return self._c[ch]


def cobertura(fl, lista):
    return F.cobertura(fl, lista)

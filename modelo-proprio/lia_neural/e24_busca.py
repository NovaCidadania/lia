"""E24 (docs/avaliacao/E24.md §4): as três buscas novas, com o orçamento do E22 (300 execuções, prazo de 60 s por sistema).

  * BG (feixe sobre a gramática tipada): para cada um dos S esboços do seletor, feixe de largura W sobre o PROGRAMA INTEIRO
    (tokens do esboço impostos, buracos decodificados pelo gerador sob o autômato de tipos e escopo, ≤ MAXLEN tokens por
    buraco), com o contexto real de cada hipótese (não o guloso); executa os programas em ordem de escore do esboço +
    logprob conjunta. Não usa as listas F2/F4.
  * RR (reranker): os N_RR melhores programas do feixe estático sobre F4 (escore por buraco do gerador, como o S4) são
    reordenados pela logprob CONJUNTA do programa inteiro sob o gerador (teacher forcing, autômato), somada ao escore do
    esboço; executa nessa ordem. Auditoria (E24.md §0): o A1 (DIV-P) pontua peças estruturais, não expressões; por isso o
    reranker é o próprio gerador sobre o programa inteiro.
  * SC (self-consistency): K_SC amostras por esboço (temperatura 1) do gerador com o esboço imposto; cada candidato de F4
    recebe os votos das amostras (quantas puseram aquela expressão naquele buraco), com desempate pelo escore do gerador;
    o feixe estático combina os buracos e executa.
A referência só é lida em `correto` (e22_busca).
"""
import random

import torch

from . import e17_dsl as D
from . import e18_modelo as M
from . import e20_busca as S20
from . import e21_buracos as H
from . import e21_busca as B21
from . import e22_busca as B

VERSAO = "lia-e24-busca/1"
W_BG = 128
MAXLEN = 15
N_RR = 900
K_SC = 64
EPS_SC = 1e-3


@torch.no_grad()
def feixe_programa(modelo, t, ids, sk, W=W_BG, maxlen=MAXLEN):
    """-> [(tokens, logp dos buracos)] em ordem de logp. Tokens do esboço impostos (consumidos no mesmo autômato: um só filho
    por pai, sem cópia — Automato.copia não copia o vínculo setvar->def, E24.md §0)."""
    sig = S20.sig_de(t)
    kv, lg = M._prefixo(modelo, ids)
    pos = len(ids)
    vivos = [([], 0.0, D.Automato(*sig), 0, 0, [])]    # seq, lp, autômato, j no esboço, need, tokens do buraco atual
    fim = []
    primeiro = True
    while vivos:
        exp = []
        for b, (seq, lp, a, j, need, ht) in enumerate(vivos):
            if need == 0 and j < len(sk) and not sk[j].startswith("<"):
                if sk[j] in a.permitidos():
                    exp.append((lp, b, sk[j], True))
                continue
            if len(ht) >= maxlen:
                continue
            perm = [x for x in a.permitidos() if x not in S20._ESTRUT]
            if not perm:
                continue
            l = torch.log_softmax(lg[b, torch.tensor([D.IDX[x] for x in perm])], -1).tolist()
            exp += [(lp + l[k], b, x, False) for k, x in enumerate(perm)]
        exp.sort(key=lambda z: (-z[0], z[1], z[2]))
        novos, sel = [], []
        for lp, b, x, forc in exp:
            if len(novos) >= W:
                break
            seq, _, a, j, need, ht = vivos[b]
            if forc:
                a2 = a
                a2.consumir(x)
                j2, n2, ht2 = j + 1, 0, ht
            else:
                a2 = a.copia(); a2.consumir(x)
                n2 = (need or 1) + ((len(D.OPS[x][1]) - 1) if x in D.OPS else -1)
                j2, ht2 = (j + 1, []) if n2 == 0 else (j, ht + [x])
            s2 = seq + [x]
            if j2 == len(sk) and n2 == 0:
                if a2.terminado:
                    fim.append((lp, s2))
                continue
            if len(ids) + len(s2) >= M.CTX - 1 or len(s2) > D.LIM.max_tokens:
                continue
            novos.append((s2, lp, a2, j2, n2, ht2)); sel.append((b, x))
        if not novos:
            break
        bi = torch.tensor([b for b, _ in sel])
        if primeiro:
            kv = [(K_.expand(len(sel), -1, -1, -1).contiguous(), V_.expand(len(sel), -1, -1, -1).contiguous()) for K_, V_ in kv]
            primeiro = False
        else:
            kv = [(K_.index_select(0, bi), V_.index_select(0, bi)) for K_, V_ in kv]
        lg, kv = M._passo(modelo, kv, torch.tensor([M.dsl(x) for _, x in sel]), pos)
        pos += 1
        vivos = novos
    fim.sort(key=lambda z: -z[0])
    out, vis = [], set()
    for lp, s in fim:
        if tuple(s) not in vis:
            vis.add(tuple(s)); out.append((s, lp))
    return out


def bg(fl, ex, ordem, base, modelo, S=B.S_ESBOCOS, W=W_BG, semente=""):
    t = fl.t
    r = random.Random(B21.sem("e24-busca", t["id"], semente))
    orc = B.Orcamento(ex, max(B.ORCAMENTOS))
    esb = [ch for ch in ordem][:S]
    progs = []
    try:
        for ch in esb:
            from . import e20_tarefas as E
            for s, lp in feixe_programa(modelo, t, fl.ids, E.ESBOCOS[ch], W):
                progs.append((base[ch] + lp, r.random(), s))
            if orc.estourou or __import__("time").time() - orc.t0 > orc.prazo:
                orc.estourou = True
                raise B.Esgotado()
        progs.sort(key=lambda x: (-x[0], x[1]))
        for _, _, s in progs:
            if B.valido(fl, s):
                orc.executar(s)
    except (B.Aceito, B.Esgotado):
        pass
    res = B._resultado(t, orc, ordem, esb)
    res["n_programas"] = len(progs)
    return res


def _programas_estaticos(fl, pont, esb, base, modelo, r, N):
    """os N melhores programas do feixe estático (escore por buraco do gerador) sobre a lista "cands" do fluxo/vista"""
    progs = []
    for ch in esb:
        f = fl.de(ch)
        listas = [[(s, j) for j, s in enumerate(pont.escores("gen", modelo, ch, i))] for i in range(len(f["cands"]))]
        for s, comb in B._feixe(listas, B.FEIXE_PROG, r):
            toks = H.montar(f["sk"], [f["cands"][i][j] for i, j in enumerate(comb)])
            progs.append((base[ch] + s, ch, toks))
    progs.sort(key=lambda x: (-x[0], r.random()))
    return progs[:N]


def rr(fl, ex, pont, ordem, base, modelo, S=B.S_ESBOCOS, N=N_RR, semente=""):
    t = fl.t
    r = random.Random(B21.sem("e24-busca", t["id"], semente))
    orc = B.Orcamento(ex, max(B.ORCAMENTOS))
    esb = B._esbocos(fl, ordem, S, None)
    n = 0
    try:
        progs = [p for p in _programas_estaticos(fl, pont, esb, base, modelo, r, N) if B.valido(fl, p[2])]
        n = len(progs)
        lps = S20.logprobs_tokens(modelo, t, [{"tokens": p[2]} for p in progs]) if progs else []
        ordem_rr = sorted(range(len(progs)), key=lambda k: (-(base[progs[k][1]] + sum(lps[k])), k))
        for k in ordem_rr:
            orc.executar(progs[k][2])
    except (B.Aceito, B.Esgotado):
        pass
    res = B._resultado(t, orc, ordem, esb)
    res["n_programas"] = n
    return res


def sc(fl, ex, pont, ordem, base, modelo, S=B.S_ESBOCOS, k=K_SC, semente=""):
    t = fl.t
    r = random.Random(B21.sem("e24-busca", t["id"], semente))
    orc = B.Orcamento(ex, max(B.ORCAMENTOS))
    esb = B._esbocos(fl, ordem, S, None)
    ajuste = {}
    try:
        for ch in esb:
            f = fl.de(ch)
            g = torch.Generator().manual_seed(B21.sem("e24-sc", t["id"], ch, semente) % (2 ** 63))
            amostras = S20.preencher(modelo, t, fl.ids, f["sk"], k, 1.0, g)
            votos = [{} for _ in f["cands"]]
            for p in amostras:
                for i, e in enumerate(H.buracos(f["sk"], p)):
                    votos[i][tuple(e)] = votos[i].get(tuple(e), 0) + 1
            ajuste[ch] = []
            for i in range(len(f["cands"])):
                gs = pont.escores("gen", modelo, ch, i)
                ajuste[ch].append([votos[i].get(tuple(c), 0) + EPS_SC * gs[j] for j, c in enumerate(f["cands"][i])])
        B._fase_feixe(fl, orc, esb, ajuste, {ch: base[ch] for ch in esb}, r, "cands")
    except (B.Aceito, B.Esgotado):
        pass
    return B._resultado(t, orc, ordem, esb)

"""E25 (docs/avaliacao/E25.md §3): amostragem com rejeição verificada (RFT) e o controle SFT, SÓ no pool.

Por tarefa do pool, com o gerador G (semente s):
  * k = 64 programas amostrados (T = 1) com o esboço da referência imposto (permitido: o pool é dado de treino);
  * programa inteiro aceito se passa nos visíveis E é equivalente à referência em 300 entradas novas (semente própria do
    RFT, disjunta da avaliação) — o verificador não é o conjunto de exemplos que o modelo vê;
  * por buraco i: a expressão amostrada no buraco i, com a referência nos outros buracos, aceita pelo mesmo verificador
    (a "racionalização" do STaR: a referência dá o contexto, o modelo dá a peça).
Exemplos de treino do braço R: para cada buraco com alguma peça aceita, o programa = referência com o buraco i trocado
pela peça aceita MAIS FREQUENTE entre as amostras (empate: a primeira); mais cada programa inteiro aceito (no máximo 1 por
tarefa). Braço S (controle): para as MESMAS tarefas, a referência, repetida o mesmo número de vezes. Entrada = contrato
ouro (como no E18), sem feedback.
"""
import random

import torch

from . import e17_dsl as D
from . import e18_contrato as K
from . import e18_modelo as M
from . import e18_tarefas as T
from . import e20_busca as S20
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e21_busca as B21
from . import e22_fluxo as F22

VERSAO = "lia-e25-rft/1"
K_RFT = 64
N_VERIF = 300


def verificado(t, toks, tag):
    if len(toks) > D.LIM.max_tokens or not D.valido(toks, *B21.sig_de(t)) or not S20.passa_visiveis(t, toks):
        return False
    return T.equivalente(toks, t["tokens"], B21.sig_de(t), random.Random("e25-rft|%s|%s" % (t["id"], tag)), N_VERIF)


def amostrar(gen, t, k=K_RFT, semente=0):
    """-> {"id", "buracos": [{"aceitas": {expr: contagem}, "ref_amostrada"}], "programas": [toks aceitos], "distintos"}"""
    fl = F22.Fluxo(gen, t)
    ch = E.esboco_de_tokens(t["tokens"])
    f = fl.de(ch) if ch is not None else None
    if f is None:
        return {"id": t["id"], "buracos": [], "programas": [], "distintos": 0}
    sk, ref = f["sk"], H.buracos(f["sk"], t["tokens"])
    g = torch.Generator().manual_seed(B21.sem("e25-rft-amostra", t["id"], semente) % (2 ** 63))
    am = [p for p in S20.preencher(gen, t, fl.ids, sk, k, 1.0, g) if p]
    cont = {}
    for p in am:
        cont[tuple(p)] = cont.get(tuple(p), 0) + 1
    progs = [list(p) for p in cont if verificado(t, list(p), "p")]
    buracos = []
    for i in range(len(ref)):
        freq = {}
        for p, c in cont.items():
            try:
                e = tuple(H.buracos(sk, list(p))[i])
            except Exception:
                continue
            freq[e] = freq.get(e, 0) + c
        ok = {}
        for e, c in freq.items():
            if e == tuple(ref[i]) or verificado(t, H.montar(sk, ref[:i] + [list(e)] + ref[i + 1:]), "b%d" % i):
                ok[" ".join(e)] = c
        buracos.append({"aceitas": ok, "ref_amostrada": tuple(ref[i]) in freq, "distintas": len(freq)})
    return {"id": t["id"], "buracos": buracos, "programas": progs[:1], "distintos": len(cont)}


def alvos_r(t, a):
    """programas-alvo do braço R para a tarefa t a partir da amostragem a"""
    ch = E.esboco_de_tokens(t["tokens"])
    sk = E.ESBOCOS[ch]
    ref = H.buracos(sk, t["tokens"])
    out = []
    for i, b in enumerate(a["buracos"]):
        if not b["aceitas"]:
            continue
        melhor = max(b["aceitas"].items(), key=lambda kv: kv[1])[0]     # max estável: empate -> a primeira inserida
        out.append(H.montar(sk, ref[:i] + [melhor.split()] + ref[i + 1:]))
    out += [p for p in a["programas"]]
    return out


def exemplos(pares, semente, p_sem_ped=0.15, p_sem_ex=0.1):
    """pares [(tarefa, alvo)] -> [(ids, alvo)] com o contrato ouro da tarefa (mesmo sorteio de pedido/exemplos do E18)"""
    r = random.Random(semente)
    out = []
    for t, alvo in pares:
        c = K.contrato_ouro(t)
        sp = r.random() < p_sem_ped
        se = (not sp) and r.random() < p_sem_ex
        out.append((M.codificar(c, t, None, sp, se), list(alvo)))
    return out


def rendimento(amostras):
    """fração de buracos com alguma peça aceita e de tarefas com programa inteiro aceito"""
    nb = sum(len(a["buracos"]) for a in amostras)
    ok = sum(1 for a in amostras for b in a["buracos"] if b["aceitas"])
    return {"buracos": nb, "buracos_aceitos": ok, "frac_buracos": round(ok / max(1, nb), 4),
            "tarefas": len(amostras), "programas_aceitos": sum(1 for a in amostras if a["programas"])}

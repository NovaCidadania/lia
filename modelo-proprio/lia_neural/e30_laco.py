"""E30 fase 2 (docs/avaliacao/E30.md §4): cabeça "laço2" da ordenação de esboços.

Classificador do mesmo tipo do e20_pecas.Pecas (mesma entrada: contrato do parser + assinatura + exemplos; mesmo
codificador; d 128, 2 camadas), com UMA cabeça: laço2 ∈ {-, seq, anin}. Treinado só em tarefas de TREINO (currículo 2.0
de segundo laço + tarefas de um laço do replay), nunca em dev/holdout. Na busca, o escore estrutural de um esboço passa a ser
  score_estrutural(lp_divp, chave) + log p(laço2 da chave)
As cabeças antigas (divp do E21) não mudam; para um esboço de um laço o termo novo é log p("-").
"""
import math, random, time

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e20_pecas as P
from . import e20_tarefas as E
from . import e30_tarefas as X

VERSAO = "lia-e30-laco/1"
CLASSES = ["-", "seq", "anin"]


class Laco(P.Pecas):
    def __init__(self, d=128, camadas=2, cabecas=4):
        super().__init__(d, camadas, cabecas)
        self.saidas = nn.ModuleDict({"laco": nn.Linear(d, len(CLASSES))})


def rotulo(t):
    """laço2 a partir do esboço da referência (só tarefas de treino); None se fora da gramática de esboços"""
    ch = E.esboco_de_tokens(t["tokens"])
    return None if ch is None else X.laco_de_chave(ch)


def treinar(tarefas, semente, epocas=6, lote=64, p_sem_ex=0.15, log=print):
    torch.manual_seed(semente); r = random.Random(semente)
    dados = [(t, CLASSES.index(y)) for t in tarefas for y in [rotulo(t)] if y is not None]
    m = Laco(); opt = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=0.01)
    passos_tot = epocas * math.ceil(len(dados) / lote)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=passos_tot)
    t0 = time.time(); passos = 0
    for ep in range(epocas):
        r.shuffle(dados); tot = 0.0
        m.train()
        for i in range(0, len(dados), lote):
            b = dados[i:i + lote]
            x, pad = P._lote([P.entrada(t, r.random() < p_sem_ex) for t, _ in b])
            perda = F.nll_loss(m(x, pad)["laco"], torch.tensor([y for _, y in b]))
            opt.zero_grad(); perda.backward(); opt.step(); sch.step(); passos += 1; tot += float(perda) * len(b)
        log("época %d perda %.4f %.0fs" % (ep + 1, tot / len(dados), time.time() - t0))
    m.eval()
    cont = {c: sum(1 for _, y in dados if y == i) for i, c in enumerate(CLASSES)}
    return m, {"exemplos": len(dados), "por_classe": cont, "passos": passos, "segundos": round(time.time() - t0, 1)}


@torch.no_grad()
def logp_laco(m, t):
    x, pad = P._lote([P.entrada(t, False)])
    return [float(v) for v in m(x, pad)["laco"][0]]


def ordem_esbocos(t, divp, laco, r):
    """como e22_busca.ordem_esbocos("pecas", divp) com o termo do laço2 somado; esboços = os instalados (um e dois laços)"""
    lp = P.logp_pecas(divp, t, False)
    ll = logp_laco(laco, t)
    se = {ch: P.score_estrutural(lp, ch) + ll[CLASSES.index(X.laco_de_chave(ch))] for ch in E.ESBOCOS}
    return sorted(E.ESBOCOS, key=lambda ch: (-se[ch], r.random())), se


def salvar(m, caminho, meta):
    torch.save({"versao": VERSAO, "pesos": m.state_dict(), "meta": meta}, caminho)


def carregar(caminho):
    d = torch.load(caminho, weights_only=False)
    m = Laco(); m.load_state_dict(d["pesos"]); m.eval()
    return m

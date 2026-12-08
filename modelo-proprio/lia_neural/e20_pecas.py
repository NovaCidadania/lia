"""E20: pontuação POR PEÇA estrutural (fatorada) — P (neural, treinado só no treino) e D (Naive Bayes, determinístico).

Peças estruturais de um esboço: corpo ∈ {acum, mapa, conta}; guarda, pos_if, pre_var ∈ {sim, não}. Cada peça é uma decisão
INDEPENDENTE condicionada ao contrato (texto ligado + assinatura + exemplos), sem ver as outras peças — a hipótese é que a
fatoração impede o atalho "programa inteiro parecido com o de treino" que o E19 mediu.

Crédito por execução (E20.md §3): o rótulo de uma peça é a sua presença na referência; para guarda e pos_if o rótulo só é
aceito se remover a peça (mutantes if_entao/if_senao) muda a saída em algum exemplo PÚBLICO da tarefa de treino; corpo e
pre_var não têm remoção válida por tipo (o crédito vem da construção). Só exemplos de treino são usados.

Pontuação de um candidato = Σ log p(peça do esboço) + Σ logprob do gerador E18 nos tokens dos BURACOS (peças de expressão,
condicionadas ao esboço já fixado). D usa o mesmo termo de expressões; muda só o pontuador estrutural.
"""
import json, math, random, time
from collections import Counter, defaultdict

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e17_modelo as M17
from . import e18_contrato as K
from . import e18_modelo as M
from . import e18_tarefas as T
from . import e20_tarefas as E
from . import e17_dsl as D

CABECAS = {"corpo": list(E.CORPOS), "guarda": [False, True], "pos_if": [False, True], "pre_var": [False, True]}


def entrada(t, sem_exemplos=False):
    ids = M.codificar(K.contrato_de(t, "parser"), t, None, False, sem_exemplos)
    return ids[:-1]          # sem o marcador <prog>


def rotulos_verificados(t):
    """-> dict de rótulos das peças ou None se a referência não pertence à gramática de esboços / crédito não verificado"""
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        return None
    corpo, mods = ch
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    vis = [e[0] for e in t["exemplos"]]
    ref = [T.saida(ast, a) for a in vis]
    # crédito por execução das peças condicionais: alguma remoção do `if` correspondente muda a saída nos públicos
    for tipo, mu in T.mutantes(ast):
        if tipo in ("if_entao", "if_senao"):
            if [T.saida(mu, a) for a in vis] == ref:
                return None
    return E.pecas_de(corpo, mods)


class Pecas(nn.Module):
    def __init__(self, d=128, camadas=2, cabecas=4):
        super().__init__()
        self.emb = nn.Embedding(M17.V, d); self.pos = nn.Embedding(M17.CTX, d)
        enc = nn.TransformerEncoderLayer(d, cabecas, 2 * d, 0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(enc, camadas, enable_nested_tensor=False)
        self.ln = nn.LayerNorm(d)
        self.saidas = nn.ModuleDict({k: nn.Linear(d, len(v)) for k, v in CABECAS.items()})

    def forward(self, x, pad):
        h = self.emb(x) + self.pos(torch.arange(x.shape[1])[None])
        h = self.enc(h, src_key_padding_mask=pad)
        m = (~pad).float()[..., None]
        h = self.ln((h * m).sum(1) / m.sum(1).clamp(min=1))
        return {k: torch.log_softmax(s(h), -1) for k, s in self.saidas.items()}


def _lote(seqs):
    T_ = max(len(s) for s in seqs)
    x = torch.zeros((len(seqs), T_), dtype=torch.long); pad = torch.ones((len(seqs), T_), dtype=torch.bool)
    for i, s in enumerate(seqs):
        x[i, :len(s)] = torch.tensor(s); pad[i, :len(s)] = False
    return x, pad


def treinar(tarefas, semente, epocas=6, lote=64, p_sem_ex=0.15, log=print):
    torch.manual_seed(semente); r = random.Random(semente)
    dados = []
    for t in tarefas:
        y = rotulos_verificados(t)
        if y:
            dados.append((t, {k: CABECAS[k].index(v) for k, v in y.items()}))
    m = Pecas(); opt = torch.optim.AdamW(m.parameters(), 1e-3, weight_decay=0.01)
    passos_tot = epocas * math.ceil(len(dados) / lote); sch = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=passos_tot)
    t0 = time.time(); passos = 0
    for ep in range(epocas):
        r.shuffle(dados); tot = 0.0
        m.train()
        for i in range(0, len(dados), lote):
            b = dados[i:i + lote]
            x, pad = _lote([entrada(t, r.random() < p_sem_ex) for t, _ in b])
            out = m(x, pad)
            perda = sum(F.nll_loss(out[k], torch.tensor([y[k] for _, y in b])) for k in CABECAS)
            opt.zero_grad(); perda.backward(); opt.step(); sch.step(); passos += 1; tot += float(perda) * len(b)
        log("época %d perda %.4f %.0fs" % (ep + 1, tot / len(dados), time.time() - t0))
    m.eval()
    return m, {"exemplos": len(dados), "tarefas": len(tarefas), "passos": passos, "segundos": round(time.time() - t0, 1)}


@torch.no_grad()
def logp_pecas(m, t, sem_exemplos=False):
    x, pad = _lote([entrada(t, sem_exemplos)])
    out = m(x, pad)
    return {k: [float(v) for v in out[k][0]] for k in CABECAS}


class NB:
    """Naive Bayes multinomial por peça sobre os mesmos ids de entrada (texto ligado + assinatura + exemplos); Laplace 1"""

    def __init__(self, tarefas):
        self.c = {k: defaultdict(Counter) for k in CABECAS}
        self.n = {k: Counter() for k in CABECAS}
        self.tot = {k: Counter() for k in CABECAS}
        self.V = M17.V
        for t in tarefas:
            y = rotulos_verificados(t)
            if not y:
                continue
            ids = entrada(t)
            for k, v in y.items():
                self.n[k][v] += 1
                self.c[k][v].update(ids)
                self.tot[k][v] += len(ids)

    def logp(self, t, sem_exemplos=False):
        ids = entrada(t, sem_exemplos)
        out = {}
        for k, vals in CABECAS.items():
            N = sum(self.n[k].values())
            s = [math.log((self.n[k][v] + 1) / (N + len(vals))) + sum(math.log((self.c[k][v][i] + 1) / (self.tot[k][v] + self.V)) for i in ids)
                 for v in vals]
            z = max(s); lse = z + math.log(sum(math.exp(x - z) for x in s))
            out[k] = [x - lse for x in s]
        return out


def score_estrutural(lp, esboco):
    corpo, mods = esboco
    y = E.pecas_de(corpo, mods)
    return sum(lp[k][CABECAS[k].index(v)] for k, v in y.items())

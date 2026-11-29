"""E4: gerador de código próprio (pesos aleatórios no início; nada de terceiros).
Decoder-only com PREFIXO (prefix-LM): atenção bidirecional dentro do prefixo (pedido+código de entrada), causal na saída. No pré-treino
o prefixo é vazio (modelo de linguagem causal puro). Mecanismo de CÓPIA (pointer-generator): a distribuição do próximo token é
    p = g · p_vocab + (1 − g) · Σ_j atenção_cópia(i, j) · [x_j = token]
com g = sigmoid(w·h). Copiar identificadores e linhas do contexto não precisa ser memorizado no vocabulário.
Cache de K/V para gerar token a token sem recomputar o contexto."""
import math

import torch
import torch.nn as nn
import torch.nn.functional as F

ESPECIAIS = ["<pad>", "<arquivo>", "<pedido>", "<codigo>", "<saida>", "<fim>", "<nao_sei>", "<lang:py>"]
CONFIGS = {"xs": dict(d=128, camadas=4, cabecas=4), "s": dict(d=256, camadas=6, cabecas=4), "m": dict(d=384, camadas=8, cabecas=6)}
FORMATO = "lia-gerador-checkpoint/1"
VERSAO = "lia-gerador/1"


def esp(n_texto, nome):
    return n_texto + ESPECIAIS.index(nome)


class Bloco(nn.Module):
    def __init__(self, d, h, ff, p):
        super().__init__()
        self.h = h
        self.ln1, self.ln2 = nn.LayerNorm(d), nn.LayerNorm(d)
        self.qkv, self.proj = nn.Linear(d, 3 * d), nn.Linear(d, d)
        self.mlp = nn.Sequential(nn.Linear(d, ff * d), nn.GELU(), nn.Linear(ff * d, d))
        self.drop = nn.Dropout(p); self.p = p

    def forward(self, x, mask, cache=None):
        b, t, d = x.shape
        q, k, v = self.qkv(self.ln1(x)).view(b, t, 3, self.h, d // self.h).permute(2, 0, 3, 1, 4)
        if cache is not None:
            if "k" in cache:
                k = torch.cat([cache["k"], k], 2); v = torch.cat([cache["v"], v], 2)
            cache["k"], cache["v"] = k, v
        a = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, dropout_p=self.p if self.training else 0.0)
        x = x + self.drop(self.proj(a.transpose(1, 2).reshape(b, t, d)))
        return x + self.drop(self.mlp(self.ln2(x)))


class Gerador(nn.Module):
    def __init__(self, config):
        super().__init__()
        c = dict(ff=4, dropout=0.1, copia=True, contexto=512); c.update(config)
        self.config = c
        d = c["d"]
        self.tok, self.pos = nn.Embedding(c["vocab"], d), nn.Embedding(c["contexto"], d)
        self.blocos = nn.ModuleList(Bloco(d, c["cabecas"], c["ff"], c["dropout"]) for _ in range(c["camadas"]))
        self.ln = nn.LayerNorm(d)
        if c["copia"]:
            self.cq, self.ck, self.cg = nn.Linear(d, d), nn.Linear(d, d), nn.Linear(d, 1)
        self.apply(self._init)
        for b in self.blocos:      # projeções residuais com escala 1/sqrt(2L) (estabilidade em profundidade)
            nn.init.normal_(b.proj.weight, std=0.02 / math.sqrt(2 * c["camadas"])); nn.init.normal_(b.mlp[2].weight, std=0.02 / math.sqrt(2 * c["camadas"]))

    @staticmethod
    def _init(m):
        if isinstance(m, (nn.Linear, nn.Embedding)):
            nn.init.normal_(m.weight, std=0.02)
            if getattr(m, "bias", None) is not None:
                nn.init.zeros_(m.bias)

    def n_parametros(self):
        return sum(p.numel() for p in self.parameters())

    @staticmethod
    def mascara(t, prefixo, desloc=0, total=None):
        """[B,1,t,total] booleana (True = pode olhar). Posição absoluta i = desloc + linha. Causal, exceto dentro do prefixo (bidirecional)."""
        total = total or (desloc + t)
        i = torch.arange(desloc, desloc + t)[:, None]; j = torch.arange(total)[None]
        m = (j <= i)[None]
        if prefixo is not None:
            pf = prefixo[:, None, None]
            m = m | ((j[None] < pf) & (i[None] < pf))
        return m[:, None]

    def _oculto(self, x, prefixo=None, caches=None, desloc=0):
        b, t = x.shape
        h = self.tok(x) + self.pos(torch.arange(desloc, desloc + t)[None])
        mask = self.mascara(t, prefixo, desloc)
        for i, bl in enumerate(self.blocos):
            h = bl(h, mask, None if caches is None else caches[i])
        return self.ln(h)

    def perda(self, x, y, prefixo=None, peso=None):
        """x, y: [B,T] (y = x deslocado). peso [B,T] (0 = não conta, ex.: o prefixo na E4). -> (perda média em nats/token, info)"""
        h = self._oculto(x, prefixo)
        lp = F.log_softmax(h @ self.tok.weight.T, -1).gather(-1, y[..., None]).squeeze(-1)
        info = {}
        if self.config["copia"]:
            t = x.shape[1]
            s = (self.cq(h) @ self.ck(h).transpose(1, 2)) / math.sqrt(h.shape[-1])
            s = s.masked_fill(~self.mascara(t, prefixo)[:, 0], float("-inf"))
            a = torch.softmax(s, -1)
            massa = (a * (x[:, None, :] == y[:, :, None])).sum(-1)
            z = self.cg(h).squeeze(-1)
            lp = torch.logaddexp(F.logsigmoid(z) + lp, F.logsigmoid(-z) + torch.log(massa + 1e-12))
            info["g_medio"] = float(torch.sigmoid(z).mean())
        nll = -lp
        if peso is None:
            return nll.mean(), info, nll
        return (nll * peso).sum() / peso.sum().clamp(min=1), info, nll

    @torch.no_grad()
    def gerar(self, ids, max_novos, parar=(), temperatura=0.0, top_k=0, prefixo_bidirecional=False, gerador_rng=None):
        """ids: lista do contexto. Guloso (temperatura 0) ou amostragem (top-k opcional). Com cópia, a distribuição final mistura
        vocabulário e cópia de qualquer token já visto (contexto + gerados). Usa cache de K/V: cada passo processa só o token novo."""
        self.eval()
        ctx = self.config["contexto"]
        ids = list(ids[-ctx:])
        caches = [dict() for _ in self.blocos]
        pf = torch.tensor([len(ids)]) if prefixo_bidirecional else None
        h = self._oculto(torch.tensor([ids]), pf, caches)[0]          # [T,d]
        chaves = self.ck(h) if self.config["copia"] else None
        src, out, u = list(ids), [], h[-1]
        for _ in range(max_novos):
            p = torch.softmax(u @ self.tok.weight.T, -1)
            if self.config["copia"]:
                a = torch.softmax(chaves @ self.cq(u) / math.sqrt(u.shape[-1]), -1)
                g = torch.sigmoid(self.cg(u))[0]
                p = g * p + (1 - g) * torch.zeros_like(p).index_add_(0, torch.tensor(src), a)
            if temperatura and temperatura > 0:
                lg = torch.log(p + 1e-12) / temperatura
                if top_k:
                    v, _ = lg.topk(top_k); lg[lg < v[-1]] = float("-inf")
                t = int(torch.multinomial(torch.softmax(lg, -1), 1, generator=gerador_rng))
            else:
                t = int(p.argmax())
            out.append(t)
            if t in parar or len(src) >= ctx:
                break
            src.append(t)
            u = self._oculto(torch.tensor([[t]]), None, caches, desloc=len(src) - 1)[0, -1]
            if self.config["copia"]:
                chaves = torch.cat([chaves, self.ck(u)[None]], 0)
        return out

    @torch.no_grad()
    def gerar_lote(self, ids, temperaturas, max_novos, parar=(), top_k=0, gerador_rng=None, prefixo_bidirecional=True):
        """várias continuações do MESMO contexto em paralelo (uma linha por temperatura; 0 = guloso). O contexto é processado uma vez e o
        cache é replicado. -> lista de (tokens, soma do log-prob, n_tokens). Linhas que já pararam continuam no lote, mas são ignoradas."""
        self.eval()
        ctx = self.config["contexto"]; ids = list(ids[-ctx:]); B = len(temperaturas)
        caches = [dict() for _ in self.blocos]
        pf = torch.tensor([len(ids)]) if prefixo_bidirecional else None
        h = self._oculto(torch.tensor([ids]), pf, caches)[0]
        for c in caches:
            c["k"], c["v"] = c["k"].expand(B, -1, -1, -1).contiguous(), c["v"].expand(B, -1, -1, -1).contiguous()
        copia = self.config["copia"]
        chaves = self.ck(h)[None].expand(B, -1, -1) if copia else None
        src = torch.tensor([ids]).expand(B, -1)
        u = h[-1][None].expand(B, -1)
        temps = torch.tensor([float(t) for t in temperaturas])
        outs = [[] for _ in range(B)]; lp = [0.0] * B; vivo = [True] * B
        for passo in range(max_novos):
            p = torch.softmax(u @ self.tok.weight.T, -1)
            if copia:
                a = torch.softmax((chaves @ self.cq(u)[:, :, None]).squeeze(-1) / math.sqrt(u.shape[-1]), -1)
                g = torch.sigmoid(self.cg(u))
                p = g * p + (1 - g) * torch.zeros_like(p).scatter_add_(1, src, a)
            lg = torch.log(p + 1e-12)
            esc = lg.argmax(-1)
            amostra = temps > 0
            if amostra.any():
                l2 = lg[amostra] / temps[amostra][:, None]
                if top_k:
                    v, _ = l2.topk(top_k, -1); l2 = l2.masked_fill(l2 < v[:, -1:], float("-inf"))
                esc[amostra] = torch.multinomial(torch.softmax(l2, -1), 1, generator=gerador_rng).squeeze(-1)
            for b in range(B):
                if vivo[b]:
                    t = int(esc[b]); outs[b].append(t); lp[b] += float(lg[b, t])
                    if t in parar:
                        vivo[b] = False
            if not any(vivo) or src.shape[1] + 1 >= ctx:
                break
            src = torch.cat([src, esc[:, None]], 1)
            u = self._oculto(esc[:, None], None, caches, desloc=src.shape[1] - 1)[:, -1]
            if copia:
                chaves = torch.cat([chaves, self.ck(u)[:, None]], 1)
        return [(o, l, len(o)) for o, l in zip(outs, lp)]

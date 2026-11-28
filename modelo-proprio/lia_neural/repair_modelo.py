"""V2: Transformer codificador de bytes, do zero (pesos aleatórios), que PONTUA trocas atômicas do arquivo.
Entrada: [CLS] pedido [SEP] código. Candidato = (posição do token no código, token antigo, token novo). Sem texto livre na saída."""
import hashlib

import torch
import torch.nn as nn

from . import repair_dados as RD

PAD, CLS, SEP, VOCAB = 256, 257, 258, 259
FORMATO = "lia-repair-checkpoint/1"
VERSAO = "lia-repair/2"
CONFIG_PADRAO = {"vocab": VOCAB, "contexto": 640, "d": 160, "camadas": 5, "cabecas": 5, "ff": 4, "dropout": 0.1, "ntok": len(RD.TOKS) + 1}


def identidade():
    return hashlib.sha256(("lia-repair-tokenizer/1;bytes+CLS,SEP,PAD;vocab=259;trocas=%s" % ",".join(RD.TOKS)).encode()).hexdigest()


def codificar(pedido, codigo, cands, contexto=640, bpe=None):
    """-> (ids, [(pos_ini, pos_fim)], [(tok_antigo, tok_novo)]) ou None se não cabe no contexto (nunca trunca em silêncio).
    Com `bpe`, a entrada é tokenizada em unidades de código/português (byte fallback) e os candidatos apontam para o 1º/último token do pré-token."""
    if bpe is not None:
        nv = bpe.n_vocab
        pi, _ = bpe.codificar(pedido); ci, off = bpe.codificar(codigo)
        cab = [nv] + pi + [nv + 1]
        if len(cab) + len(ci) > contexto:
            return None
        faixa = {}
        for i, o in enumerate(off):
            a, _ = faixa.get(o, (i, i)); faixa[o] = (a, i)
        pos = []
        for c in cands:
            f = faixa.get((c["c0"], c["c1"]))
            if f is None:
                return None
            pos.append((len(cab) + f[0], len(cab) + f[1]))
        return cab + ci, pos, [(RD.tokid(c["antigo"]), RD.tokid(c["novo"])) for c in cands]
    cab = [CLS] + list(pedido.encode()) + [SEP]
    ids = cab + list(codigo.encode())
    if len(ids) > contexto:
        return None
    pos = [(len(cab) + c["ini"], len(cab) + c["fim"] - 1) for c in cands]
    toks = [(RD.tokid(c["antigo"]), RD.tokid(c["novo"])) for c in cands]
    return ids, pos, toks


class Localizador(nn.Module):
    def __init__(self, config=None):
        super().__init__()
        c = dict(CONFIG_PADRAO); c.update(config or {})
        self.config = c
        d = c["d"]
        self.tok, self.pos = nn.Embedding(c["vocab"], d, padding_idx=c.get("pad", PAD)), nn.Embedding(c["contexto"], d)
        cam = nn.TransformerEncoderLayer(d, c["cabecas"], c["ff"] * d, c["dropout"], activation="gelu", batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(cam, c["camadas"], enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.troca = nn.Embedding(c["ntok"], d)
        self.cabeca = nn.Sequential(nn.Linear(4 * d, 2 * d), nn.GELU(), nn.Linear(2 * d, 1))
        if c.get("nulo"):   # E2b: classe "nenhuma troca resolve" (a resposta certa é abster-se), pontuada a partir do [CLS]
            self.nulo = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, 1))
        self.apply(self._init)

    @staticmethod
    def _init(m):
        if isinstance(m, (nn.Linear, nn.Embedding)):
            nn.init.normal_(m.weight, std=0.02)
            if getattr(m, "bias", None) is not None:
                nn.init.zeros_(m.bias)

    def forward(self, ids, lens, pos, toks, mask):
        """ids [B,T]; pos [B,C,2]; toks [B,C,2]; mask [B,C] -> scores [B,C] (inválidos = -1e9)."""
        b, t = ids.shape
        x = self.tok(ids) + self.pos(torch.arange(t, device=ids.device)[None])
        pad = torch.arange(t, device=ids.device)[None] >= lens[:, None]
        h = self.norm(self.enc(x, src_key_padding_mask=pad))
        g = lambda p: torch.gather(h, 1, p[..., None].expand(-1, -1, h.shape[-1]))  # noqa: E731
        z = torch.cat([g(pos[..., 0]), g(pos[..., 1]), self.troca(toks[..., 0]), self.troca(toks[..., 1])], -1)
        s = self.cabeca(z).squeeze(-1).masked_fill(~mask, -1e9)
        if self.config.get("nulo"):            # posição 0 = "não sei"; candidatas deslocadas de +1
            s = torch.cat([self.nulo(h[:, 0]), s], 1)
        return s

    def n_parametros(self):
        return sum(p.numel() for p in self.parameters())

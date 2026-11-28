"""E4 (preparação): mede, NESTA máquina, o custo de treinar e executar geradores de código de tamanhos diferentes.
Não treina nada útil: pesos aleatórios, lotes sintéticos. Mede passo de treino (fwd+bwd+AdamW), pico de memória e velocidade de geração.
Arquitetura medida = decoder-only com prefixo (pedido+código de entrada -> código de saída), pre-norm, a candidata principal do E4.
Uso: python -m lia_neural.bench_capacidade --saida bench.json [--threads 8]"""
import argparse, json, resource, time

import torch
import torch.nn as nn

CONFIGS = [  # (nome, d, camadas, cabeças)
    ("xs", 128, 4, 4), ("s", 256, 6, 4), ("m", 384, 8, 6), ("l", 512, 8, 8), ("xl", 640, 10, 10), ("xxl", 768, 12, 12)]


class Decoder(nn.Module):
    def __init__(self, vocab, d, camadas, cabecas, ctx):
        super().__init__()
        self.tok, self.pos = nn.Embedding(vocab, d), nn.Embedding(ctx, d)
        cam = nn.TransformerEncoderLayer(d, cabecas, 4 * d, 0.1, activation="gelu", batch_first=True, norm_first=True)
        self.blocos = nn.TransformerEncoder(cam, camadas, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.saida = nn.Linear(d, vocab, bias=False)
        self.saida.weight = self.tok.weight            # pesos amarrados

    def forward(self, x):
        t = x.shape[1]
        m = torch.triu(torch.full((t, t), float("-inf")), 1)
        h = self.blocos(self.tok(x) + self.pos(torch.arange(t)[None]), mask=m, is_causal=True)
        return self.saida(self.norm(h))


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def medir(nome, d, cam, cab, vocab, ctx, lote, passos=4):
    torch.manual_seed(0)
    m = Decoder(vocab, d, cam, cab, ctx)
    n = sum(p.numel() for p in m.parameters())
    opt = torch.optim.AdamW(m.parameters(), lr=1e-4)
    x = torch.randint(0, vocab, (lote, ctx))
    m.train(); ts = []
    for i in range(passos + 1):
        t0 = time.time()
        lg = m(x[:, :-1])
        perda = nn.functional.cross_entropy(lg.reshape(-1, vocab), x[:, 1:].reshape(-1))
        opt.zero_grad(); perda.backward(); opt.step()
        if i:
            ts.append(time.time() - t0)
    passo = sorted(ts)[len(ts) // 2]
    # geração gulosa SEM cache de KV (pior caso): 64 tokens após um prefixo de 256
    m.eval(); seq = torch.randint(0, vocab, (1, 256)); t0 = time.time()
    with torch.no_grad():
        for _ in range(64):
            seq = torch.cat([seq, m(seq[:, -ctx:])[:, -1:].argmax(-1)], 1)
    ger = 64 / (time.time() - t0)
    tok_passo = lote * (ctx - 1)
    return {"nome": nome, "d": d, "camadas": cam, "cabecas": cab, "parametros": n, "seg_por_passo": round(passo, 3), "tokens_por_passo": tok_passo,
            "tokens_treino_por_hora": int(3600 / passo * tok_passo), "tokens_gerados_por_seg_sem_cache": round(ger, 1), "rss_pico_mb": round(rss_mb())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", required=True); ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--vocab", type=int, default=4096); ap.add_argument("--ctx", type=int, default=768); ap.add_argument("--lote", type=int, default=8)
    ap.add_argument("--so", nargs="*")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    res = []
    for c in CONFIGS:
        if a.so and c[0] not in a.so:
            continue
        r = medir(*c, a.vocab, a.ctx, a.lote); r.update(vocab=a.vocab, ctx=a.ctx, lote=a.lote, threads=a.threads)
        print(json.dumps(r), flush=True); res.append(r)
        json.dump(res, open(a.saida, "w"), indent=1)


if __name__ == "__main__":
    main()

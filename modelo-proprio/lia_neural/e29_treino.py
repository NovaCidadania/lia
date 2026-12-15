"""E29 (docs/avaliacao/E29.md §3): continuação do treino com perda CE (CE-trio) ou CE + λ·ranking (Rank-trio).

Cópia de e26_treino.continuar (lote 32, AdamW wd 0,01, lr 3e-4, aquecimento 100, cosseno até 5 % pelo passo, recorte 1,0,
2 threads, lotes por comprimento embaralhados por época, validação a cada 250 passos só para registro, checkpoint do fim)
com duas mudanças:
  * `rank` (opcional): itens de e29_rotulos.itens_rank. Em cada passo, além do MESMO lote de CE (mesma ordem, sorteio de
    lotes com o mesmo gerador aleatório do braço CE), sorteia BUR_PASSO buracos com um gerador aleatório separado e soma
    λ · perda listwise: −log( Σ_pos exp(s) / Σ_(pos ∪ neg) exp(s) ), com s = Σ logprob dos tokens da peça dado o contrato
    da inferência e o prefixo guloso, com a MÁSCARA do autômato da DSL (log_softmax só sobre os tokens permitidos), sem
    normalizar pelo comprimento: é o mesmo escore que ordena a busca (e22_busca.logp_gen; conferido no teste).
    Gradiente acumulado buraco a buraco (memória).
  * a trava interna de memória do E26 (2 000 MB) sai: o limite é o do cgroup (e29_limite, 3 000 MB); o RSS segue no log.
O sorteio do dropout difere entre os braços (a perda de ranking consome números aleatórios do torch); registrado.
"""
import hashlib, json, math, os, random, time

import torch
import torch.nn.functional as Fn

from . import e17_dsl as D
from . import e17_modelo as M17
from . import e18_modelo as M
from . import e29_rotulos as R

VERSAO = "lia-e29-treino/1"
LR, WARMUP, LOTE, AVAL_CADA = 3e-4, 100, 32, 250
LAMBDA, BUR_PASSO = 1.0, 4


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def escores(m, ids, pre, cands, sig=None):
    """s(c) = Σ_k log p(c_k | ids, pre, c_<k), com gradiente; com sig, renormalizado sobre os tokens que o autômato permite
    (como logp_gen). -> tensor [len(cands)]"""
    P = len(ids)
    seqs = [ids + [M17.dsl(x) for x in pre + c] for c in cands]
    T = max(len(s) for s in seqs)
    B = len(seqs)
    x = torch.zeros((B, T), dtype=torch.long); pad = torch.ones((B, T), dtype=torch.bool)
    for b, s in enumerate(seqs):
        x[b, :len(s)] = torch.tensor(s); pad[b, :len(s)] = False
    lg = m(x, torch.full((B,), P, dtype=torch.long), pad)
    a = P - 1 + len(pre)
    if sig is None:
        lp = Fn.log_softmax(lg, -1)
        out = []
        for b, c in enumerate(cands):
            y = torch.tensor([D.IDX[t] for t in c])
            out.append(lp[b, a:a + len(c)].gather(1, y[:, None]).sum())
        return torch.stack(out)
    a0 = D.Automato(*sig)
    for tok in pre:
        a0.consumir(tok)
    auts, perms = {(): a0}, {}
    out = []
    for b, c in enumerate(cands):
        termos = []
        for j in range(len(c)):
            pk = tuple(c[:j])
            if pk not in auts:
                a2 = auts[pk[:-1]].copia(); a2.consumir(pk[-1]); auts[pk] = a2
            if pk not in perms:
                pm = auts[pk].permitidos()
                perms[pk] = (pm, torch.tensor([D.IDX[p] for p in pm]))
            pm, idx = perms[pk]
            termos.append(Fn.log_softmax(lg[b, a + j, idx], -1)[pm.index(c[j])])
        out.append(torch.stack(termos).sum())
    return torch.stack(out)


def perda_rank(m, item):
    ids, pre, pos, neg, _d, sig = item
    s = escores(m, ids, pre, pos + neg, sig)
    return -(torch.logsumexp(s[:len(pos)], 0) - torch.logsumexp(s, 0))


@torch.no_grad()
def val_rank(m, itens):
    """média da perda de ranking e fração de buracos com uma positiva no topo (registro)"""
    if not itens:
        return None
    sl = top = 0.0
    for it in itens:
        s = escores(m, it[0], it[1], it[2] + it[3], it[5])
        sl += float(-(torch.logsumexp(s[:len(it[2])], 0) - torch.logsumexp(s, 0)))
        top += float(int(s.argmax()) < len(it[2]))
    return {"perda": round(sl / len(itens), 4), "top1": round(top / len(itens), 4)}


def continuar(saida, inicial, ex_tr, vals, *, semente, passos, threads=2, log=print, rank=None, rank_val=None,
              lam=LAMBDA, bur=BUR_PASSO):
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    m = M.carregar(inicial)
    m.train()
    opt = torch.optim.AdamW(m.parameters(), lr=LR, weight_decay=0.01)
    r = random.Random(semente)
    rr = random.Random("e29-rank|%d" % semente)
    os.makedirs(saida, exist_ok=True)

    @torch.no_grad()
    def val():
        m.eval(); out = {}
        for nome, ex in vals.items():
            s = n = 0.0
            for i in range(0, len(ex), 64):
                b = ex[i:i + 64]
                s += float(M17.perda(m, b)) * len(b); n += len(b)
            out[nome] = round(s / max(1, n), 4)
        if rank_val:
            out["rank_val"] = val_rank(m, rank_val)
        m.train()
        return out
    hist = [{"passo": 0, "val": val(), "seg": 0.0}]
    log(json.dumps(hist[-1]))
    ordem = sorted(range(len(ex_tr)), key=lambda i: len(ex_tr[i][0]) + len(ex_tr[i][1]))
    lotes = [ordem[i:i + LOTE] for i in range(0, len(ordem), LOTE)]
    fila, passo, t0, motivo = [], 0, time.time(), "passos"
    soma_r = n_r = 0.0
    while passo < passos:
        dec = time.time() - t0
        if not fila:
            fila = list(range(len(lotes))); r.shuffle(fila)
        f = min(1.0, (passo + 1) / WARMUP) * 0.5 * (1 + math.cos(math.pi * min(1.0, passo / passos)))
        for g in opt.param_groups:
            g["lr"] = LR * max(0.05, f)
        opt.zero_grad()
        l = M17.perda(m, [ex_tr[i] for i in lotes[fila.pop()]])
        l.backward()
        if rank:
            for it in R.amostrar_buracos(rank, rr, bur):
                lr_ = perda_rank(m, it) * (lam / bur)
                lr_.backward()
                soma_r += float(lr_) * bur / lam; n_r += 1
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); passo += 1
        if passo % AVAL_CADA == 0:
            ta = time.time()
            hist.append({"passo": passo, "perda": round(float(l), 4), "perda_rank": round(soma_r / n_r, 4) if n_r else None,
                         "val": val(), "seg": round(dec, 1), "rss_mb": M17._rss()})
            soma_r = n_r = 0.0
            log(json.dumps(hist[-1]))
            t0 += time.time() - ta
    hist.append({"passo": passo, "val": val(), "fim": motivo})
    log(json.dumps(hist[-1]))
    m.eval()
    caminho = os.path.join(saida, "modelo.pt")
    torch.save({"versao": "lia-e17-prior/1", "config": m.config, "pesos": m.state_dict(), "semente": semente, "passo": passo,
                "inicial": inicial, "e29": VERSAO, "rank": bool(rank), "lambda": lam if rank else 0.0}, caminho)
    meta = {"passos": passo, "motivo": motivo, "inicial": inicial, "sha_inicial": _sha(inicial), "historico": hist,
            "sha256": _sha(caminho), "passos_alvo": passos, "segundos": round(time.time() - t0, 1), "exemplos_treino": len(ex_tr),
            "itens_rank": len(rank) if rank else 0, "lambda": lam if rank else 0.0, "buracos_por_passo": bur if rank else 0,
            "parametros": m.n_parametros()}
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta

"""E30 fase 3 (docs/avaliacao/E30.md §4): treino DO ZERO para o teste de capacidade (G3).

Cópia do laço de e17_modelo.treinar (lote 32 por comprimento, embaralhado por época, AdamW wd 0,01, recorte 1,0) com o fim
por NÚMERO FIXO DE PASSOS (não por tempo), cosseno pelo passo até 5 %, lr 6e-4 com aquecimento de 200 passos (os do E17 do
zero). Os dois tamanhos usam exatamente os mesmos exemplos, a mesma ordem de lotes (mesmo gerador aleatório da semente) e os
mesmos passos; só `config` muda. Validação a cada AVAL_CADA passos só para registro; o checkpoint é o do fim.
Sem trava interna de memória: o limite é o do cgroup (e29_limite); o RSS segue no log.
"""
import hashlib, json, math, os, random, time

import torch
import torch.nn.functional as Fn

from . import e17_modelo as M17

VERSAO = "lia-e30-treino/1"
LR, WARMUP, LOTE, AVAL_CADA = 6e-4, 200, 32, 1000
MICRO = 2          # o lote de 32 é processado em 2 micro-lotes com o gradiente acumulado (memória; mesmo gradiente; igual nos dois tamanhos)
CONFIGS = {"P2M": dict(d=192, camadas=4, cabecas=4), "P10M": dict(d=320, camadas=8, cabecas=5)}


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def passo_acumulado(m, itens, micro=MICRO):
    """gradiente de e17_modelo.perda(m, itens) (média por token do lote inteiro) acumulado em `micro` partes; -> perda (float)"""
    partes = [itens[i::micro] for i in range(micro)]
    partes = [p for p in partes if p]
    tot_peso = sum(float(M17.lote(p)[2].sum()) for p in partes)
    total = 0.0
    for p in partes:
        x, y, peso, pf, pad = M17.lote(p)
        lg = m(x, pf, pad)
        nll = Fn.cross_entropy(lg.reshape(-1, lg.shape[-1]), y.reshape(-1), reduction="none").view_as(peso)
        l = (nll * peso).sum() / tot_peso
        l.backward()
        total += float(l)
    return total


def do_zero(saida, config, ex_tr, vals, *, semente, passos, threads=2, log=print, aval_cada=AVAL_CADA):
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    m = M17.Prior(**config)
    m.train()
    opt = torch.optim.AdamW(m.parameters(), lr=LR, weight_decay=0.01)
    r = random.Random(semente)                     # ordem dos lotes: depende só da semente e dos exemplos (igual nos tamanhos)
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
        m.train()
        return out
    hist = [{"passo": 0, "val": val(), "seg": 0.0}]
    log(json.dumps(hist[-1]))
    ordem = sorted(range(len(ex_tr)), key=lambda i: len(ex_tr[i][0]) + len(ex_tr[i][1]))
    lotes = [ordem[i:i + LOTE] for i in range(0, len(ordem), LOTE)]
    fila, passo, t0 = [], 0, time.time()
    sha_lotes = hashlib.sha256()
    while passo < passos:
        if not fila:
            fila = list(range(len(lotes))); r.shuffle(fila)
        f = min(1.0, (passo + 1) / WARMUP) * 0.5 * (1 + math.cos(math.pi * min(1.0, passo / passos)))
        for g in opt.param_groups:
            g["lr"] = LR * max(0.05, f)
        li = fila.pop()
        sha_lotes.update(b"%d," % li)
        opt.zero_grad()
        l = passo_acumulado(m, [ex_tr[i] for i in lotes[li]])
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); passo += 1
        if passo % aval_cada == 0:
            ta = time.time()
            hist.append({"passo": passo, "perda": round(l, 4), "val": val(), "seg": round(time.time() - t0, 1),
                         "rss_mb": M17._rss()})
            log(json.dumps(hist[-1]))
            t0 += time.time() - ta
    seg = round(time.time() - t0, 1)
    hist.append({"passo": passo, "val": val(), "fim": "passos"})
    log(json.dumps(hist[-1]))
    m.eval()
    caminho = os.path.join(saida, "modelo.pt")
    torch.save({"versao": "lia-e17-prior/1", "config": m.config, "pesos": m.state_dict(), "semente": semente, "passo": passo,
                "inicial": None, "e30": VERSAO}, caminho)
    meta = {"passos": passo, "config": config, "parametros": m.n_parametros(), "historico": hist, "sha256": _sha(caminho),
            "sha_ordem_lotes": sha_lotes.hexdigest(), "segundos_treino": seg, "exemplos_treino": len(ex_tr)}
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta

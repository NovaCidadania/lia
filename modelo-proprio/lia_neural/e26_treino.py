"""E26 (docs/avaliacao/E26.md §3): continuação do treino com NÚMERO FIXO DE PASSOS (mesma exposição nos braços R e S).

Cópia de e24_treino.continuar com duas mudanças: o fim é por passos (não por tempo) e o cosseno do lr segue o passo.
O resto é idêntico (lote 32, AdamW wd 0,01, lr 3e-4, aquecimento 100, cosseno até 5 %, recorte 1,0, 2 threads, lotes por
comprimento embaralhados por época, validação a cada 250 passos só para registro, checkpoint do fim). Segurança: para se o
RSS passar de 2 000 MB ou se passar de LIMITE_MIN minutos (registrado como motivo).

Texto original do E24:
E24 (docs/avaliacao/E24.md §3): continuação do treino do gerador E18 (braço de retreino autorizado pelo usuário).

Parte do checkpoint E18 P-s{1,2} (mesma arquitetura, 2,29 M parâmetros) e continua o treino com a MESMA perda e o mesmo
formato de exemplo do E18 (e18_modelo.exemplos_treino: contrato ouro, feedback quase-certo com p = 0,5, sem pedido 15 %,
sem exemplos 10 %) sobre: todo o treino do E18 + o treino novo do E24 (estruturas básicas, cada uma sozinha). Lote 32,
AdamW (wd 0,01), lr 3e-4 com aquecimento de 100 passos e cosseno até 5 %, tempo fixo, 2 threads por job, recorte de
gradiente 1,0. Validação a cada 250 passos em val_id do E18 e no val_novo do E24 (só registro; o checkpoint salvo é o do
fim, sem escolha por validação).
"""
import hashlib, json, math, os, random, time

import torch

from . import e17_modelo as M17
from . import e18_modelo as M

VERSAO = "lia-e26-treino/1"
LIMITE_MIN = 60
LR, WARMUP, LOTE, AVAL_CADA = 3e-4, 100, 32, 250


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def continuar(saida, inicial, ex_tr, vals, *, semente, passos, threads=2, log=print):
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    m = M.carregar(inicial)
    m.train()
    opt = torch.optim.AdamW(m.parameters(), lr=LR, weight_decay=0.01)
    r = random.Random(semente)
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
    fila, passo, t0, limite, motivo = [], 0, time.time(), LIMITE_MIN * 60, "passos"
    while passo < passos:
        dec = time.time() - t0
        if dec > limite:
            motivo = "tempo"; break
        if not fila:
            fila = list(range(len(lotes))); r.shuffle(fila)
        f = min(1.0, (passo + 1) / WARMUP) * 0.5 * (1 + math.cos(math.pi * min(1.0, passo / passos)))
        for g in opt.param_groups:
            g["lr"] = LR * max(0.05, f)
        l = M17.perda(m, [ex_tr[i] for i in lotes[fila.pop()]])
        opt.zero_grad(); l.backward(); torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); passo += 1
        if passo % AVAL_CADA == 0:
            ta = time.time()
            hist.append({"passo": passo, "perda": round(float(l), 4), "val": val(), "seg": round(dec, 1), "rss_mb": M17._rss()})
            log(json.dumps(hist[-1]))
            t0 += time.time() - ta
            if hist[-1]["rss_mb"] > 2000:
                motivo = "memoria"; break
    hist.append({"passo": passo, "val": val(), "fim": motivo})
    log(json.dumps(hist[-1]))
    m.eval()
    caminho = os.path.join(saida, "modelo.pt")
    torch.save({"versao": "lia-e17-prior/1", "config": m.config, "pesos": m.state_dict(), "semente": semente, "passo": passo,
                "inicial": inicial, "e26": VERSAO}, caminho)
    meta = {"passos": passo, "motivo": motivo, "inicial": inicial, "sha_inicial": _sha(inicial), "historico": hist,
            "sha256": _sha(caminho), "passos_alvo": passos, "segundos": round(time.time() - t0, 1), "exemplos_treino": len(ex_tr), "parametros": m.n_parametros()}
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta

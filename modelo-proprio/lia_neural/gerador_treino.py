"""E4/pré-treino: modelo de linguagem causal sobre a stdlib do Python (corpus_stdlib). Mede o que aprende em PERPLEXIDADE de validação
(arquivos separados por hash) — isto NÃO é medida de "saber programar"; é só a etapa que ensina sintaxe/estilo/cópia antes das tarefas.
AdamW (β 0.9/0.95, wd 0.1), aquecimento + cosseno até 10 %, clip 1.0. Janela sorteada só por (semente, passo) → retomada reproduz o treino.
Checkpoints: melhor.pt (menor perda de val) e ultimo.pt (estado real + otimizador). Nada é sobrescrito entre experimentos (um diretório por rodada)."""
import hashlib, json, math, os, random, resource, tempfile, time

import torch

from . import corpus_stdlib as CS, gerador_modelo as G
from .bpe import BPE
from .checkpoint import CheckpointInvalido, sha256_arquivo


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def preparar_corpus(saida, n_vocab_total=4096, textos_pt=()):
    """corpus + tokenizador (BPE treinado só no TREINO da stdlib + texto em português do treino do E1) + ids codificados"""
    os.makedirs(saida, exist_ok=True)
    tx, man = CS.construir()
    arqs = {k: tx[k].split(CS.SEPARADOR) for k in tx}
    n_merges = n_vocab_total - 256 - len(G.ESPECIAIS)
    t0 = time.time()
    bpe = BPE.treinar_rapido(arqs["treino"] + list(textos_pt), n_merges)
    man["tokenizador"] = {"merges": len(bpe.merges), "n_texto": bpe.n_vocab, "especiais": G.ESPECIAIS, "vocab": bpe.n_vocab + len(G.ESPECIAIS),
                          "identidade": bpe.identidade(), "segundos": round(time.time() - t0, 1), "textos_pt": len(textos_pt)}
    sep = G.esp(bpe.n_vocab, "<arquivo>")
    for k, fs in arqs.items():
        ids, nbytes = [], 0
        for f in fs:
            ids.append(sep); ids += bpe.codificar(f)[0]; nbytes += len(f.encode())
        torch.save(torch.tensor(ids, dtype=torch.int16), os.path.join(saida, k + ".pt"))
        man["particoes"][k].update(tokens=len(ids), bytes_texto=nbytes, bytes_por_token=round(nbytes / len(ids), 3))
    json.dump({"merges": [list(m) for m in bpe.merges]}, open(os.path.join(saida, "bpe.json"), "w"))
    man["hash_corpus"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode() + bpe.identidade().encode()).hexdigest()
    json.dump(man, open(os.path.join(saida, "manifesto.json"), "w"), indent=1)
    return man


def carregar_corpus(d):
    man = json.load(open(os.path.join(d, "manifesto.json")))
    bpe = BPE(json.load(open(os.path.join(d, "bpe.json")))["merges"])
    if bpe.identidade() != man["tokenizador"]["identidade"]:
        raise RuntimeError("tokenizador não confere com o manifesto")
    ids = {k: torch.load(os.path.join(d, k + ".pt")).long() for k in ("treino", "val")}
    for k in ids:
        if len(ids[k]) != man["particoes"][k]["tokens"]:
            raise RuntimeError("corpus %s não confere com o manifesto" % k)
    return ids, bpe, man


def salvar(caminho, modelo, bpe, *, semente, hash_corpus, passo, historico, otimizador=None, extras=None):
    d = {"formato": G.FORMATO, "versao_codigo": G.VERSAO, "tokenizador": bpe.identidade(), "bpe": [list(m) for m in bpe.merges], "config": modelo.config,
         "semente": semente, "hash_corpus": hash_corpus, "passo": passo, "historico": historico,
         "pesos": {k: v.detach().cpu() for k, v in modelo.state_dict().items()}, "otimizador": otimizador, "extras": extras or {}}
    dest = os.path.dirname(os.path.abspath(caminho)); os.makedirs(dest, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest, suffix=".tmp"); os.close(fd)
    try:
        torch.save(d, tmp); os.replace(tmp, caminho)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    meta = {"arquivo": os.path.basename(caminho), "sha256": sha256_arquivo(caminho), "bytes": os.path.getsize(caminho), "parametros": modelo.n_parametros(),
            "passo": passo, "semente": semente, "hash_corpus": hash_corpus, "config": modelo.config, "extras": extras or {}}
    json.dump(meta, open(caminho + ".json", "w"), indent=1)
    return meta


def carregar(caminho):
    if not caminho or not os.path.isfile(caminho):
        raise CheckpointInvalido("checkpoint ausente: %r" % (caminho,))
    if os.path.isfile(caminho + ".json") and json.load(open(caminho + ".json")).get("sha256") != sha256_arquivo(caminho):
        raise CheckpointInvalido("sha256 do checkpoint não confere")
    d = torch.load(caminho, map_location="cpu", weights_only=True)
    if d.get("formato") != G.FORMATO or d.get("versao_codigo") != G.VERSAO:
        raise CheckpointInvalido("formato/versão desconhecidos")
    bpe = BPE(d["bpe"])
    if bpe.identidade() != d["tokenizador"]:
        raise CheckpointInvalido("tokenizador não confere")
    m = G.Gerador(d["config"]); m.load_state_dict(d["pesos"], strict=True); m.bpe = bpe
    return m, d


def janelas_val(ids, ctx, n=96):
    """janelas FIXAS e disjuntas da validação (as mesmas em toda avaliação e em todo experimento com o mesmo corpus)"""
    passo = max(ctx + 1, (len(ids) - ctx - 1) // n)
    return [ids[i:i + ctx + 1] for i in range(0, len(ids) - ctx - 1, passo)][:n]


@torch.no_grad()
def avaliar(modelo, jan, bpe, lote=8):
    modelo.eval(); tot = n = nb = 0.0; g = []
    for i in range(0, len(jan), lote):
        b = torch.stack(jan[i:i + lote])
        _, info, nll = modelo.perda(b[:, :-1], b[:, 1:])
        tot += float(nll.sum()); n += nll.numel()
        nb += sum(len(bpe.bytes_de(int(t))) for t in b[:, 1:].reshape(-1))
        if "g_medio" in info:
            g.append(info["g_medio"])
    modelo.train()
    return {"perda": tot / n, "bits_por_byte": tot / math.log(2) / max(nb, 1), "g_medio": sum(g) / len(g) if g else None}


def treinar(corpus, saida, *, config="s", copia=True, semente=1, passos=6000, lote=8, contexto=512, lr=None, warmup=200, avaliar_cada=250,
            max_segundos=None, max_memoria_mb=None, threads=None, retomar=None, paciencia=None, log=print):
    if threads:
        torch.set_num_threads(threads)
    ids, bpe, man = carregar_corpus(corpus)
    torch.manual_seed(semente); os.makedirs(saida, exist_ok=True)
    ultimo, melhor_p = os.path.join(saida, "ultimo.pt"), os.path.join(saida, "melhor.pt")
    cfg = dict(G.CONFIGS[config], vocab=man["tokenizador"]["vocab"], contexto=contexto, copia=copia, nome=config)
    lr = lr or {"xs": 1e-3, "s": 6e-4, "m": 4e-4}[config]
    modelo = G.Gerador(cfg); inicio, hist, est = 0, [], None
    if retomar:
        modelo, ant = carregar(retomar)
        if ant["hash_corpus"] != man["hash_corpus"]:
            raise RuntimeError("checkpoint de outro corpus")
        inicio, hist, est, semente = ant["passo"], ant["historico"], ant["otimizador"], ant["semente"]
    dec = [p for n, p in modelo.named_parameters() if p.dim() >= 2]; nodec = [p for n, p in modelo.named_parameters() if p.dim() < 2]
    opt = torch.optim.AdamW([{"params": dec, "weight_decay": 0.1}, {"params": nodec, "weight_decay": 0.0}], lr=lr, betas=(0.9, 0.95))
    if est:
        opt.load_state_dict(est)
    taxa = lambda p: lr * (p + 1) / warmup if p < warmup else lr * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, (p - warmup) / max(1, passos - warmup)))))  # noqa: E731
    jan = janelas_val(ids["val"], contexto)
    tr = ids["treino"]; n_tr = len(tr) - contexto - 1
    melhor = min([h["perda_val"] for h in hist], default=float("inf")); motivo, t0, janela, ruins = "passos", time.time(), [], 0
    log(json.dumps({"parametros": modelo.n_parametros(), "config": cfg, "tokens_treino": len(tr), "tokens_val_avaliados": len(jan) * contexto, "lr": lr}))
    modelo.train(); pf = inicio
    with open(os.path.join(saida, "treino.jsonl"), "a") as arq:
        for p in range(inicio, passos):
            rng = random.Random("%s|%s" % (semente, p))
            b = torch.stack([tr[s:s + contexto + 1] for s in (rng.randrange(n_tr) for _ in range(lote))])
            for g in opt.param_groups:
                g["lr"] = taxa(p)
            perda, info, _ = modelo.perda(b[:, :-1], b[:, 1:])
            if not torch.isfinite(perda):
                raise RuntimeError("perda não finita no passo %d" % p)
            opt.zero_grad(set_to_none=True); perda.backward(); torch.nn.utils.clip_grad_norm_(modelo.parameters(), 1.0); opt.step()
            janela.append(float(perda)); pf = p + 1
            if pf % avaliar_cada == 0 or pf == passos:
                v = avaliar(modelo, jan, bpe)
                reg = {"passo": pf, "tokens_vistos": pf * lote * contexto, "epocas": round(pf * lote * contexto / len(tr), 3), "perda_treino": round(sum(janela) / len(janela), 4),
                       "perda_val": round(v["perda"], 4), "bits_por_byte_val": round(v["bits_por_byte"], 4), "g_copia_val": v["g_medio"] and round(v["g_medio"], 3),
                       "lr": round(taxa(p), 6), "t": round(time.time() - t0, 1), "rss_mb": round(rss_mb())}
                janela = []; hist.append(reg); arq.write(json.dumps(reg) + "\n"); arq.flush(); log(json.dumps(reg))
                if v["perda"] < melhor:
                    melhor, ruins = v["perda"], 0
                    salvar(melhor_p, modelo, bpe, semente=semente, hash_corpus=man["hash_corpus"], passo=pf, historico=hist, extras={"perda_val": v["perda"]})
                else:
                    ruins += 1
                salvar(ultimo, modelo, bpe, semente=semente, hash_corpus=man["hash_corpus"], passo=pf, historico=hist, otimizador=opt.state_dict())
                if paciencia and ruins >= paciencia:   # a validação parou de melhorar: o modelo começou a decorar o corpus
                    motivo = "parada_antecipada_val"; break
            if max_memoria_mb and rss_mb() > max_memoria_mb:
                motivo = "memoria"; break
            if max_segundos and time.time() - t0 >= max_segundos:
                motivo = "tempo"; break
    meta = salvar(ultimo, modelo, bpe, semente=semente, hash_corpus=man["hash_corpus"], passo=pf, historico=hist, otimizador=opt.state_dict(),
                  extras={"motivo_parada": motivo, "melhor_perda_val": melhor})
    return {"motivo_parada": motivo, "passo_final": pf, "melhor_perda_val": melhor, "parametros": modelo.n_parametros(), "segundos": round(time.time() - t0, 1), "meta": meta}


def posicoes_linha(ids, bpe, n=300, ctx=512, semente=3):
    """posições FIXAS da validação em que começa uma linha não trivial (depois de um token com '\\n'); determinístico"""
    r = random.Random(semente); cand = []
    for i in range(ctx // 2, len(ids) - 40):
        if b"\n" in bpe.bytes_de(int(ids[i - 1])):
            cand.append(i)
    r.shuffle(cand)
    return sorted(cand[:n])


@torch.no_grad()
def acerto_proxima_linha(modelo, ids, bpe, posicoes, ctx=512, max_tokens=40):
    """completa a linha de forma gulosa a partir do contexto real e compara com a linha real (sem espaços nas pontas).
    Linhas vazias/só fechamento são ignoradas. -> {"n", "exato_pct", "prefixo_medio_pct"}"""
    nl = [t for t in range(bpe.n_vocab) if b"\n" in bpe.bytes_de(t)]
    ok = tot = 0; pref = 0.0
    for i in posicoes:
        real = bpe.decodificar(ids[i:i + max_tokens].tolist()).split("\n")[0].strip()
        if len(real) < 4:
            continue
        out = modelo.gerar(ids[max(0, i - ctx + max_tokens):i].tolist(), max_tokens, parar=set(nl))
        ger = bpe.decodificar(out).split("\n")[0].strip()
        tot += 1; ok += ger == real
        k = 0
        while k < min(len(ger), len(real)) and ger[k] == real[k]:
            k += 1
        pref += k / len(real)
    return {"n": tot, "exato_pct": round(100.0 * ok / max(tot, 1), 2), "prefixo_medio_pct": round(100.0 * pref / max(tot, 1), 2)}

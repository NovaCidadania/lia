"""E7: treino contrastivo do prior (ranking) e métricas do dev contrafactual.

Escore de um candidato = soma da log-verossimilhança dos tokens do patch (+ <fim>) dado <pedido>…<codigo>…<saida> — exatamente o escore que
`agente_runtime.ordem_modelo(ordenar=True)` usa no runtime. Perda por pedido: entropia cruzada do softmax dos escores de K candidatos
com o certo na posição 0 (+ λ · NLL média do patch certo, para não desaprender o formato)."""
import json, math, os, random, time

import torch

from . import e4_avaliacao as A, e4_treino as E4T, gerador_modelo as G, gerador_treino as GT

VERSAO = "lia-e7-treino/1"


def _ids(t, bpe):
    return A.ids_entrada({"pedido": t["pedido"], "codigo": t["fonte"]}, bpe)


def conjunto(t, K, r):
    """ids de K candidatos: certo, conserto do par, até 2 difíceis, até 2 preferidos pela frequência, o resto aleatório"""
    ids = [t["correto"]]
    extra = ([t["par_correto"]] if t.get("par_correto") else []) + r.sample(t["dificeis"], min(2, len(t["dificeis"]))) + \
        [x for x in t["freq_top"] if x != t["correto"]][:2]
    for x in extra:
        if x not in ids and len(ids) < K:
            ids.append(x)
    resto = [c[0] for c in t["cand"] if c[0] not in ids]
    ids += r.sample(resto, min(K - len(ids), len(resto)))
    return ids


def escores(modelo, t, cids, ent=None, grad=False, lote=32):
    """-> tensor [len(cids)] de escores (soma de log-prob do patch). None se a entrada não cabe no contexto."""
    bpe = modelo.bpe; pad = G.esp(bpe.n_vocab, "<pad>"); ctx = modelo.config["contexto"]
    ent = ent or _ids(t, bpe)
    patch = dict((c[0], c[1]) for c in t["cand"])
    itens = [(ent + bpe.codificar(patch[c])[0] + [G.esp(bpe.n_vocab, "<fim>")], len(ent)) for c in cids]
    if max(len(i) for i, _ in itens) > ctx + 1:
        return None
    out = []
    for i in range(0, len(itens), lote):
        x, y, peso, pf = E4T.lote(itens[i:i + lote], pad)
        with torch.set_grad_enabled(grad):
            _, _, nll = modelo.perda(x, y, pf, peso)
        out.append(-(nll * peso).sum(1))
    return torch.cat(out)


def pares(ts):
    d = {}
    for t in ts:
        if t.get("par"):
            d.setdefault(t["par"], []).append(t)
    return [sorted(v, key=lambda t: t["id"]) for v in d.values() if len(v) == 2]


@torch.no_grad()
def dev_pareado(modelo, ts):
    """pares mesmo_codigo: preferência entre os dois consertos sob cada pedido.
    acerto = fração das direções em que o conserto do próprio pedido vence o do par (0,5 = ignora o pedido, se não houver empate);
    interacao = fração dos pares em que [s(cA|A) − s(cA|B)] − [s(cB|A) − s(cB|B)] > 0."""
    modelo.eval(); ac, it, n = 0.0, 0, 0
    for a, b in pares([t for t in ts if t["contrafactual"] == "mesmo_codigo"]):
        sa = escores(modelo, a, [a["correto"], b["correto"]]); sb = escores(modelo, b, [a["correto"], b["correto"]])
        if sa is None or sb is None:
            continue
        ac += (float(sa[0]) > float(sa[1])) + (float(sb[1]) > float(sb[0])); n += 1
        it += (float(sa[0]) - float(sb[0])) - (float(sa[1]) - float(sb[1])) > 0
    modelo.train()
    return {"acerto": round(ac / max(1, 2 * n), 4), "interacao": round(it / max(1, n), 4), "pares": n}


@torch.no_grad()
def dev_mrr(modelo, ts, K=8, semente=0):
    modelo.eval(); r = random.Random(semente); s = n = 0
    for t in ts:
        cids = conjunto(t, K, r); e = escores(modelo, t, cids)
        if e is None:
            continue
        s += 1.0 / (1 + int((e[1:] > e[0]).sum())); n += 1
    modelo.train()
    return round(s / max(1, n), 4)


@torch.no_grad()
def postos_completos(modelo, t):
    """posto de cada candidato enumerado (1 = primeiro), ordem estável como no runtime"""
    e = escores(modelo, t, [c[0] for c in t["cand"]])
    if e is None:
        return {c[0]: i + 1 for i, c in enumerate(t["cand"])}       # não cabe: o runtime fica com a ordem do fonte
    ordem = sorted(range(len(t["cand"])), key=lambda i: -float(e[i]))
    return {t["cand"][i][0]: k + 1 for k, i in enumerate(ordem)}


def usa_pedido_completo(postos_por_tarefa, ts, n_boot=4000, semente=0):
    """métrica do E6 (postos completos): conserto de A mais bem colocado sob o pedido de A do que sob o de B; IC por bootstrap de pares"""
    por_par = []
    for a, b in pares([t for t in ts if t["contrafactual"] == "mesmo_codigo"]):
        pa, pb = postos_por_tarefa[a["id"]], postos_por_tarefa[b["id"]]
        v = []
        for c, p_own, p_other in ((a["correto"], pa, pb), (b["correto"], pb, pa)):
            v.append(1.0 if p_own[c] < p_other[c] else 0.5 if p_own[c] == p_other[c] else 0.0)
        por_par.append(v)
    r = random.Random(semente); m = lambda ps: sum(sum(v) for v in ps) / max(1, sum(len(v) for v in ps))  # noqa: E731
    bs = sorted(m([r.choice(por_par) for _ in por_par]) for _ in range(n_boot))
    return {"usa_pedido": round(m(por_par), 4), "ic95": [round(bs[int(0.025 * n_boot)], 4), round(bs[int(0.975 * n_boot) - 1], 4)], "pares": len(por_par)}


def treinar(treino, dev, init, saida, *, semente, passos=800, K=6, tarefas_por_passo=4, lr=1e-4, warmup=50, lam=0.1, avaliar_cada=100,
            threads=None, log=print):
    if os.path.exists(os.path.join(saida, "melhor.pt")):
        raise SystemExit("%s já tem checkpoint: um diretório por rodada" % saida)
    os.makedirs(saida, exist_ok=True)
    if threads:
        torch.set_num_threads(threads)
    torch.manual_seed(semente); r = random.Random(semente)
    modelo, d0 = GT.carregar(init); bpe = modelo.bpe; ctx = modelo.config["contexto"]
    cabe = lambda t: len(_ids(t, bpe)) + 40 <= ctx  # noqa: E731
    tr = [t for t in treino if cabe(t)]
    prs = pares([t for t in tr if t["contrafactual"] == "mesmo_codigo"]); outros = [t for t in tr if t["contrafactual"] != "mesmo_codigo"]
    dev_mc = [t for t in dev if t["contrafactual"] == "mesmo_codigo"]
    dec = [p for n, p in modelo.named_parameters() if p.dim() >= 2]; nodec = [p for n, p in modelo.named_parameters() if p.dim() < 2]
    opt = torch.optim.AdamW([{"params": dec, "weight_decay": 0.1}, {"params": nodec, "weight_decay": 0.0}], lr=lr, betas=(0.9, 0.95))
    taxa = lambda p: lr * (p + 1) / warmup if p < warmup else lr * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, (p - warmup) / max(1, passos - warmup)))))  # noqa: E731
    hist, melhor, t0, janela = [], None, time.time(), []
    extras = {"versao": VERSAO, "init": os.path.abspath(init), "init_sha256": GT.sha256_arquivo(init), "K": K, "lam": lam, "lr": lr,
              "n_treino": len(tr), "particao_selecao": "dev (contrafactual, famílias do dev_novo do E5)"}

    def avaliar(p):
        pa = dev_pareado(modelo, dev_mc); mrr = dev_mrr(modelo, dev)
        reg = {"passo": p, "perda_treino": round(sum(janela) / max(1, len(janela)), 4), "dev_acerto_pareado": pa["acerto"],
               "dev_interacao": pa["interacao"], "dev_mrr_k8": mrr, "t": round(time.time() - t0, 1)}
        hist.append(reg); log(json.dumps(reg)); janela.clear()
        return (pa["acerto"], mrr)

    modelo.train()
    base = avaliar(0)
    GT.salvar(os.path.join(saida, "melhor.pt"), modelo, bpe, semente=semente, hash_corpus=d0["hash_corpus"], passo=0, historico=hist, extras=dict(extras, sel=base))
    melhor = base
    for p in range(passos):
        for g in opt.param_groups:
            g["lr"] = taxa(p)
        a, b = r.choice(prs); lote_t = [a, b] + [r.choice(outros) for _ in range(tarefas_por_passo - 2)]
        perdas = []
        for t in lote_t:
            cids = conjunto(t, K, r)
            e = escores(modelo, t, cids, grad=True)
            if e is None:                       # algum patch longo estoura o contexto: a tarefa fica fora deste passo
                continue
            n_correto = -e[0] / max(1, len(bpe.codificar(dict(t["cand"])[t["correto"]])[0]) + 1)
            perdas.append(torch.nn.functional.cross_entropy(e[None], torch.zeros(1, dtype=torch.long)) + lam * n_correto)
        if not perdas:
            continue
        perda = torch.stack(perdas).mean()
        opt.zero_grad(set_to_none=True); perda.backward(); torch.nn.utils.clip_grad_norm_(modelo.parameters(), 1.0); opt.step()
        janela.append(float(perda))
        if (p + 1) % avaliar_cada == 0 or p + 1 == passos:
            sc = avaliar(p + 1)
            if sc > melhor:
                melhor = sc
                GT.salvar(os.path.join(saida, "melhor.pt"), modelo, bpe, semente=semente, hash_corpus=d0["hash_corpus"], passo=p + 1, historico=hist,
                          extras=dict(extras, sel=sc))
    GT.salvar(os.path.join(saida, "ultimo.pt"), modelo, bpe, semente=semente, hash_corpus=d0["hash_corpus"], passo=passos, historico=hist, extras=extras)
    return {"melhor": melhor, "historico": hist, "segundos": round(time.time() - t0, 1)}

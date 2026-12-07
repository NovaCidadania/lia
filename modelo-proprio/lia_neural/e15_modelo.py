"""E15 §6.2: rede que pontua candidatos de edição (contexto de projeto + pedido + janela de código + feedback), treino por imitação e
RL (REINFORCE com linha de base de grupo). Treino só com tarefas de TREINO (tabelas de treino) e mutações auto-supervisionadas no
código de treino; validação só para checkpoint."""
import hashlib, json, math, os, random, re, time

import torch
import torch.nn as nn
import torch.nn.functional as Fn

from . import e15_ambiente as A, e15_lexer as X

N_HASH = 8192
ESPECIAIS = ["<PAD>", "<CLS>", "<SEP>", "<ALVO>", "</ALVO>", "<PARA>", "<UNK>", "<NUM>", "<STR>", "<LANG_c>", "<LANG_ts>", "<LANG_php>",
             "<LANG_cs>", "<LANG_py>", "<PATH>", "<PED>", "<COD>"]
_OPS_FIXOS = sorted(set(X._OPS) | set(X._KW))
VOCAB_FIXO = {t: i for i, t in enumerate(ESPECIAIS + _OPS_FIXOS)}
N_VOCAB = len(VOCAB_FIXO) + N_HASH
JAN_TOK = 12
MAX_PED = 40
MAX_LEN = 4 + 8 + MAX_PED + 2 * JAN_TOK + 6
F_CLS = len(X.CLASSES)
F_FB = 16
F_EST = 4
VARIANTES = ("completo", "sem_pedido", "sem_estado", "sem_feedback", "sem_contexto_projeto")


def tid(tok):
    i = VOCAB_FIXO.get(tok)
    if i is not None:
        return i
    return len(VOCAB_FIXO) + int(hashlib.md5(tok.encode()).hexdigest()[:8], 16) % N_HASH


def palavras(texto):
    out = []
    for w in re.findall(r"[A-Za-zÀ-￿]+|\d+|[^\sA-Za-z\d]", texto or ""):
        if w[0].isalpha():
            partes = [p.lower() for p in re.findall(r"[A-Z]?[a-zÀ-￿]+|[A-Z]+(?![a-z])", w)] or [w.lower()]
            out += ["▁" + partes[0]] + partes[1:3]
        elif w.isdigit():
            out.append(w if len(w) == 1 else "<NUM>")
        else:
            out.append(w)
    return out


# ------------------------------------------------------------------ codificação estática (por tarefa)
class TarefaCod:
    """tokens fixos da tarefa (projeto, pedido) e janela de cada candidato; independente do episódio"""

    def __init__(self, tv):
        L = tv["linguagem"]
        self.proj = ["<LANG_%s>" % L, "<PATH>"] + palavras(tv["caminho"])[:8]
        self.ped = ["<PED>"] + palavras(tv["pedido"])[:MAX_PED]
        toks = X._significativos(X.tokens(tv["d"], L))
        pos_idx = {t[2]: i for i, t in enumerate(toks)}
        self.jan, self.cls, self.est = {}, {}, {}
        j0, j1 = tv["janela"]
        for c in tv["candidatos"]:
            i = pos_idx.get(c["pos"])
            antes = [s for t in toks[max(0, i - JAN_TOK):i] for s in X.token_modelo(t)][-JAN_TOK:] if i is not None else []
            depois = [s for t in toks[i + 1:i + 1 + JAN_TOK] for s in X.token_modelo(t)][:JAN_TOK] if i is not None else []
            self.jan[c["chave"]] = ["<COD>"] + antes + ["<ALVO>", c["original"], "<PARA>", c["novo"], "</ALVO>"] + depois
            v = [0.0] * F_CLS; v[X.CLASSES.index(c["classe"])] = 1.0
            self.cls[c["chave"]] = v
            self.est[c["chave"]] = [(c["linha"] - j0) / max(1, j1 - j0), float(c["linha"] == j0), float(c["linha"] == j1),
                                    float(c["novo"].lstrip("-").isdigit())]
        self.linha = {c["chave"]: c["linha"] for c in tv["candidatos"]}
        self.classe = {c["chave"]: c["classe"] for c in tv["candidatos"]}
        self.orig = {c["chave"]: c["original"] for c in tv["candidatos"]}
        self.falhas_d = sum(not v for v in tv["d_res"]["vis"])
        self.n_vis = max(1, len(tv["d_res"]["vis"]))
        self.vis_d = tv["d_res"]["vis"]


def feedback(tc, est, k):
    """F_FB características do candidato k dadas as tentativas já executadas (só resultados observados)"""
    h = est["hist"]
    f = [0.0] * F_FB
    f[0] = len(h) / A.ORCAMENTO
    if not h:
        return f
    ln, cl, og = tc.linha[k], tc.classe[k], tc.orig[k]
    dists = [abs(ln - tc.linha[k2]) for k2, _ in h]
    f[1] = min(dists) / 30.0
    f[2] = float(any(d == 0 for d in dists))
    f[3] = float(any(tc.classe[k2] == cl for k2, _ in h))
    f[4] = float(any(tc.orig[k2] == og and tc.linha[k2] == ln for k2, _ in h))
    k2, r = h[-1]
    fal = sum(not v for v in r["vis"])
    if not r["compila"]:
        f[5] = 1.0
    elif fal > tc.falhas_d:
        f[6] = 1.0
    elif fal == tc.falhas_d and r["vis"] == tc.vis_d:
        f[7] = 1.0
    elif fal < tc.falhas_d:
        f[8] = 1.0
    else:
        f[9] = 1.0
    f[10] = float(abs(ln - tc.linha[k2]) <= 2)
    melhor = min(h, key=lambda x: (not x[1]["compila"], sum(not v for v in x[1]["vis"])))
    mf = sum(not v for v in melhor[1]["vis"]) if melhor[1]["compila"] else tc.n_vis + 1
    f[11] = float(mf < tc.falhas_d)
    f[12] = float(mf < tc.falhas_d and abs(ln - tc.linha[melhor[0]]) <= 2)
    f[13] = sum(not x[1]["compila"] for x in h) / A.ORCAMENTO
    f[14] = sum(x[1]["compila"] and sum(not v for v in x[1]["vis"]) == tc.falhas_d for x in h) / A.ORCAMENTO
    f[15] = float(any(tc.classe[k3] == cl and (not x["compila"] or sum(not v for v in x["vis"]) >= tc.falhas_d) for k3, x in h))
    return f


def chave_cache(tv):
    """o id auto-supervisionado (arquivo|pos|novo) se repete com janelas diferentes: a chave inclui janela e candidatos"""
    return (tv["id"], tuple(tv["janela"]), tuple(c["chave"] for c in tv["candidatos"]))


def codificar(tc, est, chaves, variante):
    seqs, feats = [], []
    for k in chaves:
        s = ["<CLS>"]
        if variante != "sem_contexto_projeto":
            s += tc.proj
        if variante != "sem_pedido":
            s += tc.ped
        if variante != "sem_estado":
            s += tc.jan[k]
        s = s[:MAX_LEN]
        seqs.append([tid(x) for x in s])
        fb = [0.0] * F_FB if variante == "sem_feedback" else feedback(tc, est, k)
        feats.append(tc.cls[k] + tc.est[k] + fb)
    n = max(len(x) for x in seqs)
    ids = torch.zeros(len(seqs), n, dtype=torch.long)
    for i, x in enumerate(seqs):
        ids[i, :len(x)] = torch.tensor(x)
    return ids, torch.tensor(feats, dtype=torch.float32)


# ------------------------------------------------------------------ rede
class Rede(nn.Module):
    def __init__(self, d=128, camadas=3, cabecas=4):
        super().__init__()
        self.emb = nn.Embedding(N_VOCAB, d, padding_idx=0)
        self.pos = nn.Embedding(MAX_LEN + 2, d)
        enc = nn.TransformerEncoderLayer(d, cabecas, 4 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(enc, camadas, enable_nested_tensor=False)
        nf = F_CLS + F_EST + F_FB
        self.mlp = nn.Sequential(nn.Linear(d + nf, d), nn.GELU(), nn.Linear(d, 1))
        self.fb = nn.Sequential(nn.Linear(nf, d), nn.GELU())

    def forward(self, ids, feats):
        p = torch.arange(ids.shape[1]).unsqueeze(0)
        h = self.emb(ids) + self.pos(p)
        h = self.enc(h, src_key_padding_mask=ids == 0)
        return self.mlp(torch.cat([h[:, 0] + self.fb(feats), feats], -1)).squeeze(-1)


class Politica:
    def __init__(self, rede, variante="completo", amostrar=False, semente=0, temperatura=1.0):
        self.rede, self.variante, self.amostrar = rede, variante, amostrar
        self.r = random.Random(semente); self.temp = temperatura
        self._tc = {}

    def tc(self, mu):
        k = mu.t["id"]
        if k not in self._tc:
            if len(self._tc) > 2000:
                self._tc.clear()
            self._tc[k] = TarefaCod(mu.t)
        return self._tc[k]

    def __call__(self, mu, est):
        lv = A.livres(mu, est)
        tc = self.tc(mu)
        with torch.no_grad():
            s = self.rede(*codificar(tc, est, lv, self.variante))
        if self.amostrar:
            pr = torch.softmax(s / self.temp, 0).tolist()
            return self.r.choices(lv, pr)[0]
        return lv[int(torch.argmax(s))]


def salvar(rede, d, meta):
    os.makedirs(d, exist_ok=True)
    torch.save(rede.state_dict(), os.path.join(d, "politica.pt"))
    meta = dict(meta); meta["sha256_politica"] = hashlib.sha256(open(os.path.join(d, "politica.pt"), "rb").read()).hexdigest()
    json.dump(meta, open(os.path.join(d, "meta.json"), "w"), indent=1, ensure_ascii=False)
    return meta


def carregar(d, amostrar=False):
    meta = json.load(open(os.path.join(d, "meta.json")))
    rede = Rede(); rede.load_state_dict(torch.load(os.path.join(d, "politica.pt"))); rede.eval()
    return Politica(rede, meta.get("variante", "completo"), amostrar), meta


# ------------------------------------------------------------------ dados de imitação
def estados_tabela(t, r, n_extra=3):
    """estados de uma tarefa de treino com tabela: início limpo + até n_extra estados após 1–3 tentativas erradas sorteadas
    (o feedback dessas tentativas vem da tabela de treino); rótulo = a correção"""
    tv = {k: t[k] for k in t if k not in A._PROIBIDOS}
    mu = A.Mundo(tv)
    out = [(tv, [])]
    erradas = [c["chave"] for c in t["candidatos"] if c["chave"] != t["correcao"] and not (t["tabela"][c["chave"]]["compila"]
                                                                                           and all(t["tabela"][c["chave"]]["vis"]))]
    for _ in range(n_extra):
        if not erradas:
            break
        ks = r.sample(erradas, min(len(erradas), r.randint(1, 3)))
        out.append((tv, ks))
    del mu
    return [(tv, ks, t["correcao"]) for tv, ks in out]


def estado_de(mu, ks):
    est = A.estado_inicial(mu)
    for k in ks:
        est = A.passo(mu, est, k)
    return est


def treinar_imitacao(exemplos, val_fn, saida, semente, variante="completo", minutos=15, lote=16, lr=3e-4, avaliar_cada=400, log=print, rede=None):
    """exemplos: lista de (tv, tentados, correção). Perda: entropia cruzada sobre os candidatos livres. Checkpoint por val_fn(política)"""
    torch.manual_seed(semente); r = random.Random(semente)
    rede = rede or Rede()
    opt = torch.optim.AdamW(rede.parameters(), lr=lr, weight_decay=0.01)
    t0 = time.time(); passo_n = 0; melhor = (-1.0, None); cache = {}
    meta = {"versao": "lia-e15-modelo/1", "variante": variante, "modo": "imitacao", "semente": semente, "exemplos": len(exemplos)}
    while time.time() - t0 < minutos * 60:
        rede.train()
        lote_ex = r.sample(exemplos, min(lote, len(exemplos)))
        perda = 0.0
        for tv, ks, cor in lote_ex:
            mu = A.Mundo(tv)
            kc = chave_cache(tv)
            tc = cache.get(kc) or TarefaCod(tv)
            if len(cache) < 6000:
                cache[kc] = tc
            est = estado_de(mu, ks)
            lv = A.livres(mu, est)
            if cor not in lv:
                continue
            s = rede(*codificar(tc, est, lv, variante))
            perda = perda + Fn.cross_entropy(s.unsqueeze(0), torch.tensor([lv.index(cor)]))
        opt.zero_grad(); (perda / len(lote_ex)).backward()
        nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); passo_n += 1
        if passo_n % avaliar_cada == 0:
            rede.eval(); v = val_fn(Politica(rede, variante))
            log(json.dumps({"passo": passo_n, "perda": round(float(perda) / len(lote_ex), 4), "validacao": v, "segundos": round(time.time() - t0)}))
            if v > melhor[0]:
                melhor = (v, passo_n); salvar(rede, saida, dict(meta, passos=passo_n, validacao=v))
    rede.eval(); v = val_fn(Politica(rede, variante))
    if v > melhor[0]:
        melhor = (v, passo_n); salvar(rede, saida, dict(meta, passos=passo_n, validacao=v))
    meta.update({"passos_total": passo_n, "melhor_validacao": melhor[0], "passo_melhor": melhor[1], "segundos": round(time.time() - t0)})
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta


# ------------------------------------------------------------------ RL
def recompensa(tipo, est, hist_falhas_d):
    conc = est["decisao"] == "verificada"
    if tipo == "terminal":
        return float(conc)
    if tipo == "custo":
        return float(conc) - 0.3 * est["execucoes"] / A.ORCAMENTO
    raise KeyError(tipo)


def treinar_rl(mundos_treino, val_fn, saida, semente, tipo, rede=None, minutos=15, grupo=4, tarefas_por_iter=8, lr=1e-4, ent=0.01,
               avaliar_cada=40, log=print, origem="init", aval_seg=300):
    """REINFORCE com linha de base de grupo. mundos_treino: Mundo(s) de tarefas de TREINO; a recompensa vem só do runtime (tabela visível
    de treino). tipo ∈ terminal | progresso | custo"""
    torch.manual_seed(semente); r = random.Random(semente)
    rede = rede or Rede()
    opt = torch.optim.AdamW(rede.parameters(), lr=lr)
    params = [p_ for p_ in rede.parameters() if p_.requires_grad]
    t0 = time.time(); it = 0; melhor = (-1.0, None); curva = []; cache = {}
    meta = {"versao": "lia-e15-modelo/1", "variante": "completo", "modo": "rl", "recompensa": tipo, "origem": origem, "semente": semente}
    v0 = val_fn(Politica(rede.eval() or rede))
    melhor = (v0, 0); salvar(rede, saida, dict(meta, iteracao=0, validacao=v0))
    log(json.dumps({"iteracao": 0, "validacao": v0}))
    t0 = t_aval = time.time()  # o orçamento conta só treino (a validação inicial fica fora); avalia a cada aval_seg e ao fim (§12.5–12.6)
    while time.time() - t0 < minutos * 60:
        rede.train()
        rs = []
        for p_ in params:
            p_.grad = torch.zeros_like(p_)
        for mu in r.sample(mundos_treino, min(tarefas_por_iter, len(mundos_treino))):
            tc = cache.get(chave_cache(mu.t)) or TarefaCod(mu.t)
            if len(cache) < 6000:
                cache[chave_cache(mu.t)] = tc
            trajs = []
            for _ in range(grupo):
                est = A.estado_inicial(mu); lps, ents, prog = [], [], 0.0
                falhas_ant = tc.falhas_d
                while est["decisao"] is None:
                    lv = A.livres(mu, est)
                    s = rede(*codificar(tc, est, lv, "completo"))
                    pr = torch.softmax(s, 0)
                    i = int(torch.multinomial(pr, 1))
                    lps.append(torch.log(pr[i] + 1e-9)); ents.append(-(pr * torch.log(pr + 1e-9)).sum())
                    est = A.passo(mu, est, lv[i])
                    res = est["hist"][-1][1]
                    f = sum(not v for v in res["vis"]) if res["compila"] else tc.n_vis
                    if tipo == "progresso" and f < falhas_ant:
                        prog += (falhas_ant - f) / tc.n_vis; falhas_ant = f
                R = float(est["decisao"] == "verificada") + 0.5 * prog if tipo == "progresso" else recompensa(tipo, est, tc.falhas_d)
                # gradientes do episódio extraídos já (o grafo é liberado aqui); combinados com a linha de base do grupo abaixo.
                # Mesmo gradiente de −(R−média)·Σlog p − ent·média(H), com pico de memória de um só episódio.
                g_lp = torch.autograd.grad(torch.stack(lps).sum(), params, retain_graph=True, allow_unused=True)
                g_h = torch.autograd.grad(torch.stack(ents).mean(), params, allow_unused=True)
                trajs.append((R, g_lp, g_h))
                del lps, ents
            media = sum(x[0] for x in trajs) / grupo
            esc = 1.0 / (grupo * tarefas_por_iter)
            with torch.no_grad():
                for R, g_lp, g_h in trajs:
                    for p_, a_, b_ in zip(params, g_lp, g_h):
                        if a_ is not None:
                            p_.grad.add_(a_, alpha=-(R - media) * esc)
                        if b_ is not None:
                            p_.grad.add_(b_, alpha=-ent * esc)
                    rs.append(R)
            del trajs
        nn.utils.clip_grad_norm_(rede.parameters(), 1.0); opt.step(); it += 1
        curva.append(sum(rs) / len(rs))
        fim = time.time() - t0 >= minutos * 60
        if it % avaliar_cada == 0 or fim or time.time() - t_aval >= aval_seg:
            ta = time.time()
            rede.eval(); v = val_fn(Politica(rede))
            t0 += time.time() - ta  # o relógio de treino pausa na validação, como na imitação (§12.6)
            t_aval = time.time()
            log(json.dumps({"iteracao": it, "recompensa_media": round(sum(curva[-avaliar_cada:]) / len(curva[-avaliar_cada:]), 4), "validacao": v,
                            "segundos": round(time.time() - t0)}))
            if v > melhor[0]:
                melhor = (v, it); salvar(rede, saida, dict(meta, iteracao=it, validacao=v))
    meta.update({"iteracoes": it, "melhor_validacao": melhor[0], "iteracao_melhor": melhor[1], "segundos": round(time.time() - t0),
                 "recompensa_inicial": round(sum(curva[:20]) / max(1, len(curva[:20])), 4),
                 "recompensa_final": round(sum(curva[-20:]) / max(1, len(curva[-20:])), 4), "curva": [round(x, 3) for x in curva]})
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta

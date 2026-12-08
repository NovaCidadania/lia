"""E17 §5: prior neural sobre a DSL tipada (síntese NEURO-SIMBÓLICA; não é uma LLM e não gera código livre).

Entrada (prefixo, atenção bidirecional): assinatura com os nomes reais, pedido em português, exemplos de entrada/saída e,
opcionalmente, o feedback da última tentativa (o programa tentado e as saídas que ele produziu em cada exemplo, ou ERRO).
Saída: o programa em tokens da DSL, um token por passo, com DECODIFICAÇÃO RESTRITA pelo autômato tipado (só tokens válidos
no prefixo recebem probabilidade). A rede decide QUAL programa; o autômato só impede programas mal formados; o executor só
verifica. Pesos aleatórios iniciais (nada de terceiros)."""
import hashlib, json, math, os, random, re, time, ast as _ast

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e17_dsl as D

N_HASH = 2048
ESPECIAIS = ["<pad>", "<sig>", "<ped>", "<ex>", "<->", "<fb>", "<erro>", "<prog>", "<sep>"]
N_ESP = len(ESPECIAIS)
OFF_DSL = N_ESP + N_HASH
V = OFF_DSL + len(D.TOKENS)
CTX = 448


def _h(tok):
    return N_ESP + int(hashlib.md5(tok.encode()).hexdigest()[:8], 16) % N_HASH


def esp(nome):
    return ESPECIAIS.index(nome)


def dsl(tok):
    return OFF_DSL + D.IDX[tok]


def palavras(s):
    return re.findall(r"[a-zà-úç_]+|\d+|[^\sa-zà-úç_\d]", s.lower())


def valor_toks(v):
    if isinstance(v, bool):
        return ["#T" if v else "#F"]
    if isinstance(v, int):
        return (["#-"] if v < 0 else []) + ["#" + c for c in str(abs(v))]
    if isinstance(v, list):
        out = ["#["]
        for x in v:
            out += valor_toks(x) + ["#,"]
        return out + ["#]"]
    if isinstance(v, dict):
        out = ["#{"]
        for k in sorted(v):
            out += valor_toks(k) + ["#:"] + valor_toks(v[k]) + ["#,"]
        return out + ["#}"]
    return ["#?"]


def codificar_entrada(t, fb=None, sem_pedido=False, sem_exemplos=False, sem_feedback=False):
    a = t["assinatura"]
    ids = [esp("<sig>")]
    for n, tp in zip(a["params"], a["tipos"]):
        ids += [_h(n), _h(":" + tp)]
    ids += [_h("->" + a["ret"])]
    if not sem_pedido:
        ids += [esp("<ped>")] + [_h(w) for w in palavras(t["pedido"])][:160]
    if not sem_exemplos:
        for args, out in t["exemplos"]:
            ids.append(esp("<ex>"))
            for x in args:
                ids += [_h(w) for w in valor_toks(x)][:24]
            ids.append(esp("<->"))
            ids += [_h(w) for w in valor_toks(_ast.literal_eval(out))][:24]
    if fb is not None and not sem_feedback:
        ids.append(esp("<fb>"))
        ids += [dsl(x) for x in fb["prog"]][:60]
        for s in fb["saidas"]:
            ids.append(esp("<->"))
            ids += [esp("<erro>")] if s is None else [_h(w) for w in valor_toks(s)][:20]
    return ids[:CTX - 100] + [esp("<prog>")]


# ------------------------------------------------------------------ rede
class Bloco(nn.Module):
    def __init__(self, d, h, p):
        super().__init__()
        self.h = h
        self.ln1, self.ln2 = nn.LayerNorm(d), nn.LayerNorm(d)
        self.qkv, self.proj = nn.Linear(d, 3 * d), nn.Linear(d, d)
        self.mlp = nn.Sequential(nn.Linear(d, 4 * d), nn.GELU(), nn.Linear(4 * d, d))
        self.drop = nn.Dropout(p); self.p = p

    def forward(self, x, mask):
        b, t, d = x.shape
        q, k, v = self.qkv(self.ln1(x)).view(b, t, 3, self.h, d // self.h).permute(2, 0, 3, 1, 4)
        a = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, dropout_p=self.p if self.training else 0.0)
        x = x + self.drop(self.proj(a.transpose(1, 2).reshape(b, t, d)))
        return x + self.drop(self.mlp(self.ln2(x)))


class Prior(nn.Module):
    def __init__(self, d=192, camadas=4, cabecas=4, dropout=0.1):
        super().__init__()
        self.config = dict(d=d, camadas=camadas, cabecas=cabecas, dropout=dropout)
        self.emb, self.pos = nn.Embedding(V, d), nn.Embedding(CTX, d)
        self.blocos = nn.ModuleList(Bloco(d, cabecas, dropout) for _ in range(camadas))
        self.ln = nn.LayerNorm(d)
        self.saida = nn.Linear(d, len(D.TOKENS))
        self.apply(self._init)

    @staticmethod
    def _init(m):
        if isinstance(m, (nn.Linear, nn.Embedding)):
            nn.init.normal_(m.weight, std=0.02)
            if getattr(m, "bias", None) is not None:
                nn.init.zeros_(m.bias)

    def forward(self, x, prefixo, pad):
        """x [B,T]; prefixo [B] (tamanho do prefixo bidirecional); pad [B,T] True onde é preenchimento"""
        b, t = x.shape
        h = self.emb(x) + self.pos(torch.arange(t)[None])
        i = torch.arange(t)[:, None]; j = torch.arange(t)[None]
        m = (j <= i)[None] | ((j[None] < prefixo[:, None, None]) & (i[None] < prefixo[:, None, None]))
        m = m & ~pad[:, None, :]
        m = m | torch.eye(t, dtype=torch.bool)[None]
        for bl in self.blocos:
            h = bl(h, m[:, None])
        return self.saida(self.ln(h))

    def n_parametros(self):
        return sum(p.numel() for p in self.parameters())


def lote(itens):
    """itens: [(ids_entrada, tokens_alvo)] -> x, y, peso, prefixo, pad"""
    seqs = [(e + [dsl(t) for t in alvo], len(e), [D.IDX[t] for t in alvo]) for e, alvo in itens]
    T = max(len(s) for s, _, _ in seqs)
    B = len(seqs)
    x = torch.zeros((B, T), dtype=torch.long); pad = torch.ones((B, T), dtype=torch.bool)
    y = torch.zeros((B, T), dtype=torch.long); peso = torch.zeros((B, T)); pf = torch.zeros(B, dtype=torch.long)
    for b, (s, P, alvo) in enumerate(seqs):
        x[b, :len(s)] = torch.tensor(s); pad[b, :len(s)] = False; pf[b] = P
        y[b, P - 1:P - 1 + len(alvo)] = torch.tensor(alvo); peso[b, P - 1:P - 1 + len(alvo)] = 1.0
    return x, y, peso, pf, pad


def perda(modelo, itens):
    x, y, peso, pf, pad = lote(itens)
    lg = modelo(x, pf, pad)
    nll = F.cross_entropy(lg.reshape(-1, lg.shape[-1]), y.reshape(-1), reduction="none").view_as(peso)
    return (nll * peso).sum() / peso.sum()


# ------------------------------------------------------------------ exemplos de treino (com feedback de tentativas erradas)
_TROCAS = [["ADD", "SUB", "MUL"], ["FDIV", "MOD"], ["MIN", "MAX"], ["LT", "LE", "GT", "GE", "EQ", "NE"], ["AND", "OR"],
           ["LEN", "SUM", "MAXL", "MINL"], ["SORTED", "REV"]]


def quase_certo(r, t):
    """tentativa errada perto da referência: troca de UM operador por outro da mesma aridade/tipo, de uma constante ou de uma
    variável; precisa ser válida e falhar em pelo menos um exemplo visível. -> fb ou None"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    toks = t["tokens"]
    for _ in range(12):
        i = r.randrange(len(toks)); x = toks[i]; novo = None
        grupo = next((g for g in _TROCAS if x in g), None)
        if grupo:
            novo = r.choice([g for g in grupo if g != x])
        elif x in D.CONSTS:
            novo = "C%d" % max(0, min(10, int(x[1:]) + r.choice([-2, -1, 1, 2])))
        elif x[0] in "PIX" and x[1:].isdigit():
            alts = [v for v in toks if v != x and v[0] == x[0] and v[1:].isdigit()]
            novo = r.choice(alts) if alts else None
        if not novo or novo == x:
            continue
        cand = toks[:i] + [novo] + toks[i + 1:]
        if not D.valido(cand, *sig):
            continue
        fb = executar_fb(cand, t)
        if fb["ok"]:
            continue
        return fb
    return None


def executar_fb(cand, t):
    """executa um candidato nos exemplos VISÍVEIS (interpretador) -> {prog, saidas, ok}"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    a = D.analisar(cand, *sig)
    saidas, ok = [], True
    for args, out in t["exemplos"]:
        try:
            v = D.executar(a, args)
        except D.ErroExec:
            v = None
        saidas.append(v)
        esperado = _ast.literal_eval(out)
        if v is None or not (v == esperado and type(v) is type(esperado)):
            ok = False
    return {"prog": list(cand), "saidas": saidas, "ok": ok}


def exemplos_treino(tarefas, semente, p_fb=0.5, p_sem_ped=0.1, p_sem_ex=0.1):
    r = random.Random(semente)
    out = []
    for t in tarefas:
        sp = r.random() < p_sem_ped
        se = (not sp) and r.random() < p_sem_ex
        out.append((codificar_entrada(t, None, sp, se), t["tokens"]))
        if r.random() < p_fb:
            fb = quase_certo(r, t)
            if fb:
                out.append((codificar_entrada(t, fb, sp, se), t["tokens"]))
    return out


# ------------------------------------------------------------------ treino
def treinar(saida, ex_tr, ex_va, *, semente, minutos, min_passos, lote_tam=32, lr=6e-4, warmup=200, aval_cada=250, threads=4, log=print,
            config=None):
    torch.manual_seed(semente); random.seed(semente); torch.set_num_threads(threads)
    m = Prior(**(config or {}))
    opt = torch.optim.AdamW(m.parameters(), lr=lr, weight_decay=0.01)
    r = random.Random(semente)
    os.makedirs(saida, exist_ok=True)
    t0, passo, hist, motivo = time.time(), 0, [], "tempo"
    limite = minutos * 60

    @torch.no_grad()
    def val():
        m.eval(); s = n = 0.0
        for i in range(0, len(ex_va), 64):
            b = ex_va[i:i + 64]
            s += float(perda(m, b)) * len(b); n += len(b)
        return s / max(1, n)

    ordem = sorted(range(len(ex_tr)), key=lambda i: len(ex_tr[i][0]) + len(ex_tr[i][1]))
    lotes = [ordem[i:i + lote_tam] for i in range(0, len(ordem), lote_tam)]
    fila = []
    while True:
        dec = time.time() - t0
        if dec > limite:
            break
        if not fila:
            fila = list(range(len(lotes))); r.shuffle(fila)
        m.train()
        f = min(1.0, (passo + 1) / warmup) * 0.5 * (1 + math.cos(math.pi * min(1.0, dec / limite)))
        for g in opt.param_groups:
            g["lr"] = lr * max(0.05, f)
        l = perda(m, [ex_tr[i] for i in lotes[fila.pop()]])
        opt.zero_grad(); l.backward(); torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0); opt.step(); passo += 1
        if passo % aval_cada == 0:
            ta = time.time()
            pv = val()
            hist.append({"passo": passo, "perda": round(float(l), 4), "perda_val": round(pv, 4), "seg": round(dec, 1), "rss_mb": _rss()})
            log(json.dumps(hist[-1]))
            t0 += time.time() - ta
            if hist[-1]["rss_mb"] > 2000:
                motivo = "memoria"; break
    pv = val()
    hist.append({"passo": passo, "perda_val": round(pv, 4), "fim": motivo})
    caminho = os.path.join(saida, "modelo.pt")
    torch.save({"versao": "lia-e17-prior/1", "config": m.config, "pesos": m.state_dict(), "semente": semente, "passo": passo}, caminho)
    meta = {"passos": passo, "min_passos": min_passos, "motivo": motivo, "valido": passo >= min_passos and motivo == "tempo",
            "perda_val": pv, "parametros": m.n_parametros(), "historico": hist, "sha256": _sha(caminho), "minutos": minutos}
    json.dump(meta, open(os.path.join(saida, "treino.json"), "w"), indent=1)
    return meta


def carregar(caminho):
    d = torch.load(caminho, map_location="cpu", weights_only=True)
    m = Prior(**d["config"]); m.load_state_dict(d["pesos"]); m.eval()
    return m


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _rss():
    for l in open("/proc/self/status"):
        if l.startswith("VmRSS:"):
            return int(l.split()[1]) // 1024
    return 0


# ------------------------------------------------------------------ decodificação restrita
@torch.no_grad()
def amostrar(modelo, t, ids, k, temperatura=1.0, gerador=None):
    """k programas (linha 0 gulosa) por decodificação restrita pelo autômato -> [(tokens, logprob)]"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    auts = [D.Automato(*sig) for _ in range(k)]
    seqs = [[] for _ in range(k)]
    lps = [0.0] * k
    P = len(ids)
    pf = torch.full((k,), P, dtype=torch.long)
    while not all(a.terminado or a.invalido for a in auts):
        x = torch.tensor([ids + [dsl(tk) for tk in s] + [0] * (max(len(z) for z in seqs) - len(s)) for s in seqs])
        pad = torch.zeros_like(x, dtype=torch.bool)
        for b, s in enumerate(seqs):
            pad[b, P + len(s):] = True
        lg = modelo(x, pf, pad)
        for b, a in enumerate(auts):
            if a.terminado or a.invalido:
                continue
            perm = a.permitidos()
            if not perm:
                a.invalido = True; continue
            idx = torch.tensor([D.IDX[p] for p in perm])
            l = torch.log_softmax(lg[b, P - 1 + len(seqs[b]), idx], -1)
            if b == 0 or temperatura <= 0:
                j = int(l.argmax())
            else:
                j = int(torch.multinomial(torch.softmax(l / temperatura, -1), 1, generator=gerador))
            tok = perm[j]; lps[b] += float(l[j])
            a.consumir(tok); seqs[b].append(tok)
            if len(ids) + len(seqs[b]) >= CTX - 1:
                a.invalido = True
    return [(s, lp) for s, lp, a in zip(seqs, lps, auts) if a.terminado]


def propositor(modelo, k=4, temperatura=1.0, sem_pedido=False, sem_exemplos=False, sem_feedback=False, semente=1, medir_fb=None):
    """a cada chamada: k programas condicionados ao feedback atual (ou ao estado inicial, na ablação sem_feedback).
    medir_fb (dict opcional): na 1ª chamada com feedback de cada tarefa, compara o programa guloso COM e SEM o feedback."""
    chamadas = {}

    def prop(t, fb):
        c = chamadas.get(t["id"], 0); chamadas[t["id"]] = c + 1
        g = torch.Generator().manual_seed(int(hashlib.sha256(("%s|%s|%d" % (semente, t["id"], c)).encode()).hexdigest()[:12], 16))
        ids = codificar_entrada(t, fb, sem_pedido, sem_exemplos, sem_feedback)
        outs = amostrar(modelo, t, ids, k, temperatura, g)
        if medir_fb is not None and fb is not None and not sem_feedback and t["id"] not in medir_fb:
            sem = amostrar(modelo, t, codificar_entrada(t, None, sem_pedido, sem_exemplos), 1, 0.0)
            medir_fb[t["id"]] = {"muda": (sem[0][0] if sem else None) != (outs[0][0] if outs else None)}
        vistos, res = set(), []
        for s, lp in outs:
            if tuple(s) not in vistos:
                vistos.add(tuple(s)); res.append(s)
        return res
    return prop

"""E21: pontuação por buraco de expressão — gen (gerador E18), EXPR-net (rede nova, com traço de execução) e CONT (contagem).

Papéis de buraco compartilhados entre esboços (E21.md §3). Traço de um candidato = execução do programa parcial (esboço com o
candidato no buraco i e um CONTEXTO nos demais buracos) nos exemplos VISÍVEIS: saída obtida (ou erro), esperada e igualdade.
"""
import ast as _ast, copy, math, random, time
from collections import Counter, defaultdict

import torch
import torch.nn as nn
import torch.nn.functional as F

from . import e17_dsl as D
from . import e17_modelo as M17
from . import e18_modelo as M
from . import e20_pecas as P
from . import e21_buracos as H

VERSAO = "lia-e21-pontuar/1"
PAPEIS = ["pre.init", "acum.init", "laco.lista", "guarda.cond", "acum.upd", "mapa.item", "conta.chave", "conta.valor",
          "posif.cond", "posif.ret", "ret"]
EXTRA = PAPEIS + ["c:acum", "c:mapa", "c:conta", "m:guarda", "m:pos_if", "m:pre_var", "<igual>", "<dif>"]
VT = M17.V + len(EXTRA)
NEG_TREINO = 15


def x_(nome):
    return M17.V + EXTRA.index(nome)


def papeis(chave):
    """papel de cada buraco do esboço `chave` = (corpo, mods)"""
    from . import e20_tarefas as E
    corpo, mods = chave
    sk = E.ESBOCOS[chave]
    out, fase = [], "pre"
    for j, s in enumerate(sk):
        if s == "FOR":
            fase = "laco"
        if fase == "laco" and s == "}" and not _dentro_laco(sk, j):
            fase = "pos"
        if not s.startswith("<"):
            continue
        ant = sk[j - 1]
        if fase == "pre":
            out.append("pre.init" if ("pre_var" in mods and ant == "I1" and not out) else "acum.init")
        elif fase == "laco":
            if ant == "IN_":
                out.append("laco.lista")
            elif ant == "IF":
                out.append("guarda.cond")
            else:
                out.append({"acum": "acum.upd", "mapa": "mapa.item"}.get(corpo) or
                           ("conta.chave" if ant == "D1" else "conta.valor"))
        else:
            if ant == "IF":
                out.append("posif.cond")
            elif sk[j - 2] == "{":
                out.append("posif.ret")
            else:
                out.append("ret")
    return out


def _dentro_laco(sk, j):
    """o '}' em j fecha o bloco do FOR? (False = fecha o laço)"""
    ini = sk.index("FOR")
    prof = 0
    for k in range(ini, j + 1):
        if sk[k] == "{":
            prof += 1
        elif sk[k] == "}":
            prof -= 1
    return prof > 0


# ------------------------------------------------------------------ traço
def traco(t, sig, sk, ctx, i, cand, exemplos=None):
    """-> [(saida|None, esperado, igual)] ou None se o programa parcial é inválido"""
    prog = H.montar(sk, ctx[:i] + [cand] + ctx[i + 1:])
    if len(prog) > D.LIM.max_tokens or not D.valido(prog, *sig):
        return None
    a = D.analisar(prog, *sig)
    out = []
    for args, o in (exemplos if exemplos is not None else t["exemplos"]):
        esp_ = _ast.literal_eval(o) if isinstance(o, str) else o
        try:
            v = D.executar(a, args)
        except D.ErroExec:
            v = None
        out.append((v, esp_, v is not None and v == esp_ and type(v) is type(esp_)))
    return out


def acertos(tr):
    return 0 if tr is None else sum(1 for _, _, ok in tr if ok)


# ------------------------------------------------------------------ gen: logprob do gerador E18 no buraco
@torch.no_grad()
def logp_gen(modelo, ids, sig, sk, ctx, i, cands, bloco=64):
    pre = []
    k = 0
    for s in sk:
        if s.startswith("<"):
            if k == i:
                break
            pre += ctx[k]; k += 1
        else:
            pre.append(s)
    a0 = D.Automato(*sig)
    for tok in pre:
        a0.consumir(tok)
    if len(ids) + len(pre) + max(len(c) for c in cands) >= M.CTX - 1:
        return [-1e9] * len(cands)
    # o contrato é prefixo bidirecional; os tokens do programa antes do buraco são causais (passo a passo, como na decodificação)
    kv1, lg1 = M._prefixo(modelo, ids)
    p_ = len(ids)
    for x in pre:
        lg1, kv1 = M._passo(modelo, kv1, torch.tensor([M.dsl(x)]), p_)
        p_ += 1
    pref = ids + pre
    out = []
    for ini in range(0, len(cands), bloco):
        ch = cands[ini:ini + bloco]
        B, L = len(ch), max(len(c) for c in ch)
        kvs = [(x.expand(B, -1, -1, -1).contiguous(), y.expand(B, -1, -1, -1).contiguous()) for x, y in kv1]
        lg = lg1.expand(B, -1)
        auts = {(): a0}                      # autômato por prefixo do candidato (prefixos repetidos não são recopiados)
        lps = [0.0] * B
        pos = len(pref)
        for j in range(L):
            prox = []
            for b, c in enumerate(ch):
                if j < len(c) and lps[b] > -1e8:
                    pk = tuple(c[:j])
                    a = auts[pk]
                    perm = a.permitidos()
                    if c[j] not in perm:
                        lps[b] = -1e9
                    else:
                        idx = torch.tensor([D.IDX[p] for p in perm])
                        lps[b] += float(torch.log_softmax(lg[b, idx], -1)[perm.index(c[j])])
                        nk = pk + (c[j],)
                        if nk not in auts and j + 1 < len(c):
                            a2 = copy.deepcopy(a); a2.consumir(c[j]); auts[nk] = a2
                prox.append(M.dsl(c[j]) if j < len(c) else M.dsl("}"))
            if j < L - 1:
                lg, kvs = M._passo(modelo, kvs, torch.tensor(prox), pos)
                pos += 1
        out += lps
    return out


# ------------------------------------------------------------------ EXPR-net
def seq_candidato(papel, chave, cand, tr):
    corpo, mods = chave
    s = [x_(papel), x_("c:" + corpo)] + [x_("m:" + m) for m in mods]
    s += [M.dsl(x) for x in cand][:24]
    if tr is not None:
        for v, e, ok in tr:
            s.append(M.esp("<ex>"))
            s += [M._h(w) for w in M.valor_toks(e)][:8]
            s.append(M.esp("<->"))
            s += [M.esp("<erro>")] if v is None else [M._h(w) for w in M.valor_toks(v)][:8]
            s.append(x_("<igual>" if ok else "<dif>"))
    return s


class ExprNet(nn.Module):
    """dois codificadores (contrato; candidato) + MLP sobre [c, v, c*v] -> escalar"""

    def __init__(self, d=128, camadas=2, cabecas=4):
        super().__init__()
        self.emb = nn.Embedding(VT, d); self.pos = nn.Embedding(M17.CTX, d)

        def enc():
            return nn.TransformerEncoder(nn.TransformerEncoderLayer(d, cabecas, 2 * d, 0.1, batch_first=True, norm_first=True),
                                         camadas, enable_nested_tensor=False)
        self.enc_c, self.enc_v = enc(), enc()
        self.ln_c, self.ln_v = nn.LayerNorm(d), nn.LayerNorm(d)
        self.mlp = nn.Sequential(nn.Linear(3 * d, d), nn.GELU(), nn.Linear(d, 1))

    def _pool(self, enc, ln, x, pad):
        h = self.emb(x) + self.pos(torch.arange(x.shape[1])[None])
        h = enc(h, src_key_padding_mask=pad)
        m = (~pad).float()[..., None]
        return ln((h * m).sum(1) / m.sum(1).clamp(min=1))

    def ctx(self, x, pad):
        return self._pool(self.enc_c, self.ln_c, x, pad)

    def cand(self, x, pad):
        return self._pool(self.enc_v, self.ln_v, x, pad)

    def score(self, c, v):
        return self.mlp(torch.cat([c, v, c * v], -1)).squeeze(-1)


def _lote(seqs):
    return P._lote(seqs)


def codificar_cands(net, seqs, bloco=128):
    """codifica candidatos em blocos ordenados por comprimento (menos preenchimento) e devolve na ordem original"""
    ordem = sorted(range(len(seqs)), key=lambda k: len(seqs[k]))
    partes = []
    for ini in range(0, len(ordem), bloco):
        ix = ordem[ini:ini + bloco]
        x, pad = _lote([seqs[k] for k in ix])
        partes.append(net.cand(x, pad))
    v = torch.cat(partes, 0)
    inv = torch.empty(len(ordem), dtype=torch.long)
    inv[torch.tensor(ordem)] = torch.arange(len(ordem))
    return v[inv]


def entrada_ctx(t, sem_exemplos=False):
    return P.entrada(t, sem_exemplos)


@torch.no_grad()
def pontuar_net(net, t, chave, i, cands, trs, sem_exemplos=False, bloco=512):
    """trs: traços (ou None) por candidato; sem_exemplos remove exemplos do contrato e o traço"""
    x, pad = _lote([entrada_ctx(t, sem_exemplos)])
    c = net.ctx(x, pad)
    pp = papeis(chave)[i]
    out = []
    for ini in range(0, len(cands), bloco):
        seqs = [seq_candidato(pp, chave, cd, None if sem_exemplos else tr) for cd, tr in zip(cands[ini:ini + bloco], trs[ini:ini + bloco])]
        v = codificar_cands(net, seqs)
        out += [float(s) for s in net.score(c.expand(len(seqs), -1), v)]
    return out


def _l(a):
    return a.tolist() if hasattr(a, "tolist") else list(a)


def treinar_net(dados, semente, epocas=3, lote=6, p_sem_ex=0.15, log=print):
    """dados: buracos {"id", "ctx", "ctx_se", "seqs", "corte", "rot"}; lote = nº de TAREFAS (contrato codificado 1 vez por tarefa)"""
    torch.manual_seed(semente); r = random.Random(semente)
    por = {}
    for h in dados:
        por.setdefault(h["id"], []).append(h)
    tarefas = sorted(por)
    net = ExprNet(); opt = torch.optim.AdamW(net.parameters(), 1e-3, weight_decay=0.01)
    passos_tot = epocas * math.ceil(len(tarefas) / lote)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=passos_tot)
    t0, passos = time.time(), 0
    for ep in range(epocas):
        r.shuffle(tarefas); tot, nb = 0.0, 0
        net.train()
        for ini in range(0, len(tarefas), lote):
            bt = tarefas[ini:ini + lote]
            se = [r.random() < p_sem_ex for _ in bt]
            xc, pc = _lote([_l(por[k][0]["ctx_se"] if s_ else por[k][0]["ctx"]) for k, s_ in zip(bt, se)])
            c = net.ctx(xc, pc)
            seqs, dono, grupo, rot = [], [], [], []
            g = 0
            for k, (tid, s_) in enumerate(zip(bt, se)):
                for h in por[tid]:
                    for sq, ct, y in zip(h["seqs"], h["corte"], h["rot"]):
                        seqs.append(_l(sq[:ct] if s_ else sq)); dono.append(k); grupo.append(g); rot.append(y)
                    g += 1
            v = codificar_cands(net, seqs)
            sc = net.score(c[torch.tensor(dono)], v)
            gt, rot_t = torch.tensor(grupo), torch.tensor(rot, dtype=torch.bool)
            neg_inf = torch.full((g,), -1e9)
            lse_all = neg_inf.clone().scatter_reduce(0, gt, sc, "amax")
            # logsumexp por grupo, estável
            ex = torch.exp(sc - lse_all[gt])
            z_all = torch.zeros(g).index_add(0, gt, ex)
            z_pos = torch.zeros(g).index_add(0, gt, ex * rot_t.float())
            perda = (torch.log(z_all) - torch.log(z_pos.clamp(min=1e-30))).mean()
            opt.zero_grad(); perda.backward(); opt.step(); sch.step(); passos += 1; tot += float(perda.detach()) * g; nb += g
        log("época %d perda %.4f %.0fs" % (ep + 1, tot / max(1, nb), time.time() - t0))
    net.eval()
    return net, {"buracos": len(dados), "tarefas": len(tarefas), "passos": passos, "segundos": round(time.time() - t0, 1)}


def corte_sem_traco(chave, cand):
    return 2 + len(chave[1]) + min(len(cand), 24)


# ------------------------------------------------------------------ CONT: contagem por papel + λ·acertos do traço
class Cont:
    def __init__(self, buracos_ref, lam=0.0):
        """buracos_ref: iterável de (papel, tokens_da_expressão_da_referência)"""
        self.tok = defaultdict(Counter); self.n = Counter(); self.comp = defaultdict(Counter); self.lam = lam
        self.vocab = set()
        for papel, e in buracos_ref:
            self.tok[papel].update(e); self.n[papel] += len(e); self.comp[papel][min(len(e), 30)] += 1
            self.vocab |= set(e)
        self.V = max(1, len(self.vocab)) + 1

    def logp(self, papel, cand):
        lp = sum(math.log((self.tok[papel][x] + 1) / (self.n[papel] + self.V)) for x in cand)
        nc = sum(self.comp[papel].values())
        return lp + math.log((self.comp[papel][min(len(cand), 30)] + 1) / (nc + 31))

    def score(self, papel, cand, tr, sem_exemplos=False):
        return self.logp(papel, cand) + (0.0 if sem_exemplos else self.lam * acertos(tr))

    def estado(self):
        return {"tok": {k: dict(v) for k, v in self.tok.items()}, "n": dict(self.n),
                "comp": {k: {str(a): b for a, b in v.items()} for k, v in self.comp.items()}, "V": self.V, "lam": self.lam}

    @classmethod
    def de_estado(cls, s):
        c = cls([], s["lam"])
        c.tok = defaultdict(Counter, {k: Counter(v) for k, v in s["tok"].items()}); c.n = Counter(s["n"])
        c.comp = defaultdict(Counter, {k: Counter({int(a): b for a, b in v.items()}) for k, v in s["comp"].items()}); c.V = s["V"]
        return c

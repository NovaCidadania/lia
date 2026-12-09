"""E22: políticas de busca com ORÇAMENTO UNIFICADO de execuções e decomposição das falhas.

Toda execução de um programa completo nos exemplos visíveis conta 1 no orçamento T, venha ela de uma verificação ou de uma
sondagem (no E21 a sondagem de um buraco já era a execução de um programa completo, montado com o contexto dos demais
buracos, e não entrava no orçamento — por isso o E21 não comparava custos iguais). O primeiro programa que passa em todos
os visíveis é aceito; sucesso = equivalente à referência em 300 entradas novas (semente "e22-aval|id"). Repetir um programa
já executado pelo mesmo sistema não conta de novo.

Políticas (todas sobre o mesmo fluxo e os mesmos esboços do pontuador estrutural):
  * estatica: a ordem do E21 (soma do escore estrutural e dos escores por buraco, feixe por esboço), sem retorno da execução;
  * hibrida(λ, μ, m, R): por esboço, executa o programa guloso; em cada rodada sonda os m melhores candidatos de cada buraco
    pelo gerador, com os demais buracos no contexto atual; o escore ajustado é gen + λ·Δacertos (+ μ·Δexpr, só se o C2
    passar); o contexto passa ao argmax ajustado e a rodada se repete (R rodadas, traço iterativo); depois executa a
    ordem do feixe sobre os escores ajustados;
  * expr(m, R): a mesma rotina com a EXPR-net no lugar do gerador — sondagens na ordem da EXPR-net sem traço e escore =
    EXPR-net com o traço da sondagem (candidatos não sondados ficam depois de todos os sondados).
A referência só é lida em `correto`, na cobertura e nos diagnósticos marcados "vazamento".
"""
import ast as _ast, heapq, random, time

import torch
import torch.nn.functional as Fn

from . import e17_dsl as D
from . import e18_contrato as K
from . import e18_modelo as M
from . import e20_busca as S20
from . import e20_pecas as P
from . import e20_tarefas as E
from . import e18_tarefas as T
from . import e21_buracos as H
from . import e21_busca as B21
from . import e21_pontuar as Q

VERSAO = "lia-e22-busca/1"
S_ESBOCOS = 3
FEIXE_PROG = 300
ORCAMENTOS = (10, 50, 100, 300)
T_PRIMARIO = 300
PRAZO_S = 60.0          # teto de tempo por sistema e tarefa (inclui materializar o fluxo dos esboços que ele visita)


class Aceito(Exception):
    pass


class Esgotado(Exception):
    pass


class Executor:
    """cache por tarefa (programa -> (passa, acertos, traço)); a contagem é por sistema (Orcamento)"""

    def __init__(self, t):
        self.t = t
        self.cache = {}
        self.exs = [(args, _ast.literal_eval(o) if isinstance(o, str) else o) for args, o in t["exemplos"]]

    def rodar(self, toks):
        k = tuple(toks)
        if k not in self.cache:
            a = D.analisar(toks, *B21.sig_de(self.t))
            tr = []
            for args, esp in self.exs:
                try:
                    v = D.executar(a, args)
                except D.ErroExec:
                    v = None
                tr.append((v, esp, v is not None and v == esp and type(v) is type(esp)))
            self.cache[k] = (S20.passa_visiveis(self.t, toks), sum(ok for _, _, ok in tr), tr)
        return self.cache[k]


class Orcamento:
    def __init__(self, ex, T, prazo=PRAZO_S):
        self.ex, self.T, self.n, self.vistos, self.aceito = ex, T, 0, {}, None
        self.t0, self.prazo, self.estourou = time.time(), prazo, False

    def executar(self, toks):
        """-> (acertos, traço); levanta Aceito/Esgotado"""
        k = tuple(toks)
        if k in self.vistos:
            return self.vistos[k]
        if self.n >= self.T:
            raise Esgotado()
        if time.time() - self.t0 > self.prazo:
            self.estourou = True
            raise Esgotado()
        self.n += 1
        passa, ac, tr = self.ex.rodar(toks)
        self.vistos[k] = (ac, tr)
        if passa:
            self.aceito = (self.n, list(toks))
            raise Aceito()
        return ac, tr


def valido(fl, toks):
    """validade pelo autômato, com cache por tarefa (compartilhado entre sistemas: não é execução nem orçamento)"""
    c = fl.__dict__.setdefault("_valido", {})
    k = tuple(toks)
    if k not in c:
        c[k] = len(toks) <= D.LIM.max_tokens and D.valido(toks, *fl.sig)
    return c[k]


def correto(t, toks):
    return T.equivalente(toks, t["tokens"], B21.sig_de(t), random.Random("e22-aval|" + t["id"]))



# ------------------------------------------------------------------ logprob do gerador por buraco (rápido, igual ao E21)
@torch.no_grad()
def _bloco(modelo, kvs, x, pos0):
    """x [B, L] (ids) depois do prefixo em cache: causal dentro do bloco, atenção completa ao prefixo -> logits [B, L, V], kvs"""
    B_, L = x.shape
    P_ = kvs[0][0].shape[2]
    h = modelo.emb(x) + modelo.pos(torch.arange(pos0, pos0 + L))[None]
    mask = torch.ones(L, P_ + L, dtype=torch.bool)
    mask[:, P_:] = torch.tril(torch.ones(L, L, dtype=torch.bool))
    novos = []
    for bl, (K_, V_) in zip(modelo.blocos, kvs):
        b, t, d = h.shape
        q, k, v = bl.qkv(bl.ln1(h)).view(b, t, 3, bl.h, d // bl.h).permute(2, 0, 3, 1, 4)
        K2, V2 = torch.cat([K_.expand(b, -1, -1, -1), k], 2), torch.cat([V_.expand(b, -1, -1, -1), v], 2)
        a = Fn.scaled_dot_product_attention(q, K2, V2, attn_mask=mask)
        h = h + bl.proj(a.transpose(1, 2).reshape(b, t, d))
        h = h + bl.mlp(bl.ln2(h))
        novos.append((K2, V2))
    return modelo.saida(modelo.ln(h)), novos


_PREF = {}


@torch.no_grad()
def logp_gen(modelo, ids, sig, sk, ctx, i, cands, bloco=128):
    """o mesmo valor de e21_pontuar.logp_gen (conferido no teste), sem refazer o prefixo nem passo a passo"""
    pre, k = [], 0
    for s_ in sk:
        if s_.startswith("<"):
            if k == i:
                break
            pre += ctx[k]; k += 1
        else:
            pre.append(s_)
    if not cands:
        return []
    if len(ids) + len(pre) + max(len(c) for c in cands) >= M.CTX - 1:
        return [-1e9] * len(cands)
    kp = (id(modelo), tuple(ids))
    if kp not in _PREF:
        _PREF.clear()
        _PREF[kp] = M._prefixo(modelo, ids)
    kv, lg0 = _PREF[kp]
    if pre:
        lgp, kv = _bloco(modelo, kv, torch.tensor([[M.dsl(x) for x in pre]]), len(ids))
        lg0 = lgp[:, -1]
    a0 = D.Automato(*sig)
    for tok in pre:
        a0.consumir(tok)
    auts, perms = {(): a0}, {}
    out = []
    pos0 = len(ids) + len(pre)
    for ini in range(0, len(cands), bloco):
        ch = cands[ini:ini + bloco]
        L = max(len(c) for c in ch)
        x = torch.tensor([[M.dsl(c[j]) if j < len(c) else M.dsl("}") for j in range(L - 1)] for c in ch]) if L > 1 else None
        lgs = _bloco(modelo, kv, x, pos0)[0] if x is not None else None
        ls = torch.log_softmax  # noqa
        for b, c in enumerate(ch):
            lp = 0.0
            for j in range(len(c)):
                pk = tuple(c[:j])
                if pk not in auts:
                    a2 = auts[pk[:-1]].copia(); a2.consumir(pk[-1]); auts[pk] = a2
                if pk not in perms:
                    perms[pk] = auts[pk].permitidos()
                perm = perms[pk]
                if c[j] not in perm:
                    lp = -1e9
                    break
                lg = lg0[0] if j == 0 else lgs[b, j - 1]
                idx = torch.tensor([D.IDX[p] for p in perm])
                lp += float(torch.log_softmax(lg[idx], -1)[perm.index(c[j])])
            out.append(lp)
    return out


# ------------------------------------------------------------------ escores por buraco (cache por tarefa)
class Pontuadores:
    """gen (logprob do E18, contexto guloso, como o A0 do E21), cont (contagem por papel), centro, uniforme, expr (EXPR-net)"""

    def __init__(self, fl):
        self.fl, self.c = fl, {}

    def lista(self, chave, lista):
        return self.fl.de(chave)[lista]

    def escores(self, tipo, obj, chave, i, lista="cands"):
        k = (tipo, id(obj), chave, i, lista)
        if k in self.c:
            return self.c[k]
        f = self.fl.de(chave)
        cs = f[lista][i]
        t = self.fl.t
        if tipo == "gen":
            ids = M.codificar(K.contrato_de(t, "parser"), t, None)
            v = logp_gen(obj, ids, self.fl.sig, f["sk"], f["gul"], i, cs)
        elif tipo == "cont":
            pp = Q.papeis(chave)[i]
            v = [obj.logp(pp, c) for c in cs]
        elif tipo == "centro":
            v = [float(f["freq"][i].get(tuple(c), 0)) for c in cs]
        elif tipo == "uniforme":
            v = [0.0] * len(cs)
        elif tipo == "expr0":                                    # EXPR-net sem traço (ordem das sondagens do braço expr)
            v = Q.pontuar_net(obj, t, chave, i, cs, [None] * len(cs), False)
        else:
            raise ValueError(tipo)
        self.c[k] = v
        return v


def ordem_esbocos(t, estrut, r):
    tipo = estrut[0]
    if tipo == "pecas":
        lp = P.logp_pecas(estrut[1], t, False)
    else:
        lp = estrut[1].logp(t, False)
    se = {ch: P.score_estrutural(lp, ch) for ch in E.ESBOCOS}
    return sorted(E.ESBOCOS, key=lambda ch: (-se[ch], r.random())), se


def _feixe(listas, largura, r):
    """top-`largura` combinações por soma (exato para soma de termos independentes), k-melhores por heap.
    Empates dentro de cada lista em ordem aleatória fixa (como no E21)."""
    parc = [(0.0, ())]
    for lst in listas:
        lst = sorted(lst, key=lambda x: (-x[0], r.random()))[:largura]
        if not lst:
            return []
        heap = [(-(parc[0][0] + lst[0][0]), 0, 0)]
        vist = {(0, 0)}
        out = []
        while heap and len(out) < largura:
            s_, a, b = heapq.heappop(heap)
            out.append((-s_, parc[a][1] + (lst[b][1],)))
            for a2, b2 in ((a + 1, b), (a, b + 1)):
                if a2 < len(parc) and b2 < len(lst) and (a2, b2) not in vist:
                    vist.add((a2, b2))
                    heapq.heappush(heap, (-(parc[a2][0] + lst[b2][0]), a2, b2))
        parc = out
    return parc


def _fase_feixe(fl, orc, esbocos, ajuste, base, r, lista):
    """executa a ordem do feixe sobre escores por buraco `ajuste[ch][i][j]`"""
    progs = []
    for ch in esbocos:
        f = fl.de(ch)
        listas = [[(s, j) for j, s in enumerate(ajuste[ch][i])] for i in range(len(f[lista]))]
        for s, comb in _feixe(listas, FEIXE_PROG, r):
            progs.append((base[ch] + s, ch, comb))
    progs.sort(key=lambda x: (-x[0], r.random()))
    for s, ch, comb in progs:
        f = fl.de(ch)
        toks = H.montar(f["sk"], [f[lista][i][j] for i, j in enumerate(comb)])
        if valido(fl, toks):
            orc.executar(toks)


def _esbocos(fl, ordem, S, fixo):
    if fixo is not None:
        return [fixo] if fl.de(fixo) is not None else []
    out = []
    for ch in ordem:
        if len(out) >= S:
            break
        if fl.de(ch) is not None:
            out.append(ch)
    return out


def _resultado(t, orc, ordem, esbocos):
    suc = correto(t, orc.aceito[1]) if orc.aceito else False
    res = {}
    for o in ORCAMENTOS:
        ok = orc.aceito is not None and orc.aceito[0] <= o
        res["b%d" % o] = {"aceitou": ok, "sucesso": bool(ok and suc), "execucoes": orc.aceito[0] if ok else min(orc.n, o)}
    res["top1"] = [ordem[0][0], list(ordem[0][1])] if ordem else None
    res["prazo_estourado"] = orc.estourou
    res["visitados"] = len(esbocos)
    return res


def estatica(fl, ex, pont, ordem, base, tipo, obj, S=S_ESBOCOS, fixo=None, lista="cands", T_=max(ORCAMENTOS), semente=""):
    r = random.Random(B21.sem("e22-busca", fl.t["id"], semente))
    orc = Orcamento(ex, T_)
    esb = _esbocos(fl, ordem, S, fixo)
    ajuste = {ch: [pont.escores(tipo, obj, ch, i, lista) for i in range(len(fl.de(ch)[lista]))] for ch in esb}
    b = {ch: (0.0 if fixo is not None else base[ch]) for ch in esb}
    try:
        _fase_feixe(fl, orc, esb, ajuste, b, r, lista)
    except (Aceito, Esgotado):
        pass
    return _resultado(fl.t, orc, ordem, esb)


def _montar_ctx(f, ctx, i=None, j=None):
    es = [f["cands"][k][x] for k, x in enumerate(ctx)]
    if i is not None:
        es[i] = f["cands"][i][j]
    return H.montar(f["sk"], es)


def iterativa(fl, ex, pont, ordem, base, prior, lam, m, R, S=S_ESBOCOS, fixo=None, mu=0.0, net=None, semente="",
              modo="hibrida"):
    """modo "hibrida": prior = ("gen", modelo) | ("cont", Cont); ajuste = prior + λ·Δacertos/n (+ μ·Δexpr com a EXPR-net `net`).
    modo "expr": ajuste = EXPR-net `net` com o traço da sondagem (sondados antes de não sondados); `prior` só ordena as
    sondagens e dá o contexto inicial: ("expr0", net) no braço X (a rede sozinha); ("gen", modelo) no diagnóstico XG."""
    t = fl.t
    r = random.Random(B21.sem("e22-busca", t["id"], semente))
    orc = Orcamento(ex, max(ORCAMENTOS))
    esb = _esbocos(fl, ordem, S, fixo)
    n_vis = max(1, len(t["exemplos"]))
    ajuste = {}
    b = {ch: (0.0 if fixo is not None else base[ch]) for ch in esb}
    try:
        for ch in esb:
            f = fl.de(ch)
            nb = len(f["cands"])
            g = [pont.escores(prior[0], prior[1], ch, i) for i in range(nb)]
            ctx = [max(range(len(g[i])), key=lambda j: (g[i][j], -j)) for i in range(nb)]
            adj = [[(-1e6 + x) if modo == "expr" else x for x in gi] for gi in g]
            for rodada in range(R):
                p0 = _montar_ctx(f, ctx)
                ac0, tr0 = orc.executar(p0) if valido(fl, p0) else (0, None)
                novo = list(ctx)
                for i in range(nb):
                    sond, trs = [], []
                    for j in sorted(range(len(g[i])), key=lambda j: (-g[i][j], j)):
                        if len(sond) >= m:
                            break
                        if j == ctx[i]:
                            continue
                        prog = _montar_ctx(f, ctx, i, j)
                        if not valido(fl, prog):
                            continue
                        ac, tr = orc.executar(prog)
                        sond.append((j, ac)); trs.append(tr)
                    if modo == "expr":
                        js = [j for j, _ in sond] + ([ctx[i]] if tr0 is not None else [])
                        tt = trs + ([tr0] if tr0 is not None else [])
                        if js:
                            v = Q.pontuar_net(net if net is not None else prior[1], t, ch, i, [f["cands"][i][j] for j in js], tt, False)
                            for j, s in zip(js, v):
                                adj[i][j] = s
                    else:
                        adj[i] = list(g[i])
                        for j, ac in sond:
                            adj[i][j] = g[i][j] + lam * (ac - ac0) / n_vis
                        if mu and net is not None and sond and tr0 is not None:
                            js = [ctx[i]] + [j for j, _ in sond]
                            v = Q.pontuar_net(net, t, ch, i, [f["cands"][i][j] for j in js], [tr0] + trs, False)
                            for j, s in zip(js[1:], v[1:]):
                                adj[i][j] += mu * (s - v[0])
                    novo[i] = max(range(len(adj[i])), key=lambda j: (adj[i][j], -j))
                if novo == ctx:
                    break
                ctx = novo
            ajuste[ch] = adj
        _fase_feixe(fl, orc, esb, ajuste, b, r, "cands")
    except (Aceito, Esgotado):
        pass
    return _resultado(t, orc, ordem, esb)


# ------------------------------------------------------------------ diagnóstico com VAZAMENTO (teto; lê a referência)
def diag_ref(fl, ex, pont, tipo, obj):
    """no esboço da referência, com os DEMAIS buracos da referência como contexto (gen: buracos anteriores; expr: traço):
    -> {buracos_certos, buracos, composto_ok}. composto_ok = o programa com o argmax de cada buraco é equivalente.
    Não é capacidade de produção: o contexto vem da referência."""
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    f = fl.de(ch) if ch is not None else None
    if f is None:
        return None
    sk, ref = f["sk"], H.buracos(f["sk"], t["tokens"])
    esc = []
    for i, cs in enumerate(f["cands"]):
        if tipo == "gen":
            ids = M.codificar(K.contrato_de(t, "parser"), t, None)
            v = logp_gen(obj, ids, fl.sig, sk, ref, i, cs)
        else:
            trs = []
            for c in cs:
                prog = H.montar(sk, ref[:i] + [c] + ref[i + 1:])
                trs.append(ex.rodar(prog)[2] if valido(fl, prog) else None)
            v = Q.pontuar_net(obj, t, ch, i, cs, trs, False)
        esc.append(cs[max(range(len(cs)), key=lambda j: (v[j], -j))])
    prog = H.montar(sk, esc)
    ok = valido(fl, prog) and (prog == t["tokens"] or correto(t, prog))
    return {"buracos_certos": sum(a == b for a, b in zip(esc, ref)), "buracos": len(ref), "composto_ok": bool(ok)}

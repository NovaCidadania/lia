"""E21: fluxo comum materializado sob demanda + busca por esboço/feixe + diagnósticos (esqueleto fornecido, componentes,
contrafactual). A referência (`tokens`) só é lida pela verificação e pelos diagnósticos marcados como tal."""
import ast as _ast, hashlib, random, re
from collections import Counter

import torch

from . import e17_dsl as D
from . import e18_contrato as K
from . import e18_modelo as M
from . import e18_tarefas as T
from . import e19_ranking as Rk
from . import e20_busca as S20
from . import e20_pecas as P
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e21_pontuar as Q

VERSAO = "lia-e21-busca/1"
K_FLUXO, S_ESBOCOS, FEIXE = 12, 3, 64
ORCAMENTOS = (10, 50)


def sem(*xs):
    return int(hashlib.sha256("|".join(map(str, xs)).encode()).hexdigest()[:12], 16)


def sig_de(t):
    return (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])


class Fluxo:
    """fluxo comum de uma tarefa: por esboço, 12 preenchimentos do E18 s1 (esboço imposto) e candidatos por buraco.
    Não lê t["tokens"]. Traços em cache por (esboço, buraco, candidato, contexto, exemplos)."""

    def __init__(self, gerador, t):
        self.g, self.t, self.sig = gerador, t, sig_de(t)
        self.ids = M.codificar(K.contrato_de(t, "parser"), t, None)
        self.esb, self._tr = {}, {}
        self.sondagens = 0

    def de(self, chave):
        if chave not in self.esb:
            sk = E.ESBOCOS[chave]
            g = torch.Generator().manual_seed(sem("e21-fluxo", self.t["id"], chave) % (2 ** 63))
            fills = S20.preencher(self.g, self.t, self.ids, sk, K_FLUXO, 1.0, g)
            cs = H.candidatos(self.t, sk, fills)
            if cs is None:
                self.esb[chave] = None
            else:
                hs = [H.buracos(sk, f) for f in fills]
                freq = [Counter(tuple(h[i]) for h in hs) for i in range(len(cs))]
                self.esb[chave] = {"sk": sk, "cands": cs, "gul": hs[0], "freq": freq}
        return self.esb[chave]

    def tracos(self, chave, i, ctx=None, exemplos=None, rotulo="gul"):
        """traços de todos os candidatos do buraco i (contexto: guloso, ou o dado)"""
        f = self.de(chave)
        ctx = f["gul"] if ctx is None else ctx
        k = (chave, i, rotulo, None if exemplos is None else "x")
        if k not in self._tr:
            self._tr[k] = [Q.traco(self.t, self.sig, f["sk"], ctx, i, c, exemplos) for c in f["cands"][i]]
            self.sondagens += len(f["cands"][i])
        return self._tr[k]


# ------------------------------------------------------------------ sistemas
CACHE = {}        # escores por (pontuador, tarefa, fluxo, esboço, buraco, contexto); limpar a cada tarefa (limpar_cache)


def limpar_cache():
    CACHE.clear()


class Sistema:
    """estrut: ("pecas", modelo) | ("nb", NB) | ("aleatorio",); expr: ("gen", modelo) | ("net", ExprNet) | ("cont", Cont) |
    ("centro",) | ("uniforme",)"""

    def __init__(self, nome, estrut, expr, sem_ex=False):
        self.nome, self.estrut, self.expr, self.sem_ex = nome, estrut, expr, sem_ex
        self._cache = {}

    def estrutural(self, t):
        tipo = self.estrut[0]
        if tipo == "aleatorio":
            return {ch: 0.0 for ch in E.ESBOCOS}
        lp = P.logp_pecas(self.estrut[1], t, self.sem_ex) if tipo == "pecas" else self.estrut[1].logp(t, self.sem_ex)
        return {ch: P.score_estrutural(lp, ch) for ch in E.ESBOCOS}

    def buraco(self, fl, chave, i, ctx=None, rotulo="gul", t_ex=None):
        """escores dos candidatos do buraco i. t_ex: tarefa cujos exemplos entram no pontuador (diagnóstico 'trocados')"""
        tipo = self.expr[0]
        dono = (tipo, id(self.expr[1]) if len(self.expr) > 1 else None, self.sem_ex)   # sistemas com o mesmo pontuador
        k = (dono, fl.t["id"], id(fl), chave, i, rotulo, None if t_ex is None else t_ex["id"])
        if k in CACHE:
            return CACHE[k]
        f = fl.de(chave)
        cs = f["cands"][i]
        ctx_ = f["gul"] if ctx is None else ctx
        t = fl.t if t_ex is None else t_ex
        if tipo == "uniforme":
            v = [0.0] * len(cs)
        elif tipo == "centro":
            v = [float(f["freq"][i].get(tuple(c), 0)) for c in cs]
        elif tipo == "gen":
            ids = M.codificar(K.contrato_de(t, "parser"), t, None, False, self.sem_ex)
            v = Q.logp_gen(self.expr[1], ids, fl.sig, f["sk"], ctx_, i, cs)
        else:
            trs = (fl.tracos(chave, i, ctx, None if t_ex is None else t_ex["exemplos"], rotulo + ("" if t_ex is None else "|" + t_ex["id"]))
                   if not self.sem_ex else [None] * len(cs))
            if tipo == "net":
                v = Q.pontuar_net(self.expr[1], t, chave, i, cs, trs, self.sem_ex)
            else:
                pp = Q.papeis(chave)[i]
                v = [self.expr[1].score(pp, c, tr, self.sem_ex) for c, tr in zip(cs, trs)]
        CACHE[k] = v
        return v


def _feixe(listas, largura, r):
    """listas: por buraco [(escore, idx)] -> top combinações por soma (exato para soma de termos independentes)"""
    parc = [(0.0, ())]
    for lst in listas:
        lst = sorted(lst, key=lambda x: (-x[0], r.random()))[:largura]
        parc = sorted(((s + a, c + (j,)) for s, c in parc for a, j in lst), key=lambda x: (-x[0], r.random()))[:largura]
    return parc


def correto(t, toks):
    return T.equivalente(toks, t["tokens"], sig_de(t), random.Random("e21-aval|" + t["id"]))


def buscar(fl, sis, orcamentos=ORCAMENTOS, esboco_fixo=None, vis_cache=None):
    """-> dict: por orçamento {execucoes, aceitou, sucesso}; top1 (esboço), visitados"""
    t = fl.t
    r = random.Random(sem("e21-busca", t["id"], sis.nome))
    if esboco_fixo is not None:
        ordem = [esboco_fixo]
        top1 = esboco_fixo
    else:
        se = sis.estrutural(t)
        ordem = sorted(E.ESBOCOS, key=lambda ch: (-se[ch], r.random()))
        top1 = ordem[0]
        se_ = se
    progs = []
    visit = []
    for ch in ordem:
        if len(visit) >= (1 if esboco_fixo is not None else S_ESBOCOS):
            break
        f = fl.de(ch)
        if f is None:
            continue
        visit.append(ch)
        listas = [[(s, j) for j, s in enumerate(sis.buraco(fl, ch, i))] for i in range(len(f["cands"]))]
        base = 0.0 if esboco_fixo is not None else se_[ch]
        for s, comb in _feixe(listas, FEIXE, r):
            progs.append((base + s, ch, comb))
    progs.sort(key=lambda x: (-x[0], r.random()))
    vis_cache = {} if vis_cache is None else vis_cache
    res, n, vistos = {}, 0, set()
    maxo = max(orcamentos)
    aceito = None
    for s, ch, comb in progs:
        if n >= maxo:
            break
        f = fl.de(ch)
        toks = H.montar(f["sk"], [f["cands"][i][j] for i, j in enumerate(comb)])
        k = tuple(toks)
        if k in vistos or len(toks) > D.LIM.max_tokens or not D.valido(toks, *fl.sig):
            continue
        vistos.add(k); n += 1
        if k not in vis_cache:
            vis_cache[k] = S20.passa_visiveis(t, toks)
        if vis_cache[k]:
            aceito = (n, toks)
            break
    suc = correto(t, aceito[1]) if aceito else False
    for o in orcamentos:
        ok = aceito is not None and aceito[0] <= o
        res["b%d" % o] = {"execucoes": min(n, o) if not ok else aceito[0], "aceitou": ok, "sucesso": ok and suc}
    res["top1"] = list(top1[:1]) + [list(top1[1])]
    res["visitados"] = len(visit)
    return res


# ------------------------------------------------------------------ cobertura (lê a referência: só avaliação)
def cobertura(fl):
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        return {"cob_ref": False, "esboco_ref": None}
    f = fl.de(ch)
    if f is None:
        return {"cob_ref": False, "esboco_ref": [ch[0], list(ch[1])], "buracos_ok": 0}
    ref = H.buracos(f["sk"], t["tokens"])
    ok = [r_ in c for r_, c in zip(ref, f["cands"])]
    return {"cob_ref": all(ok), "esboco_ref": [ch[0], list(ch[1])], "buracos_ok": sum(ok), "buracos": len(ok)}


# ------------------------------------------------------------------ diagnóstico de componentes (lê a referência)
def alternativas_categoria(e, consts, vars_):
    out = {"operador": [], "constante": [], "variavel": [], "precedencia": []}
    for cam, x in Rk._subexprs(e):
        if isinstance(x, str):
            if x[0] == "C" and x[1:].isdigit():
                v = int(x[1:])
                for w in sorted({v - 1, v + 1} | {int(c[1:]) for c in consts}):
                    if 0 <= w <= 10 and w != v:
                        out["constante"].append(Rk._set(e, cam, "C%d" % w))
            elif x in D.VARS:
                out["variavel"] += [Rk._set(e, cam, y) for y in vars_ if y != x]
            continue
        g = next((g for g in T._TROCAS if x[0] in g), None)
        if g:
            out["operador"] += [Rk._set(e, cam, [o] + x[1:]) for o in g if o != x[0]]
    out["precedencia"] = Rk._rot_expr(e)
    return out


def _escore_lista(sis, fl, ch, i, ctx, cands, t_ex=None):
    """pontua uma lista arbitrária de candidatos no buraco i, com contexto `ctx` (substitui temporariamente o fluxo)"""
    f = fl.de(ch)
    salvo = f["cands"][i]
    f["cands"] = list(f["cands"]); f["cands"][i] = cands
    try:
        limpar_cache()
        fl._tr = {k: v for k, v in fl._tr.items() if not str(k[2]).startswith("diag")}
        v = sis.buraco(fl, ch, i, ctx=ctx, rotulo="diag", t_ex=t_ex)
    finally:
        f["cands"][i] = salvo
        limpar_cache()
        fl._tr = {k: v for k, v in fl._tr.items() if not str(k[2]).startswith("diag")}
    return v


def componentes(fl, sistemas, n_equiv=60):
    """-> {sistema: {categoria: [acerto fracionário por buraco]}}: com os demais buracos da referência, a expressão da
    referência deve superar TODAS as alternativas não equivalentes da categoria."""
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None or fl.de(ch) is None:
        return None
    f = fl.de(ch)
    ref = H.buracos(f["sk"], t["tokens"])
    c = K.contrato_de(t, "parser")
    consts = set(re.findall(r"\bC\d+\b", c["texto_ligado"])) | {"C0", "C1"}
    vars_ = sorted({x for h in ref for x in h if x in D.VARS} | {x for x in f["sk"] if x in D.VARS}
                   | {"P%d" % (k + 1) for k in range(len(fl.sig[0]))})
    out = {s.nome: {} for s in sistemas}
    for i, e in enumerate(ref):
        alts = alternativas_categoria(H._arv(e), consts, vars_)
        for cat, lst in alts.items():
            boas = []
            for a in dict.fromkeys(tuple(H._ser(x)) for x in lst):
                a = list(a)
                prog = H.montar(f["sk"], ref[:i] + [a] + ref[i + 1:])
                if a == e or len(prog) > D.LIM.max_tokens or not D.valido(prog, *fl.sig):
                    continue
                if T.equivalente(prog, t["tokens"], fl.sig, random.Random(sem("e21-comp", t["id"], i)), n=n_equiv):
                    continue
                boas.append(a)
            if not boas:
                continue
            cands = [e] + boas
            for s in sistemas:
                v = _escore_lista(s, fl, ch, i, ref, cands)
                mx = max(v[1:])
                acc = 1.0 if v[0] > mx else (1.0 / (1 + sum(1 for x in v[1:] if x == v[0])) if v[0] == mx else 0.0)
                out[s.nome].setdefault(cat, []).append(acc)
    return out


# ------------------------------------------------------------------ diagnóstico contrafactual (gêmeos; lê a referência)
def contrafactual(fl, gemeo, sistemas):
    """-> {sistema: {"corretos": a, "sem": b, "trocados": c}} com a = 1 se a alternativa da lacuna escolhida é a da referência"""
    t = fl.t
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None or fl.de(ch) is None:
        return None
    f = fl.de(ch)
    sig = fl.sig
    ast = D.analisar(t["tokens"], *sig)
    cam = t["lacuna_caminho"]
    x = ast
    for k in cam[:-1]:
        x = x[k]
    no = x[cam[-1]]
    if isinstance(no, str):
        v = int(no[1:])
        alts = ["C%d" % w for w in (range(2, 10) if 2 <= v <= 9 else range(0, 11)) if w != v]
    else:
        g = next(g for g in T._GRUPOS_LACUNA if no[0] in g)
        alts = [[o] + no[1:] for o in g if o != no[0]]
    from . import e17_tarefas as T17
    progs = [t["tokens"]] + [T17.serializar(T._subst(ast, cam, a)) for a in alts]
    ref = H.buracos(f["sk"], t["tokens"])
    hs = []
    for p in progs:
        if not E._casa(f["sk"], p):
            continue
        hs.append(H.buracos(f["sk"], p))
    difs = [i for i in range(len(ref)) if any(h[i] != ref[i] for h in hs[1:])]
    if len(difs) != 1:
        return None
    i = difs[0]
    cands = [ref[i]] + [h[i] for h in hs[1:] if h[i] != ref[i]]
    cands = [list(c) for c in dict.fromkeys(tuple(c) for c in cands)]
    out = {}
    for s in sistemas:
        res = {}
        for cond in ("corretos", "sem", "trocados"):
            if cond == "sem":
                se0 = s.sem_ex; s.sem_ex = True
                v = _escore_lista(s, fl, ch, i, ref, cands); s.sem_ex = se0
            elif cond == "trocados":
                v = _escore_lista(s, fl, ch, i, ref, cands, t_ex=dict(t, exemplos=gemeo["exemplos"], id=t["id"] + "|troca"))
            else:
                v = _escore_lista(s, fl, ch, i, ref, cands)
            mx = max(v)
            empat = sum(1 for y in v if y == mx)
            res[cond] = (1.0 / empat) if v[0] == mx else 0.0
        out[s.nome] = res
    return out

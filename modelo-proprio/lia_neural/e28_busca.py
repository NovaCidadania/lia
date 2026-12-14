"""E28 (docs/avaliacao/E28.md §2): buscas sobre programas completos com o mesmo orçamento da SH4 (300 execuções nos
visíveis, 60 s), sem retreino e sem ler a referência.

Todas as buscas usam o mesmo orçamento registrado (`OrcamentoReg`): conta cada programa completo executado, grava a
sequência (posição, esboço, índices por buraco) e continua depois do 1º aceite até 300 execuções, 60 s ou MAX_ACEITOS
aceitos distintos (como no E27), para medir se um programa correto chegou a ser proposto dentro do orçamento.

  * BF-ex / BF-dens (melhor-primeiro): nós = programas completos (esboço, índice por buraco na ordem do gerador). As raízes
    são o programa guloso de cada um dos S_ESBOCOS esboços visitados (os mesmos da SH4). Ao executar um nó, os filhos
    (o mesmo programa com UM buraco trocado pelo próximo candidato daquele buraco) entram na fronteira com prioridade
    (sinal do pai, soma dos logprobs do gerador do filho + escore do esboço). Um programa inválido pelo autômato não é
    executado nem contado: passa o sinal do pai para os filhos. Sinal:
      - ex:   fração dos exemplos visíveis que passam (0, 1/4, ..., 1);
      - dens: média, nos exemplos visíveis, da semelhança entre a saída obtida e a esperada (`semelhanca`), em [0, 1].
  * RND: o mesmo conjunto de programas da busca estática do gerador (S4: feixe de FEIXE_PROG combinações por esboço),
    executado numa ordem aleatória fixa por tarefa (controle de ordem).
  * S4: a busca estática do gerador sobre a F4 (ordem atual do modelo), do E24.
  * SH4: a busca do E22/E24/E26/E27, sem mudança.
"""
import heapq, itertools, math, random, time

from . import e21_buracos as H
from . import e22_busca as B

VERSAO = "lia-e28-busca/1"
MAX_ACEITOS = 8
SINAIS = ("ex", "dens")
MAX_NOS = 50_000          # teto de nós retirados da fronteira (inválidos não gastam execução; o prazo de 60 s vale igual)


# ------------------------------------------------------------------ semelhança entre saídas (sinal denso)
def semelhanca(v, e):
    """semelhança em [0, 1] entre a saída obtida `v` e a esperada `e` (1 só se iguais, com o mesmo tipo).
    None (erro) ou tipo diferente: 0. bool: igualdade. int: exp(−|v−e| / (1 + |e|)). list: média por posição sobre
    o maior comprimento (posição ausente = 0). dict: média sobre a união das chaves (chave ausente num dos lados = 0)."""
    if v is None or type(v) is not type(e):
        return 0.0
    if isinstance(e, bool):
        return 1.0 if v == e else 0.0
    if isinstance(e, int):
        return math.exp(-abs(v - e) / (1.0 + abs(e)))
    if isinstance(e, list):
        n = max(len(v), len(e))
        if n == 0:
            return 1.0
        return sum(semelhanca(v[i], e[i]) for i in range(min(len(v), len(e)))) / n
    if isinstance(e, dict):
        ks = set(v) | set(e)
        if not ks:
            return 1.0
        return sum(semelhanca(v[k], e[k]) for k in ks if k in v and k in e) / len(ks)
    return 1.0 if v == e else 0.0


def sinal(tipo, tr):
    """tr = [(obtida, esperada, ok)] por exemplo visível"""
    if not tr:
        return 0.0
    if tipo == "ex":
        return sum(ok for _, _, ok in tr) / len(tr)
    if tipo == "dens":
        return sum(1.0 if ok else semelhanca(v, e) for v, e, ok in tr) / len(tr)
    raise ValueError(tipo)


# ------------------------------------------------------------------ orçamento com registro
class OrcamentoReg(B.Orcamento):
    """B.Orcamento que não para no 1º aceite (grava até MAX_ACEITOS aceitos distintos) e registra cada execução"""

    def __init__(self, ex, T_, prazo=B.PRAZO_S):
        super().__init__(ex, T_, prazo)
        self.aceitos, self.seq, self.rotulo = [], [], None

    def executar(self, toks):
        k = tuple(toks)
        if k in self.vistos:
            return self.vistos[k]
        if self.n >= self.T or len(self.aceitos) >= MAX_ACEITOS:
            raise B.Esgotado()
        if time.time() - self.t0 > self.prazo:
            self.estourou = True
            raise B.Esgotado()
        self.n += 1
        passa, ac, tr = self.ex.rodar(toks)
        self.vistos[k] = (ac, tr)
        self.seq.append(self.rotulo)
        if passa:
            self.aceitos.append((self.n, list(toks)))
            if self.aceito is None:
                self.aceito = (self.n, list(toks))
        return ac, tr


def _saida(t, orc, ordem, esb):
    x = B._resultado(t, orc, ordem, esb)
    x["execucoes_total"] = orc.n
    x["prazo_estourado"] = orc.estourou
    return x, list(orc.aceitos), list(orc.seq)


def _com_registro(fn, *a, **kw):
    """roda uma busca do E22 (iterativa/estatica) com OrcamentoReg -> (resultado do 1º aceite, aceitos, sequência)"""
    capt = {}
    orc0, res0 = B.Orcamento, B._resultado

    def res(t_, orc, ordem, esb):
        capt["orc"] = orc
        return res0(t_, orc, ordem, esb)
    B.Orcamento, B._resultado = OrcamentoReg, res
    try:
        x = fn(*a, **kw)
    finally:
        B.Orcamento, B._resultado = orc0, res0
    orc = capt["orc"]
    x["execucoes_total"] = orc.n
    return x, list(orc.aceitos), list(orc.seq)


def sh4(fl, ex, pont, ordem, base, prior, lam, m, R, semente=""):
    return _com_registro(B.iterativa, fl, ex, pont, ordem, base, prior, lam, m, R, semente=semente)


def s4(fl, ex, pont, ordem, base, gen, semente=""):
    return _com_registro(B.estatica, fl, ex, pont, ordem, base, "gen", gen, semente=semente)


# ------------------------------------------------------------------ melhor-primeiro sobre programas completos
def _listas(fl, pont, prior, ch):
    """-> (f, g[i][j] logprob do gerador, ordem[i] = índices do buraco i por logprob decrescente)"""
    f = fl.de(ch)
    g = [pont.escores(prior[0], prior[1], ch, i) for i in range(len(f["cands"]))]
    o = [sorted(range(len(gi)), key=lambda j: (-gi[j], j)) for gi in g]
    return f, g, o


def melhor_primeiro(fl, ex, pont, ordem, base, prior, tipo_sinal, S=B.S_ESBOCOS, T_=max(B.ORCAMENTOS), semente=""):
    t = fl.t
    orc = OrcamentoReg(ex, T_)
    esb = B._esbocos(fl, ordem, S, None)
    cont = itertools.count()
    fronteira, vist, L = [], set(), {}
    try:
        for ch in esb:
            L[ch] = _listas(fl, pont, prior, ch)
        for r_, ch in enumerate(esb):
            f, g, o = L[ch]
            idx = (0,) * len(o)
            vist.add((ch, idx))
            # raízes primeiro, na ordem dos esboços
            heapq.heappush(fronteira, (-math.inf, r_, next(cont), ch, idx, 0.0))
        nos = 0
        while fronteira:
            nos += 1
            if nos > MAX_NOS or time.time() - orc.t0 > orc.prazo:
                orc.estourou = orc.estourou or time.time() - orc.t0 > orc.prazo
                break
            _p, _q, _c, ch, idx, sig_pai = heapq.heappop(fronteira)
            f, g, o = L[ch]
            toks = H.montar(f["sk"], [f["cands"][i][o[i][k]] for i, k in enumerate(idx)])
            if B.valido(fl, toks):
                orc.rotulo = [esb.index(ch), list(idx)]
                _ac, tr = orc.executar(toks)
                s = sinal(tipo_sinal, tr)
            else:
                s = sig_pai
            for i in range(len(idx)):
                if idx[i] + 1 >= len(o[i]):
                    continue
                filho = idx[:i] + (idx[i] + 1,) + idx[i + 1:]
                if (ch, filho) in vist:
                    continue
                vist.add((ch, filho))
                gsoma = base[ch] + sum(g[k][o[k][j]] for k, j in enumerate(filho))
                heapq.heappush(fronteira, (-s, -gsoma, next(cont), ch, filho, s))
        raise B.Esgotado()
    except (B.Aceito, B.Esgotado):
        pass
    return _saida(t, orc, ordem, esb)


# ------------------------------------------------------------------ ordem aleatória fixa (controle)
def aleatoria(fl, ex, pont, ordem, base, gen, T_=max(B.ORCAMENTOS), semente=""):
    """o conjunto de programas que a S4 percorreria (feixe do gerador por esboço), em ordem aleatória fixa por tarefa"""
    t = fl.t
    r = random.Random(B.B21.sem("e28-rnd", t["id"], semente))
    rf = random.Random(B.B21.sem("e22-busca", t["id"], semente))
    orc = OrcamentoReg(ex, T_)
    esb = B._esbocos(fl, ordem, B.S_ESBOCOS, None)
    progs = []
    try:
        for ch in esb:
            f = fl.de(ch)
            listas = [[(s, j) for j, s in enumerate(pont.escores("gen", gen, ch, i))] for i in range(len(f["cands"]))]
            for _s, comb in B._feixe(listas, B.FEIXE_PROG, rf):
                toks = H.montar(f["sk"], [f["cands"][i][j] for i, j in enumerate(comb)])
                if B.valido(fl, toks):
                    progs.append((esb.index(ch), list(comb), toks))
        r.shuffle(progs)
        for e_, comb, toks in progs:
            orc.rotulo = [e_, comb]
            orc.executar(toks)
        raise B.Esgotado()
    except (B.Aceito, B.Esgotado):
        pass
    return _saida(t, orc, ordem, esb)

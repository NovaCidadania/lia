"""E7: ensinar o prior a RELACIONAR O PEDIDO À MUDANÇA (ranking contrastivo com pares contrafactuais).

Hipótese (depois do E6): o prior neural não usa o pedido (usa_pedido ≈ 0,5) porque o treino nunca o obrigou — com um só pedido por código,
a frequência do tipo de mudança já explica quase tudo. Aqui:
  * dados de TREINO/DEV na gramática do E5 (famílias do treino do E5 / do dev_novo do E5), com:
      - pares `mesmo_codigo` (mesmo código, pedidos diferentes, consertos diferentes) — o sinal principal;
      - pares `mesmo_pedido` e itens `simples`;
      - negativos DIFÍCEIS: candidatos enumerados que passam nos visíveis mas falham nos ocultos;
      - consertos BALANCEADOS: em cada programa, escolhe-se o defeito cujo (tipo de mudança do conserto, terço do arquivo) foi o menos
        usado até ali — a frequência de operadores e a posição deixam de revelar a resposta;
  * perda contrastiva: para cada pedido, softmax sobre {conserto certo, conserto do par, negativos difíceis, os preferidos pela
    frequência, aleatórios}, com o escore = log-verossimilhança do patch (o mesmo escore que o runtime usa para ordenar);
  * seleção pelo dev CONTRAFACTUAL (pedido muda → a preferência entre os dois consertos do par muda?).
O teste (famílias com construções do E6, sementes novas) só é aberto depois do congelamento — ver e7_cli.
Os geradores de pares repetem a lógica do E6 com outra gramática; o módulo do E6 não foi alterado (o hash dele está congelado)."""
import collections, json, random

from . import agente_runtime as R, e4_sandbox as SB, e5_programas as P, e6_contrafactual as X

VERSAO = "lia-e7-contrastivo/1"
PARTE_E5 = {"treino": "treino", "dev": "dev_novo"}


def programa(r, part):
    """programa da gramática do E5 cuja família pertence à partição do E5 (treino → famílias do treino; dev → famílias do dev_novo)"""
    pe5 = PARTE_E5[part]
    for _ in range(5000):
        p = P.Prog(r, pe5).gerar()
        if P.particao("familia|" + p["familia"]) != pe5 or not 4 <= len(p["fonte"].splitlines()) <= 16 or SB.inseguro(p["fonte"]):
            continue
        ents, vistos = [], set()
        for _ in range(120):
            a = P.entrada(p["sig"], r); k = json.dumps(a)
            if k not in vistos:
                vistos.add(k); ents.append(a)
            if len(ents) == 30:
                break
        ref = [P.executar(p["fonte"], p["nome"], a) for a in ents]
        if not X._ruim(ref):
            return p, ents, ref
    raise RuntimeError("programa")


def _conserto(S, ref_src, nome, params, sig):
    """id e chave do candidato enumerado em S que reproduz a referência (None se o conserto não está na enumeração)"""
    ctx = {"fonte": S, "nome": nome, "params": params, "tipos": list(sig), "visivel": [], "pedido": ""}
    cands, _ = R.w_enumerar(ctx)
    ref = ref_src.rstrip("\n")
    for c in cands:
        if c["fonte"].rstrip("\n") == ref:
            n = int(c["id"][1:].split("_")[0]); tot = len(S.rstrip("\n").split("\n"))
            return c["id"], R.chave_mudanca(S, c["id"]) + "|t%d" % min(2, 3 * (n - 1) // max(1, tot))
    return None, None


class Balanco:
    def __init__(self):
        self.c = collections.Counter()

    def escolher(self, r, opcoes):
        """opcoes: [(chave, x)] → x com a chave menos usada (empate aleatório)"""
        if not opcoes:
            return None
        m = min(self.c[k] for k, _ in opcoes)
        k, x = r.choice([o for o in opcoes if self.c[o[0]] == m])
        self.c[k] += 1
        return x


def anotar(t, tab_freq):
    """candidatos enumerados + quais são negativos difíceis (passam nos visíveis, falham nos ocultos) + os 5 preferidos pela frequência"""
    ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
    # execução em processo com limite DETERMINÍSTICO de linhas (o mesmo executor do gerador do E5); primeiro só os visíveis
    dificeis = []
    for c in cands:
        if SB.inseguro(c["fonte"]) is not None:
            continue
        if all(P.executar(c["fonte"], t["nome"], a) == e for a, e in t["visivel"]):
            if not all(P.executar(c["fonte"], t["nome"], a) == e for a, e in t["oculto"]):
                dificeis.append(c["id"])
    ordem, _ = R.ordem_frequencia(tab_freq)(ctx, cands)
    t["cand"] = [[c["id"], c["patch"]] for c in cands]
    t["dificeis"] = dificeis
    t["freq_top"] = [c["id"] for c in ordem[:5]]
    return t


def _bugs_bal(r, p, ents, ref, n=40):
    out = []
    for m, S, obt in X._bugs(r, p, ents, ref, n):
        cid, ch = _conserto(S, p["fonte"], p["nome"], p["params"], p["sig"])
        if cid:
            out.append((ch, (m, S, obt, cid)))
    return out


def item_simples(r, part, ident, bal):
    for _ in range(200):
        p, ents, ref = programa(r, part)
        x = bal.escolher(r, _bugs_bal(r, p, ents, ref))
        if x is None:
            continue
        m, S, obt, cid = x
        t = X._item(ident, part, "reparar", p, S, p["fonte"], ents, ref, obt, (r.randrange(3), r.randrange(5)), m[0], {"contrafactual": "simples"})
        t["correto"] = cid
        return [t]
    raise RuntimeError("simples")


def par_mesmo_codigo(r, part, ident, bal):
    for _ in range(300):
        p, ents, refA = programa(r, part)
        bs = _bugs_bal(r, p, ents, refA, 25)
        r.shuffle(bs)
        bs.sort(key=lambda o: bal.c[o[0]])
        for chA, (m1, S, obt, cidA) in bs[:6]:
            opcoes = []
            m2s = [x for x in P.mutacoes(S, X._ints(p, S)) if x[0] != m1[0]]; r.shuffle(m2s)
            for m2 in m2s[:30]:
                B = P.aplicar_mut(S, m2)
                if SB.inseguro(B):
                    continue
                refB = [P.executar(B, p["nome"], a) for a in ents]
                if X._ruim(refB) or refB[:5] == refA[:5] or refB[:5] == obt[:5]:
                    continue
                cidB, chB = _conserto(S, B, p["nome"], p["params"], p["sig"])
                if cidB and cidB != cidA:
                    opcoes.append((chB, (m2, B, refB, cidB)))
            x = bal.escolher(r, opcoes)
            if x is None:
                continue
            bal.c[chA] += 1
            m2, B, refB, cidB = x
            est, tmpl = r.randrange(3), r.randrange(5); par = "%s-par" % ident
            a = X._item(ident + "a", part, "reparar", p, S, p["fonte"], ents, refA, obt, (est, tmpl), m1[0], {"contrafactual": "mesmo_codigo", "par": par})
            pb = dict(p); pb["fonte"] = B
            b = X._item(ident + "b", part, "reparar", pb, S, B, ents, refB, obt, (est, tmpl), m2[0], {"contrafactual": "mesmo_codigo", "par": par})
            a["correto"], b["correto"] = cidA, cidB
            a["par_correto"], b["par_correto"] = cidB, cidA
            return [a, b]
    raise RuntimeError("mesmo_codigo")


def par_mesmo_pedido(r, part, ident, bal):
    for _ in range(300):
        p, ents, ref = programa(r, part)
        bs = _bugs_bal(r, p, ents, ref, 60)
        r.shuffle(bs)
        bs.sort(key=lambda o: bal.c[o[0]])
        for i, (ch1, (m1, S1, o1, c1)) in enumerate(bs):
            for ch2, (m2, S2, o2, c2) in bs[i + 1:]:
                if m2[0] == m1[0] or o1[:5] != o2[:5]:
                    continue
                bal.c[ch1] += 1; bal.c[ch2] += 1
                est, tmpl = r.randrange(3), r.randrange(5); par = "%s-par" % ident
                a = X._item(ident + "a", part, "reparar", p, S1, p["fonte"], ents, ref, o1, (est, tmpl), m1[0], {"contrafactual": "mesmo_pedido", "par": par})
                b = X._item(ident + "b", part, "reparar", p, S2, p["fonte"], ents, ref, o2, (est, tmpl), m2[0], {"contrafactual": "mesmo_pedido", "par": par})
                a["correto"], b["correto"] = c1, c2
                return [a, b]
    raise RuntimeError("mesmo_pedido")


def gerar_bloco(part, semente, bloco, n_simples, n_mc, n_mp, tab_freq):
    r = random.Random("%s|%s|%s|%s" % (VERSAO, semente, part, bloco)); bal = Balanco()
    out = []
    pref = "%s-s%d-b%d" % (part, semente, bloco)
    for i in range(n_mc):
        out += par_mesmo_codigo(r, part, "%s-c%d" % (pref, i), bal)
    for i in range(n_mp):
        out += par_mesmo_pedido(r, part, "%s-p%d" % (pref, i), bal)
    for i in range(n_simples):
        out += item_simples(r, part, "%s-s%d" % (pref, i), bal)
    for t in out:
        t["particao"] = part
        anotar(t, tab_freq)
    return out

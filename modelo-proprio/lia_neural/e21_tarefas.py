"""E21: famílias, partições, lacunas forçadas e pares contrafactuais (gêmeos).

Famílias = (corpo, conjunto de modificadores ⊆ {guarda, pos_if, pre_var, pos_call}), pos_if e pos_call exclusivos: 36.
  * TREINO diversificado: as 15 famílias de 0–1 modificador (simples + 4 modificadores × 3 corpos). Cada peça aparece com os 3
    corpos; nenhuma família com 2+ modificadores entra no treino.
  * VAL_OOD (desenvolvimento, exposto): as 3 combinações duplas do teste do E20 (consumidas).
  * TESTE (novo): as 18 combinações de 2–3 modificadores nunca geradas nem descritas antes deste registro.
  * VAL_IN: as 6 células de treino do E18 + simples (dentro da distribuição para TODOS os braços).
Gêmeo contrafactual de uma tarefa com lacuna: mesmo texto (o `?op`/`?k` esconde a diferença), mesma assinatura, outra
alternativa na lacuna e exemplos próprios escolhidos para que só ela passe — a resposta muda quando só os exemplos mudam.
"""
import itertools, json, random

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e20_tarefas as E

VERSAO = "lia-e21-tarefas/1"
MODS = ("guarda", "pos_if", "pre_var", "pos_call")


def todas_familias():
    out = []
    for c in E.CORPOS:
        for n in range(0, 4):
            for ms in itertools.combinations(MODS, n):
                if "pos_if" in ms and "pos_call" in ms:
                    continue
                out.append((c, tuple(sorted(ms))))
    return out


def nome(f):
    c, ms = f
    return c + "+" + ("+".join(ms) if ms else "simples")


EXPOSTAS_E20 = {("acum", ("guarda", "pos_if")), ("mapa", ("pos_if", "pre_var")), ("conta", ("guarda", "pre_var"))}
FAM_TREINO = [f for f in todas_familias() if len(f[1]) <= 1]
FAM_VAL_OOD = sorted(EXPOSTAS_E20)
FAM_TESTE = [f for f in todas_familias() if len(f[1]) >= 2 and f not in EXPOSTAS_E20]
CEL_E18_TREINO = [("acum", ("guarda",)), ("acum", ("pos_if",)), ("mapa", ("pos_if",)), ("mapa", ("pos_call",)),
                  ("conta", ("pre_var",)), ("conta", ("pos_call",))]
FAM_VAL_IN = CEL_E18_TREINO + [(c, ()) for c in E.CORPOS]
PARES_E18 = {("acum", "guarda"), ("acum", "pos_if"), ("mapa", "pos_if"), ("mapa", "pos_call"), ("conta", "pre_var"), ("conta", "pos_call")}


def pares_novos_e18(f):
    """pares (corpo, peça) da família que o treino do E18 nunca viu"""
    c, ms = f
    return sorted((c, m) for m in ms if (c, m) not in PARES_E18)


def criar(r, f, frase, vistos, lacuna=False):
    c, ms = f
    if ms:
        return E.criar_tarefa_combo(r, c, ms, frase, vistos, lacuna=lacuna)
    # simples: laço sem modificador (o gerador de células com conjunto vazio)
    return E.criar_tarefa_combo(r, c, (), frase, vistos, lacuna=lacuna)


def forcar_lacuna(r, t):
    """mesma referência e mesmos nomes, com lacuna e exemplos que só a referência satisfaz entre as alternativas"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    lac = T.escolher_lacuna(r, ast, 7)
    if lac is None:
        return None
    vis, ocu, info = T.escolher_exemplos(r, ast, sig, lac)
    if vis is None:
        return None
    outs, mot = T17.checar_programa(t["tokens"], sig, vis + ocu)
    if mot:
        return None
    nomes = {**{"P%d" % (i + 1): n for i, n in enumerate(t["assinatura"]["params"])}, **t["nomes_locais"]}
    u = T.montar(r, t["nivel"], t["tokens"], sig, vis, outs[:4], ocu, None, t["frase"], lac, nomes=nomes)
    for k in ("celula", "pares"):
        if k in t:
            u[k] = t[k]
    u["mutacao"] = info
    return u


def gemeo(r, t):
    """-> tarefa gêmea (mesmo pedido, outra alternativa na lacuna, exemplos próprios) ou None"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    cam = t["lacuna_caminho"]
    x = ast
    for i in cam[:-1]:
        x = x[i]
    no = x[cam[-1]]
    if isinstance(no, str):
        v = int(no[1:])
        alts = ["C%d" % w for w in (range(2, 10) if 2 <= v <= 9 else range(0, 11)) if w != v]
    else:
        g = next(g for g in T._GRUPOS_LACUNA if no[0] in g)
        alts = [[o] + no[1:] for o in g if o != no[0]]
    r.shuffle(alts)
    nomes = {**{"P%d" % (i + 1): n for i, n in enumerate(t["assinatura"]["params"])}, **t["nomes_locais"]}
    for a in alts:
        astb = T._subst(ast, cam, a)
        toks = T17.serializar(astb)
        if T.canon(toks) != toks or not D.valido(toks, *sig) or D.degenerado(astb):
            continue
        if T.equivalente(toks, t["tokens"], sig, random.Random(1), n=100):
            continue
        todas = [no] + [y for y in alts if y != a]
        lacb = {"caminho": cam, "tipo": t["lacuna"], "alternativas": [T._subst(astb, cam, y) for y in todas]}
        vis, ocu, info = T.escolher_exemplos(r, astb, sig, lacb)
        if vis is None:
            continue
        outs, mot = T17.checar_programa(toks, sig, vis + ocu)
        if mot:
            continue
        u = T.montar(r, t["nivel"], toks, sig, vis, outs[:4], ocu, None, t["frase"], lacb, nomes=nomes)
        if u["pedido"] != t["pedido"]:
            continue
        for k in ("celula", "pares", "particao"):
            if k in t:
                u[k] = t[k]
        u["id"] = t["id"] + "|gemeo"
        u["gemeo_de"] = t["id"]
        u["mutacao"] = info
        return u
    return None


def matriz_peca_corpo(ts):
    """contagem de tarefas por (corpo, peça) a partir do esboço e dos pares do programa"""
    from collections import Counter
    m = Counter()
    for t in ts:
        for p in t.get("pares", []):
            m[p] += 1
    return dict(sorted(m.items()))

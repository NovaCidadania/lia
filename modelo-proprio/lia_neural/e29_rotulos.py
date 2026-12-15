"""E29 (docs/avaliacao/E29.md §2): rótulos de ranking por buraco, só em tarefas de TREINO (cur29).

Para cada tarefa e cada gerador inicial (SFT27-s, um por semente), no esboço da referência:
  * lista e contexto da INFERÊNCIA: lista F4 do buraco i e prefixo do esboço com os buracos anteriores preenchidos pelo
    preenchimento guloso do próprio gerador ("gul") — o mesmo prefixo com que a busca pontua a peça (e22_busca.logp_gen);
  * rótulo (lê a referência; permitido só em treino): cada candidata das LIM primeiras posições é posta no programa da
    referência (referência nos outros buracos). Inválida -> ignorada. Falha nos exemplos visíveis -> negativa. Passa nos
    visíveis: equivalente em 64 entradas e depois em 300 (semente própria "e29-rot") -> positiva; não equivalente em 64 ->
    negativa ("ambígua nos visíveis", o caso que vira falso aceite); equivalente em 64 mas não em 300 -> descartada;
  * positivas = a peça da referência (sempre, esteja ou não na lista) + até MAX_POS−1 equivalentes da lista;
  * negativas = até K_NEG negativas válidas, primeiro as que estão ACIMA da 1ª positiva na lista (difíceis), depois as
    seguintes na ordem da lista.
Não altera a busca nem a lista: só produz exemplos para a perda de ranking (e29_treino).
"""
from . import e17_dsl as D
from . import e20_busca as S20
from . import e20_tarefas as E
from . import e21_buracos as H
from . import e22_fluxo as F22
from . import e25_fluxo as F25

VERSAO = "lia-e29-rotulos/1"
LIM = 128
K_NEG = 15
MAX_POS = 4
N_EQ_RAPIDA, N_EQ = 64, 300


def prefixo(sk, ctx, i):
    """tokens do esboço antes do buraco i, com os buracos anteriores preenchidos por ctx (como e22_busca.logp_gen)"""
    pre, k = [], 0
    for s_ in sk:
        if s_.startswith("<"):
            if k == i:
                break
            pre += ctx[k]; k += 1
        else:
            pre.append(s_)
    return pre


def _equiv(t, prog, n, sem):
    return F22._equiv(t, prog, t["tokens"], sem, n)


def classificar(t, sig, sk, ref, i, x):
    """-> 'inv' | 'neg' | 'amb' (passa nos visíveis, não equivalente: negativa) | 'pos' | 'desc'"""
    prog = H.montar(sk, ref[:i] + [x] + ref[i + 1:])
    if len(prog) > D.LIM.max_tokens or not D.valido(prog, *sig):
        return "inv"
    if x == ref[i]:
        return "pos"
    if not S20.passa_visiveis(t, prog):
        return "neg"
    sem = "e29-rot|%s|%d" % (t["id"], i)
    if not _equiv(t, prog, N_EQ_RAPIDA, sem):
        return "amb"
    return "pos" if _equiv(t, prog, N_EQ, sem + "|300") else "desc"


def rotular_lista(t, sig, sk, ref, i, lista):
    pos, negs, st = [list(ref[i])], [], {"inv": 0, "neg": 0, "amb": 0, "pos": 0, "desc": 0}
    primeira_pos = None
    for j, x in enumerate(lista[:LIM]):
        c = classificar(t, sig, sk, ref, i, x)
        st[c] += 1
        if c == "pos":
            if primeira_pos is None:
                primeira_pos = j
            if x != ref[i] and len(pos) < MAX_POS:
                pos.append(list(x))
        elif c in ("neg", "amb"):
            negs.append((j, list(x)))
    corte = primeira_pos if primeira_pos is not None else LIM
    dificeis = [x for j, x in negs if j < corte]
    resto = [x for j, x in negs if j >= corte]
    neg = (dificeis + resto)[:K_NEG]
    pos_ref = lista.index(ref[i]) if ref[i] in lista else None
    return {"pos": pos, "neg": neg, "n_dificeis": len(dificeis), "primeira_pos": primeira_pos, "pos_ref": pos_ref,
            "n_lista": len(lista), "classes": st}


def rotular(t, gerador):
    """-> {"id", "celula", "esboco", "ids", "buracos": [{"i", "pre", "pos", "neg", ...}]} ou {"id", "pulada": motivo}"""
    fl = F25.Fluxo(gerador, t)
    ch = E.esboco_de_tokens(t["tokens"])
    if ch is None:
        return {"id": t["id"], "pulada": "sem_esboco"}
    f = fl.de4(ch)
    if f is None:
        return {"id": t["id"], "pulada": "sem_fluxo"}
    sk, gul = f["sk"], f["gul"]
    ref = H.buracos(sk, t["tokens"])
    bs = []
    for i, lista in enumerate(f["f4"]):
        x = rotular_lista(t, fl.sig, sk, ref, i, lista)
        x["i"] = i
        x["pre"] = prefixo(sk, gul, i)
        bs.append(x)
    return {"id": t["id"], "celula": t.get("celula_e26"), "grupo": t.get("grupo"), "esboco": [ch[0], list(ch[1])],
            "ids": list(fl.ids), "sig": [list(fl.sig[0]), fl.sig[1]], "buracos": bs}


def dificil(b):
    """buraco em que alguma negativa válida está acima da 1ª positiva da lista, ou a referência não está na lista"""
    return b["n_dificeis"] > 0 or b["pos_ref"] is None


def sig_de(r):
    return (tuple(r["sig"][0]), r["sig"][1])


def permitida(sig, pre, c):
    """a peça c é aceita pelo autômato da DSL depois do prefixo pre (a busca dá −inf às que não são)"""
    a = D.Automato(*sig)
    for tok in pre:
        a.consumir(tok)
    for tok in c:
        if tok not in a.permitidos():
            return False
        a.consumir(tok)
    return True


def itens_rank(rots, ctx_max):
    """-> [(ids, pre, pos, neg, dificil, sig)] só com buracos que, depois de tirar as peças que o autômato proíbe no
    prefixo guloso, têm ≥ 1 positiva e ≥ 1 negativa, e que cabem no contexto do modelo. -> (itens, contagens de corte)"""
    out, cortes = [], {"ctx": 0, "sem_positiva_permitida": 0, "sem_negativa_permitida": 0, "pecas_proibidas": 0}
    for r in rots:
        if "buracos" not in r:
            continue
        sig = sig_de(r)
        for b in r["buracos"]:
            if not b["neg"]:
                continue
            pos = [c for c in b["pos"] if permitida(sig, b["pre"], c)]
            neg = [c for c in b["neg"] if permitida(sig, b["pre"], c)]
            cortes["pecas_proibidas"] += len(b["pos"]) + len(b["neg"]) - len(pos) - len(neg)
            if not pos:
                cortes["sem_positiva_permitida"] += 1
                continue
            if not neg:
                cortes["sem_negativa_permitida"] += 1
                continue
            L = len(r["ids"]) + len(b["pre"]) + max(len(x) for x in pos + neg)
            if L >= ctx_max - 1:
                cortes["ctx"] += 1
                continue
            out.append((r["ids"], b["pre"], pos, neg, dificil(b), sig))
    return out, cortes


def amostrar_buracos(itens, r, n):
    """metade dos buracos do lote entre os difíceis, metade entre todos (sorteio próprio, separado do lote de CE)"""
    dif = [x for x in itens if x[4]]
    k = n // 2 if dif else 0
    return [r.choice(dif) for _ in range(k)] + [r.choice(itens) for _ in range(n - k)]


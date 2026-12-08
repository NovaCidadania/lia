"""E18 trilha A: gerador neural sobre o CONTRATO LIGADO (mesma arquitetura do prior E17, treinado do zero aqui).

Diferenças em relação ao E17:
  * a entrada NÃO tem nomes reais nem a frase crua com nomes: tem o texto ligado (slots P1.., I1.., L1.., D1, X1.., Ck) e a
    assinatura em slots. Cada slot de entrada usa o MESMO embedding do token de saída correspondente da DSL — o binding é
    feito fora da rede, pelo binder; a rede escolhe a estrutura;
  * tarefas com LACUNA (?op / ?k) no treino: a resposta certa só sai dos exemplos;
  * decodificação restrita com cache de K/V (o prefixo é codificado uma vez), numericamente igual ao forward completo.
"""
import hashlib, random, re

import torch
import torch.nn.functional as F

from . import e17_dsl as D
from . import e17_modelo as M17
from . import e18_contrato as K

Prior, treinar, carregar, CTX = M17.Prior, M17.treinar, M17.carregar, M17.CTX
_h, esp, dsl, valor_toks = M17._h, M17.esp, M17.dsl, M17.valor_toks
_TOK = re.compile(r"(?:P|I|L|D|X|C)\d+(?![\w])|[a-zà-úç_]+|\d+|[^\s\w]")


def tokens_texto(s):
    return _TOK.findall(s)


def tok_id(w):
    return dsl(w) if w in D.IDX and (w[0] in "PILDXC" and w[1:].isdigit()) else _h(w.lower())


def codificar(contrato, t, fb=None, sem_pedido=False, sem_exemplos=False, sem_feedback=False):
    ids = [esp("<sig>")]
    for slot, tp in contrato["sig_slots"]:
        ids += [dsl(slot), _h(":" + tp)]
    ids.append(_h("->" + contrato["retorno"]))
    if not sem_pedido:
        ids.append(esp("<ped>"))
        ids += [tok_id(w) for w in tokens_texto(contrato["texto_ligado"])][:200]
    if not sem_exemplos:
        import ast as _ast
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


# ------------------------------------------------------------------ exemplos de treino
def quase_certo_lacuna(r, t):
    """para tarefas com lacuna: a tentativa errada é uma alternativa da lacuna (falha num visível, por construção)"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    from . import e18_tarefas as T
    x = ast
    for i in t["lacuna_caminho"][:-1]:
        x = x[i]
    no = x[t["lacuna_caminho"][-1]]
    if isinstance(no, str):
        v = int(no[1:])
        alts = ["C%d" % w for w in (range(2, 10) if 2 <= v <= 9 else range(0, 11)) if w != v]
    else:
        g = next(g for g in T._GRUPOS_LACUNA if no[0] in g)
        alts = [[o] + no[1:] for o in g if o != no[0]]
    r.shuffle(alts)
    for a in alts:
        cand = T17_serializar(T._subst(ast, t["lacuna_caminho"], a))
        fb = M17.executar_fb(cand, t)
        if not fb["ok"]:
            return fb
    return None


def T17_serializar(ast):
    from . import e17_tarefas as T17
    return T17.serializar(ast)


def exemplos_treino(tarefas, semente, p_fb=0.5, p_sem_ped=0.15, p_sem_ex=0.1):
    r = random.Random(semente)
    out = []
    for t in tarefas:
        c = K.contrato_ouro(t)
        lac = t.get("lacuna") is not None
        sp = (not lac) and r.random() < p_sem_ped
        se = (not lac) and (not sp) and r.random() < p_sem_ex
        out.append((codificar(c, t, None, sp, se), t["tokens"]))
        if r.random() < p_fb:
            fb = quase_certo_lacuna(r, t) if lac else M17.quase_certo(r, t)
            if fb:
                out.append((codificar(c, t, fb, sp, se), t["tokens"]))
    return out


# ------------------------------------------------------------------ decodificação com cache de K/V
@torch.no_grad()
def _prefixo(modelo, ids):
    x = torch.tensor([ids])
    P = len(ids)
    h = modelo.emb(x) + modelo.pos(torch.arange(P)[None])
    kvs = []
    for bl in modelo.blocos:
        b, t, d = h.shape
        q, k, v = bl.qkv(bl.ln1(h)).view(b, t, 3, bl.h, d // bl.h).permute(2, 0, 3, 1, 4)
        a = F.scaled_dot_product_attention(q, k, v)
        h = h + bl.proj(a.transpose(1, 2).reshape(b, t, d))
        h = h + bl.mlp(bl.ln2(h))
        kvs.append((k, v))
    return kvs, modelo.saida(modelo.ln(h[:, -1]))


@torch.no_grad()
def _passo(modelo, kvs, toks, pos):
    """toks [B] (ids), pos int -> logits [B,V_dsl]; kvs atualizados (lista de (k,v) [B,h,T,dh])"""
    h = modelo.emb(toks)[:, None] + modelo.pos(torch.tensor([pos]))[None]
    novos = []
    for bl, (K_, V_) in zip(modelo.blocos, kvs):
        b, t, d = h.shape
        q, k, v = bl.qkv(bl.ln1(h)).view(b, t, 3, bl.h, d // bl.h).permute(2, 0, 3, 1, 4)
        K2, V2 = torch.cat([K_, k], 2), torch.cat([V_, v], 2)
        a = F.scaled_dot_product_attention(q, K2, V2)
        h = h + bl.proj(a.transpose(1, 2).reshape(b, t, d))
        h = h + bl.mlp(bl.ln2(h))
        novos.append((K2, V2))
    return modelo.saida(modelo.ln(h[:, -1])), novos


@torch.no_grad()
def amostrar(modelo, t, ids, k, temperatura=1.0, gerador=None):
    """k programas (linha 0 gulosa) por decodificação restrita pelo autômato -> [(tokens, logprob)]"""
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    auts = [D.Automato(*sig) for _ in range(k)]
    seqs = [[] for _ in range(k)]
    lps = [0.0] * k
    kv1, lg1 = _prefixo(modelo, ids)
    kvs = [(a.expand(k, -1, -1, -1).contiguous(), b.expand(k, -1, -1, -1).contiguous()) for a, b in kv1]
    lg = lg1.expand(k, -1)
    pos = len(ids)
    while True:
        prox = []
        for b, a in enumerate(auts):
            if a.terminado or a.invalido:
                prox.append(dsl("}")); continue
            perm = a.permitidos()
            if not perm:
                a.invalido = True; prox.append(dsl("}")); continue
            idx = torch.tensor([D.IDX[p] for p in perm])
            l = torch.log_softmax(lg[b, idx], -1)
            if b == 0 or temperatura <= 0:
                j = int(l.argmax())
            else:
                j = int(torch.multinomial(torch.softmax(l / temperatura, -1), 1, generator=gerador))
            tok = perm[j]; lps[b] += float(l[j])
            a.consumir(tok); seqs[b].append(tok); prox.append(dsl(tok))
            if len(ids) + len(seqs[b]) >= CTX - 1 and not a.terminado:
                a.invalido = True
        if all(a.terminado or a.invalido for a in auts):
            break
        lg, kvs = _passo(modelo, kvs, torch.tensor(prox), pos)
        pos += 1
    return [(s, lp) for s, lp, a in zip(seqs, lps, auts) if a.terminado]


def propositor(modelo, modo_contrato="ouro", k=4, temperatura=1.0, sem_pedido=False, sem_exemplos=False, sem_feedback=False,
               semente=1, medir_fb=None):
    chamadas, contratos = {}, {}

    def prop(t, fb):
        if t["id"] not in contratos:
            contratos[t["id"]] = K.contrato_de(t, modo_contrato)
        c = contratos[t["id"]]
        n = chamadas.get(t["id"], 0); chamadas[t["id"]] = n + 1
        g = torch.Generator().manual_seed(int(hashlib.sha256(("%s|%s|%d" % (semente, t["id"], n)).encode()).hexdigest()[:12], 16))
        outs = amostrar(modelo, t, codificar(c, t, fb, sem_pedido, sem_exemplos, sem_feedback), k, temperatura, g)
        if medir_fb is not None and fb is not None and not sem_feedback and t["id"] not in medir_fb:
            sem = amostrar(modelo, t, codificar(c, t, None, sem_pedido, sem_exemplos), 1, 0.0)
            medir_fb[t["id"]] = {"muda": (sem[0][0] if sem else None) != (outs[0][0] if outs else None)}
        vistos, res = set(), []
        for s, lp in outs:
            if tuple(s) not in vistos:
                vistos.add(tuple(s)); res.append(s)
        return res
    return prop

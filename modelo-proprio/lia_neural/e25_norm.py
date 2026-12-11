"""E25 (docs/avaliacao/E25.md §2): normalização sintática segura das expressões candidatas, só para DEDUPLICAR.

Não lê a referência, os testes ocultos nem rótulos. O candidato mantido é o PRIMEIRO da lista (a ordem do gerador não muda);
os seguintes com a mesma forma normal são retirados. Transformações (todas preservam a saída do interpretador e17_dsl,
inclusive o erro, para qualquer entrada):
  1. GT a b -> LT b a; GE a b -> LE b a          (os dois operandos são sempre avaliados);
  2. ADD, MUL, MIN, MAX, EQ, NE: operandos em ordem canônica (os dois são sempre avaliados; o produto é o mesmo);
  3. cadeias de ADD achatadas e reordenadas       (inteiros sem limite; todos os termos são avaliados, sem curto-circuito);
  4. AND, OR: operandos reordenados SÓ se nenhum dos dois contém MUL (curto-circuito: com MUL, a ordem decide se o erro
     "inteiro grande" acontece).
Não se reassocia MUL (o limite de 10^12 vale para cada produto intermediário), não se aplicam identidades algébricas
(x − 0, x × 0, ...) nem simplificações que dependam de valores.
"""
from . import e17_dsl as D

VERSAO = "lia-e25-norm/1"
_COM = {"ADD", "MUL", "MIN", "MAX", "EQ", "NE"}
_FLIP = {"GT": "LT", "GE": "LE"}


def arvore(toks):
    it = iter(toks)

    def ex():
        t = next(it)
        return [t] + [ex() for _ in D.OPS[t][1]] if t in D.OPS else t
    e = ex()
    rest = list(it)
    if rest:
        raise ValueError("sobra")
    return e


def serializar(e):
    out = []

    def f(x):
        if isinstance(x, str):
            out.append(x)
        else:
            out.append(x[0]); [f(y) for y in x[1:]]
    f(e)
    return out


def _tem_mul(e):
    return not isinstance(e, str) and (e[0] == "MUL" or any(_tem_mul(x) for x in e[1:]))


def _chave(e):
    return " ".join(serializar(e))


def _termos_add(e):
    if isinstance(e, list) and e[0] == "ADD":
        return _termos_add(e[1]) + _termos_add(e[2])
    return [e]


def normal(e):
    """árvore -> árvore normal (mesma saída em toda entrada)"""
    if isinstance(e, str):
        return e
    op, args = e[0], [normal(a) for a in e[1:]]
    if op in _FLIP:
        op, args = _FLIP[op], args[::-1]
    if op == "ADD":
        ts = sorted((t for a in args for t in _termos_add(a)), key=_chave)
        acc = ts[0]
        for t in ts[1:]:
            acc = ["ADD", acc, t]
        return acc
    if op in _COM:
        args = sorted(args, key=_chave)
    elif op in ("AND", "OR") and not any(_tem_mul(a) for a in args):
        args = sorted(args, key=_chave)
    return [op] + args


def chave(toks):
    """tokens de uma expressão -> chave da forma normal"""
    try:
        return tuple(serializar(normal(arvore(list(toks)))))
    except (StopIteration, ValueError, KeyError):
        return tuple(toks)


def dedup(lista):
    """mantém o primeiro de cada forma normal, na ordem dada -> (lista, n_retirados)"""
    vistos, out = set(), []
    for e in lista:
        k = chave(e)
        if k in vistos:
            continue
        vistos.add(k)
        out.append(e)
    return out, len(lista) - len(out)

"""E14 §5: pedido em texto → contrato. Templates em três conjuntos disjuntos (treino / dev / teste); parsers construídos só com os
templates de TREINO: (1) regex gerado dos templates; (2) sobreposição de palavras + heurística genérica; (3) neural (e14_modelo)."""
import re

PROPS_POR_TIPO = {"int": ("nunca_negativo", "vazia_zero", "ate_tamanho", "invariante_ordem", "acrescentar_nao_diminui"),
                  "lista": ("tamanho_ate_entrada", "vazia_vazia", "mesmo_tamanho"), "bool": ("vazia_verdadeiro", "vazia_falso")}
TODAS_PROPS = tuple(p for ps in PROPS_POR_TIPO.values() for p in ps)

INTRO = {"treino": ("Corrija a função {F}.", "A função {F} tem um defeito.", "Precisamos consertar {F}."),
         "dev": ("Há um erro em {F} que precisa ser resolvido.",), "teste": ("Por favor, ajuste {F}.",)}
RUIDO = {"treino": ("Ela é chamada {N} vezes por dia.", "O módulo tem {N} anos.", "Isso afeta {N} relatórios."),
         "dev": ("A equipe {N} relatou o problema.",), "teste": ("O chamado {N} foi aberto ontem.",)}
PROP_TXT = {
    "nunca_negativo": {"treino": ("O resultado nunca é negativo.", "A saída é sempre maior ou igual a zero."), "dev": ("Não pode sair valor abaixo de zero.",),
                       "teste": ("Valores negativos jamais devem aparecer no retorno.",)},
    "vazia_zero": {"treino": ("Para a primeira lista vazia, o resultado é 0.", "Com a primeira lista vazia, devolve zero."),
                   "dev": ("Se não houver elementos na primeira lista, a resposta deve ser zero.",), "teste": ("Uma primeira lista sem itens produz 0.",)},
    "ate_tamanho": {"treino": ("O resultado não passa do tamanho da primeira lista.", "A saída é no máximo o comprimento da primeira lista."),
                    "dev": ("Nunca retorna mais do que a quantidade de elementos da primeira lista.",), "teste": ("O retorno fica limitado ao número de itens da primeira lista.",)},
    "invariante_ordem": {"treino": ("A ordem dos elementos da primeira lista não muda o resultado.", "Inverter a primeira lista mantém a saída."),
                         "dev": ("Reordenar a primeira lista não deve alterar a resposta.",), "teste": ("Embaralhar a primeira lista deixa o retorno igual.",)},
    "acrescentar_nao_diminui": {"treino": ("Acrescentar um elemento à primeira lista nunca diminui o resultado.", "Com um elemento a mais na primeira lista, a saída não cai."),
                                "dev": ("Inserir mais um item na primeira lista não pode reduzir a resposta.",), "teste": ("Crescer a primeira lista jamais faz o retorno baixar.",)},
    "tamanho_ate_entrada": {"treino": ("A lista devolvida não é maior que a primeira lista.", "O tamanho da saída é no máximo o da primeira lista."),
                            "dev": ("A resposta nunca tem mais itens do que a primeira lista.",), "teste": ("O retorno não excede o comprimento da primeira lista.",)},
    "vazia_vazia": {"treino": ("Com a primeira lista vazia, devolve uma lista vazia.", "Para a primeira lista vazia, a saída é []."),
                    "dev": ("Se a primeira lista não tiver elementos, a resposta é uma lista sem itens.",), "teste": ("Primeira lista sem itens gera retorno [].",)},
    "mesmo_tamanho": {"treino": ("A saída tem o mesmo tamanho da primeira lista.", "O comprimento do resultado é igual ao da primeira lista."),
                      "dev": ("A resposta deve ter exatamente tantos itens quanto a primeira lista.",), "teste": ("Retorno e primeira lista têm comprimentos iguais.",)},
    "vazia_verdadeiro": {"treino": ("Com a primeira lista vazia, o resultado é verdadeiro.", "Para a primeira lista vazia, devolve verdadeiro."),
                         "dev": ("Sem elementos na primeira lista, a resposta deve ser verdadeiro.",), "teste": ("Primeira lista sem itens resulta em verdadeiro.",)},
    "vazia_falso": {"treino": ("Com a primeira lista vazia, o resultado é falso.", "Para a primeira lista vazia, devolve falso."),
                    "dev": ("Sem elementos na primeira lista, a resposta deve ser falso.",), "teste": ("Primeira lista sem itens resulta em falso.",)}}
EXEMPLO = {"treino": ("{F}({ARGS}) deve retornar {Y}.", "Para {PA}, o resultado esperado é {Y}.", "Chamando {F} com {ARGS}, a saída correta é {Y}.",
                      "Esperado: {F}({ARGS}) == {Y}"),
           "dev": ("Quando {PV}, {F} deve devolver {Y}.", "O valor {Y} é o certo para {F}({ARGS})."),
           "teste": ("Com a entrada ({ARGS}), espera-se {Y}.", "{Y} deveria sair de {F}({ARGS}).")}


def valor_txt(v):
    if v is True:
        return "verdadeiro"
    if v is False:
        return "falso"
    if isinstance(v, list):
        return "[" + ", ".join(str(x) for x in v) + "]"
    return str(v)


def frase_exemplo(tpl, f, params, args, y):
    pa = ", ".join("%s=%s" % (p, valor_txt(a)) for p, a in zip(params, args))
    pv = " e ".join("%s vale %s" % (p, valor_txt(a)) for p, a in reversed(list(zip(params, args))))
    return (tpl.replace("{F}", f).replace("{ARGS}", ", ".join(valor_txt(a) for a in args)).replace("{PA}", pa).replace("{PV}", pv)
            .replace("{Y}", valor_txt(y)))


def papeis_template(tpl, n):
    """papel de cada valor na ordem em que aparece na frase gerada pelo template"""
    out = []
    for m in re.finditer(r"\{(ARGS|PA|PV|Y)\}", tpl):
        k = m.group(1)
        if k in ("ARGS", "PA"):
            out += ["arg%d" % i for i in range(n)]
        elif k == "PV":
            out += ["arg%d" % i for i in reversed(range(n))]
        else:
            out.append("saida")
    return out


def gerar_texto(r, f, params, exemplos, props, conjunto_ood):
    """conjunto_ood: None (só treino) ou 'dev'/'teste' (cada frase usa o conjunto reservado com prob. 0,5). Devolve (texto, rótulos por frase)."""
    def pool(d):
        if conjunto_ood and r.random() < 0.5:
            return d[conjunto_ood], conjunto_ood
        return d["treino"], "treino"
    frases = []
    tp, cj = pool(INTRO)
    frases.append((r.choice(tp).replace("{F}", f), {"tipo": "abertura", "conjunto": cj}))
    corpo = []
    for _ in range(r.choice((0, 0, 1, 2))):
        tp, cj = pool(RUIDO)
        corpo.append((r.choice(tp).replace("{N}", str(r.randint(2, 40))), {"tipo": "ruido", "conjunto": cj}))
    for p in props:
        tp, cj = pool(PROP_TXT[p])
        corpo.append((r.choice(tp), {"tipo": "prop", "prop": p, "conjunto": cj}))
    for ie, (args, y) in enumerate(exemplos):
        tp, cj = pool(EXEMPLO)
        tpl = r.choice(tp)
        corpo.append((frase_exemplo(tpl, f, params, args, y), {"tipo": "exemplo", "conjunto": cj, "ex": ie, "papeis": papeis_template(tpl, len(params))}))
    r.shuffle(corpo)
    frases += corpo
    return "\n".join(s for s, _ in frases), [m for _, m in frases]


# ------------------------------------------------------------------ tokenização comum
VAL_RE = re.compile(r"\[[^\]]*\]|-?\d+|\bverdadeiro\b|\bfalso\b")


def ler_valor(s):
    s = s.strip()
    if s.startswith("["):
        corpo = s[1:-1].strip()
        return [int(x) for x in corpo.split(",")] if corpo else []
    if s == "verdadeiro":
        return True
    if s == "falso":
        return False
    return int(s)


def tokenizar(frase, f, params):
    """tokens normalizados: <F>, <P0>.., <VAL>; devolve (tokens, valores por posição de <VAL>)"""
    out, vals = [], []
    pos = 0
    for m in VAL_RE.finditer(frase):
        out += _palavras(frase[pos:m.start()], f, params)
        out.append("<VAL>"); vals.append((len(out) - 1, ler_valor(m.group(0))))
        pos = m.end()
    out += _palavras(frase[pos:], f, params)
    return out, vals


def _palavras(s, f, params):
    ws = re.findall(r"[A-Za-zÀ-ÿ_]\w*|[^\sA-Za-zÀ-ÿ_\d]", s)
    mp = {f: "<F>"}
    for i, p in enumerate(params):
        mp[p] = "<P%d>" % i
    return [mp.get(w, w.lower()) for w in ws]


def contrato_vazio():
    return {"props": [], "exemplos": []}


def contrato_igual(a, b):
    ea = sorted(repr((list(x), y)) for x, y in a["exemplos"])
    eb = sorted(repr((list(x), y)) for x, y in b["exemplos"])
    return sorted(a["props"]) == sorted(b["props"]) and ea == eb


# ------------------------------------------------------------------ parser 1: regex gerado dos templates de treino
def _tpl_regex(tpl, f, params):
    esc = re.escape(tpl)
    val = r"(\[[^\]]*\]|-?\d+|verdadeiro|falso)"
    args = r"(.+?)"
    esc = esc.replace(re.escape("{F}"), re.escape(f)).replace(re.escape("{ARGS}"), args).replace(re.escape("{Y}"), val)
    pa = r",\ ".join(re.escape(p) + "=" + val for p in params)
    esc = esc.replace(re.escape("{PA}"), pa)
    return re.compile("^" + esc + "$")


def _split_args(s):
    return [ler_valor(m.group(0)) for m in VAL_RE.finditer(s)]


def parser_templates(texto, f, params):
    c = contrato_vazio()
    for frase in texto.split("\n"):
        frase = frase.strip()
        achou = False
        for p, d in PROP_TXT.items():
            if frase in d["treino"]:
                c["props"].append(p); achou = True
        if achou:
            continue
        for tpl in EXEMPLO["treino"]:
            m = _tpl_regex(tpl, f, params).match(frase)
            if not m:
                continue
            g = list(m.groups())
            if "{PA}" in tpl:
                args = [ler_valor(x) for x in g[:len(params)]]; y = ler_valor(g[len(params)])
            else:
                args = _split_args(g[0]); y = ler_valor(g[1])
            if len(args) == len(params):
                c["exemplos"].append((args, y))
            break
    c["props"] = sorted(set(c["props"]))
    return c


# ------------------------------------------------------------------ parser 2: sobreposição + heurística genérica
_FRASES_PROP_TREINO = [(p, set(_palavras(t, "", []))) for p, d in PROP_TXT.items() for t in d["treino"]]


def parser_sobreposicao(texto, f, params):
    c = contrato_vazio()
    for frase in texto.split("\n"):
        toks, vals = tokenizar(frase, f, params)
        ws = set(t for t in toks if t != "<VAL>")
        n = len(params)
        if len(vals) >= n + 1:
            # exemplo: chamada f(...) → argumentos; nome=valor → por nome; senão, primeiros n valores em ordem e o último é a saída
            ex = _heuristica_exemplo(toks, vals, n)
            if ex:
                c["exemplos"].append(ex); continue
        best, bp = 0.0, None
        for p, s in _FRASES_PROP_TREINO:
            j = len(ws & s) / max(1, len(ws | s))
            if j > best:
                best, bp = j, p
        if best >= 0.5:
            c["props"].append(bp)
    c["props"] = sorted(set(c["props"]))
    return c


def _heuristica_exemplo(toks, vals, n):
    posv = [p for p, _ in vals]
    val = dict(vals)
    if "<F>" in toks:
        i = toks.index("<F>")
        if i + 1 < len(toks) and toks[i + 1] == "(":
            fecha = None
            prof = 0
            for j in range(i + 1, len(toks)):
                if toks[j] == "(":
                    prof += 1
                elif toks[j] == ")":
                    prof -= 1
                    if prof == 0:
                        fecha = j; break
            if fecha:
                dentro = [p for p in posv if i < p < fecha]
                fora = [p for p in posv if not i < p < fecha]
                if len(dentro) == n and len(fora) == 1:
                    return [val[p] for p in dentro], val[fora[0]]
    atrib = {}
    for p in posv:
        for back in (1, 2):
            if p - back >= 0 and toks[p - back].startswith("<P"):
                atrib[int(toks[p - back][2:-1])] = p; break
    if len(atrib) == n:
        resto = [p for p in posv if p not in atrib.values()]
        if len(resto) == 1:
            return [val[atrib[i]] for i in range(n)], val[resto[0]]
    if len(posv) == n + 1:
        return [val[p] for p in posv[:n]], val[posv[n]]
    return None

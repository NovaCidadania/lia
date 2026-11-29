"""E4: tarefas de FUNÇÃO COMPLETA com testes executáveis (criar, reparar, modificar, não sei). Tudo sintético e nosso.
Cada função vem de um MOLDE (estrutura) + uma ESPECIFICAÇÃO (escolhas estruturais + constantes). Do mesmo spec saem o código, a
descrição em português e o oráculo (o próprio código de referência, executado aqui — é código nosso).
DIVISÃO POR ESTRUTURA, em dois níveis:
  - composição: a assinatura estrutural (molde + escolhas estruturais, SEM constantes nem nomes) vai inteira para UMA partição;
  - estrutura nova: os moldes `vizinhos` e `digitos` NUNCA aparecem no treino/dev/cal (só no teste: mede generalização a esqueleto novo).
Formato do exemplo: pedido, codigo (entrada), alvo (função completa normalizada por ast.unparse, ou "<nao_sei>"), nome, params,
visivel/oculto (listas de [args, esperado]) — esperado = repr do resultado ou "erro:Tipo"."""
import ast, difflib, hashlib, json, random

from . import repair_dados as RD

VERSAO = "lia-e4-tarefas/1"
NOVOS = ("vizinhos", "digitos")          # moldes reservados: só no teste
FN = ["calcular_frete", "valor_final", "classificar", "validar_pedido", "pontuar", "resumir_vendas", "achar_item", "checar_regra", "aplicar_regra",
      "total_carrinho", "nivel_cliente", "taxa_servico", "faixa_etaria", "conferir", "processar_lote", "avaliar_nota", "medir_estoque", "contar_itens",
      "preco_final", "status_conta", "regra_bonus", "filtrar_valores", "calcular_multa", "aprovar", "selecionar"]
NUM = {"x": ("x", "valor", "n", "quantia", "idade", "nota"), "a": ("a", "x", "base"), "b": ("b", "y", "limite"),
       "lst": ("valores", "itens", "notas", "precos", "dados"), "s": ("texto", "nome", "codigo", "frase"),
       "qtd": ("qtd", "quantidade", "unidades"), "preco": ("preco", "valor_unit", "custo")}
ROTULOS = [("'baixo'", "'medio'", "'alto'"), ("'crianca'", "'jovem'", "'adulto'"), ("'reprovado'", "'recuperacao'", "'aprovado'"), ("'bronze'", "'prata'", "'ouro'")]
FILTROS = {"gt": ("{v} > {K}", "maiores que {K}"), "lt": ("{v} < {K}", "menores que {K}"), "ge": ("{v} >= {K}", "maiores ou iguais a {K}"),
           "le": ("{v} <= {K}", "menores ou iguais a {K}"), "par": ("{v} % 2 == 0", "pares"), "impar": ("{v} % 2 == 1", "ímpares"),
           "ne": ("{v} != {K}", "diferentes de {K}"), "entre": ("{K} <= {v} <= {K2}", "entre {K} e {K2}, inclusive")}
TRANSF = {"id": ("{v}", "{v}"), "quad": ("{v} * {v}", "o quadrado de {v}"), "dobro": ("{v} * 2", "o dobro de {v}"), "mais": ("{v} + {K3}", "{v} mais {K3}")}
EXPR = {"soma": ("{a} + {b}", "a soma de {a} e {b}"), "dif": ("{a} - {b}", "{a} menos {b}"), "prod": ("{a} * {b}", "o produto de {a} e {b}"),
        "div": ("{a} // {b}", "a divisão inteira de {a} por {b}"), "maior": ("max({a}, {b})", "o maior entre {a} e {b}")}
ERROS = {"neg": ("{a} < 0", "{a} for negativo"), "zero_b": ("{b} == 0", "{b} for zero"), "acima": ("{a} > {K}", "{a} for maior que {K}"),
         "iguais": ("{a} == {b}", "{a} e {b} forem iguais")}
CONDS = {"gt": ("{a} > {K}", "{a} é maior que {K}"), "par": ("{a} % 2 == 0", "{a} é par"), "blt": ("{b} < {K}", "{b} é menor que {K}"),
         "ig": ("{a} == {b}", "{a} é igual a {b}"), "soma": ("{a} + {b} > {K}", "{a} + {b} é maior que {K}"), "bne": ("{b} != 0", "{b} não é zero")}


def _k(r, lo=0, hi=20):
    return r.randint(lo, hi)


# ------------------------------------------------------------------ moldes: spec(r) -> dict ; render(spec, nomes) -> (corpo, desc)
def spec_faixa(r):
    n = r.choice((2, 3)); ls = sorted(r.sample(range(1, 40), n - 1))
    return {"m": "faixa", "n": n, "op": r.choice(("<", "<=")), "tipo": r.choice(("int", "str")), "L": ls,
            "rot": r.randrange(len(ROTULOS)), "vals": [_k(r, 0, 50) for _ in range(n)]}


def render_faixa(s, N):
    x = N["x"]; outs = list(ROTULOS[s["rot"]][3 - s["n"]:]) if s["tipo"] == "str" else [str(v) for v in s["vals"]]
    rel = {"<": "menor que", "<=": "menor ou igual a"}[s["op"]]
    linhas, partes = [], []
    for L, o in zip(s["L"], outs):
        linhas += ["    if %s %s %d:" % (x, s["op"], L), "        return %s" % o]; partes.append("%s se %s for %s %d" % (o, x, rel, L))
    linhas.append("    return %s" % outs[-1])
    return linhas, "devolve %s, e %s nos outros casos" % (", ".join(partes), outs[-1]), [x], ("int", -10, 50)


def spec_desconto(r):
    n = r.choice((1, 2)); ls = sorted(r.sample(range(2, 30), n)); ps = sorted(r.sample(range(5, 40, 5), n))
    return {"m": "desconto", "n": n, "L": ls, "P": ps}


def render_desconto(s, N):
    q, p = N["qtd"], N["preco"]
    linhas = ["    total = %s * %s" % (q, p)]; partes = []
    for L, P in sorted(zip(s["L"], s["P"]), reverse=True):
        linhas += ["    if %s >= %d:" % (q, L), "        return total - total * %d // 100" % P]; partes.append("%d %% se %s >= %d" % (P, q, L))
    linhas.append("    return total")
    return linhas, "devolve %s vezes %s com desconto inteiro de %s (vale a primeira regra que se aplica)" % (q, p, " ou ".join(partes)), [q, p], ("int", 0, 40)


def spec_validacao(r):
    e = r.choice(list(EXPR))
    return {"m": "validacao", "erro": "zero_b" if e == "div" else r.choice(list(ERROS)), "expr": e, "K": _k(r, 1, 15)}


def render_validacao(s, N):
    a, b = N["a"], N["b"]
    if s["expr"] == "div" and s["erro"] != "zero_b":     # divisão só com a guarda de zero (pode surgir por modificação)
        s = dict(s, erro="zero_b")
    c, ct = ERROS[s["erro"]]; e, et = EXPR[s["expr"]]
    f = dict(a=a, b=b, K=s["K"])
    return (["    if %s:" % c.format(**f), "        raise ValueError('entrada inválida')", "    return %s" % e.format(**f)],
            "lança ValueError se %s; senão devolve %s" % (ct.format(**f), et.format(**f)), [a, b], ("int", -10, 20))


def spec_agrega(r):
    agg = r.choice(("soma", "conta", "produto", "maior"))
    return {"m": "agrega", "agg": agg, "f": r.choice(list(FILTROS) + ["todos"]), "t": "id" if agg in ("conta", "maior") else r.choice(list(TRANSF)),
            "K": _k(r, 0, 8), "K2": _k(r, 9, 15), "K3": _k(r, 1, 5)}


def render_agrega(s, N):
    l = N["lst"]; f = dict(v="v", K=s["K"], K2=s["K2"], K3=s["K3"])
    tr, tt = TRANSF[s["t"]]; tr, tt = tr.format(**f), tt.format(**f)
    ini, acao = {"soma": ("0", ["total += %s" % tr]), "conta": ("0", ["total += 1"]), "produto": ("1", ["total *= %s" % tr]),
                 "maior": ("None", ["if total is None or v > total:", "    total = v"])}[s["agg"]]
    corpo, ind = ["    total = %s" % ini, "    for v in %s:" % l], "        "
    if s["f"] != "todos":
        corpo.append(ind + "if %s:" % FILTROS[s["f"]][0].format(**f)); ind += "    "
        filt = "os elementos %s" % FILTROS[s["f"]][1].format(**f)
    else:
        filt = "todos os elementos"
    corpo += [ind + x for x in acao] + ["    return total"]
    nome = {"soma": "a soma de %s" % tt, "conta": "a quantidade", "produto": "o produto de %s" % tt, "maior": "o maior valor (None se não houver)"}[s["agg"]]
    return corpo, "devolve %s, considerando %s de %s" % (nome, filt, l), [l], ("lst", -5, 15)


def spec_busca(r):
    return {"m": "busca", "modo": r.choice(("valor", "indice")), "f": r.choice(list(FILTROS)), "K": _k(r, 0, 8), "K2": _k(r, 9, 15), "D": r.choice((-1, 0, None))}


def render_busca(s, N):
    l = N["lst"]; f = dict(v="v", K=s["K"], K2=s["K2"]); c, ct = FILTROS[s["f"]]
    if s["modo"] == "valor":
        corpo = ["    for v in %s:" % l, "        if %s:" % c.format(**f), "            return v", "    return %r" % s["D"]]
        return corpo, "devolve o primeiro elemento de %s entre os %s, ou %r se não houver" % (l, ct.format(**f), s["D"]), [l], ("lst", -5, 15)
    corpo = ["    for i in range(len(%s)):" % l, "        if %s:" % c.format(**dict(f, v="%s[i]" % l)), "            return i", "    return -1"]
    return corpo, "devolve o índice do primeiro elemento de %s entre os %s, ou -1 se não houver" % (l, ct.format(**f)), [l], ("lst", -5, 15)


def spec_booleana(r):
    c1, c2 = r.sample(list(CONDS), 2)
    return {"m": "booleana", "c1": c1, "c2": c2, "op": r.choice(("and", "or")), "K": _k(r, 0, 10)}


def render_booleana(s, N):
    a, b = N["a"], N["b"]; f = dict(a=a, b=b, K=s["K"])
    c1, t1 = CONDS[s["c1"]]; c2, t2 = CONDS[s["c2"]]
    return (["    return %s %s %s" % (c1.format(**f), s["op"], c2.format(**f))],
            "diz se %s %s %s" % (t1.format(**f), {"and": "e", "or": "ou"}[s["op"]], t2.format(**f)), [a, b], ("int", -10, 15))


def spec_texto(r):
    return {"m": "texto", "modo": r.choice(("conta", "comeca", "termina", "tamanho", "maiusc")), "c": r.choice("abxo"), "lo": _k(r, 1, 4), "hi": _k(r, 5, 9)}


def render_texto(s, N):
    t = N["s"]
    if s["modo"] == "conta":
        return (["    n = 0", "    for ch in %s:" % t, "        if ch == %r:" % s["c"], "            n += 1", "    return n"],
                "conta quantas vezes a letra %r aparece em %s" % (s["c"], t), [t], ("str", 0, 0))
    if s["modo"] == "comeca":
        return ["    return %s.startswith(%r)" % (t, s["c"])], "diz se %s começa com %r" % (t, s["c"]), [t], ("str", 0, 0)
    if s["modo"] == "termina":
        return ["    return %s.endswith(%r)" % (t, s["c"])], "diz se %s termina com %r" % (t, s["c"]), [t], ("str", 0, 0)
    if s["modo"] == "tamanho":
        return (["    return %d <= len(%s) <= %d" % (s["lo"], t, s["hi"])], "diz se %s tem entre %d e %d caracteres, inclusive" % (t, s["lo"], s["hi"]), [t], ("str", 0, 0))
    return (["    n = 0", "    for ch in %s:" % t, "        if ch.isupper():", "            n += 1", "    return n"], "conta as letras maiúsculas de %s" % t, [t], ("str", 0, 0))


def spec_tabela(r):
    ks = r.sample("abcdefg", 3)
    return {"m": "tabela", "ks": ks, "vs": [_k(r, 1, 50) for _ in ks], "D": r.choice((0, -1)), "mult": r.random() < 0.5}


def render_tabela(s, N):
    t, q = N["s"], N["qtd"]
    tab = "{%s}" % ", ".join("%r: %d" % (k, v) for k, v in zip(s["ks"], s["vs"]))
    desc_tab = ", ".join("%r custa %d" % (k, v) for k, v in zip(s["ks"], s["vs"]))
    if s["mult"]:
        return (["    precos = %s" % tab, "    if %s not in precos:" % t, "        return %d" % s["D"], "    return precos[%s] * %s" % (t, q)],
                "devolve o preço do item %s (%s) vezes %s, ou %d se o item não existir" % (t, desc_tab, q, s["D"]), [t, q], ("item", 0, 10))
    return (["    precos = %s" % tab, "    return precos.get(%s, %d)" % (t, s["D"])], "devolve o preço do item %s (%s), ou %d se o item não existir" % (t, desc_tab, s["D"]), [t], ("item", 0, 0))


def spec_limita(r):
    lo = _k(r, -5, 5)
    return {"m": "limita", "estilo": r.choice(("if", "minmax")), "lo": lo, "hi": lo + _k(r, 3, 20)}


def render_limita(s, N):
    x = N["x"]; d = "limita %s ao intervalo de %d até %d" % (x, s["lo"], s["hi"])
    if s["estilo"] == "minmax":
        return ["    return min(max(%s, %d), %d)" % (x, s["lo"], s["hi"])], d, [x], ("int", -15, 30)
    return (["    if %s < %d:" % (x, s["lo"]), "        return %d" % s["lo"], "    if %s > %d:" % (x, s["hi"]), "        return %d" % s["hi"], "    return %s" % x], d, [x], ("int", -15, 30))


def spec_mapa(r):
    return {"m": "mapa", "t": r.choice(list(TRANSF)), "f": r.choice(list(FILTROS) + ["todos"]), "K": _k(r, 0, 8), "K2": _k(r, 9, 15), "K3": _k(r, 1, 5)}


def render_mapa(s, N):
    l = N["lst"]; f = dict(v="v", K=s["K"], K2=s["K2"], K3=s["K3"]); tr, tt = TRANSF[s["t"]]
    cond = "" if s["f"] == "todos" else " if %s" % FILTROS[s["f"]][0].format(**f)
    filt = "de todos os elementos" if s["f"] == "todos" else "dos elementos %s" % FILTROS[s["f"]][1].format(**f)
    return ["    return [%s for v in %s%s]" % (tr.format(**f), l, cond)], "devolve a lista com %s, para cada v %s de %s, na ordem" % (tt.format(**f), filt, l), [l], ("lst", -5, 15)


def spec_acumulado(r):
    return {"m": "acumulado", "K": _k(r, 5, 40), "inclui": r.choice((True, False))}


def render_acumulado(s, N):
    l = N["lst"]
    if s["inclui"]:
        corpo = ["    total = 0", "    for v in %s:" % l, "        total += v", "        if total > %d:" % s["K"], "            break", "    return total"]
        return corpo, "soma os elementos de %s em ordem e para logo depois que o total passar de %d" % (l, s["K"]), [l], ("lst", 0, 15)
    corpo = ["    total = 0", "    for v in %s:" % l, "        if total + v > %d:" % s["K"], "            break", "        total += v", "    return total"]
    return corpo, "soma os elementos de %s em ordem enquanto o total não passar de %d" % (l, s["K"]), [l], ("lst", 0, 15)


def spec_vizinhos(r):     # ESTRUTURA NOVA (só teste)
    return {"m": "vizinhos", "op": r.choice(("<", ">", "==", "!=")), "dif": r.choice((None, _k(r, 1, 5)))}


def render_vizinhos(s, N):
    l = N["lst"]; rel = {"<": "menores que", ">": "maiores que", "==": "iguais a", "!=": "diferentes de"}[s["op"]]
    if s["dif"] is None:
        return (["    n = 0", "    for i in range(1, len(%s)):" % l, "        if %s[i] %s %s[i - 1]:" % (l, s["op"], l), "            n += 1", "    return n"],
                "conta quantos elementos de %s são %s o anterior" % (l, rel), [l], ("lst", -5, 15))
    return (["    n = 0", "    for i in range(1, len(%s)):" % l, "        if abs(%s[i] - %s[i - 1]) > %d:" % (l, l, s["dif"]), "            n += 1", "    return n"],
            "conta quantas vezes dois elementos vizinhos de %s diferem em mais de %d" % (l, s["dif"]), [l], ("lst", -5, 15))


def spec_digitos(r):      # ESTRUTURA NOVA (só teste)
    return {"m": "digitos", "agg": r.choice(("soma", "conta")), "f": r.choice(("par", "impar", "gt", "todos")), "K": _k(r, 2, 7)}


def render_digitos(s, N):
    x = N["x"]; f = dict(v="d", K=s["K"], K2=9)
    cond = None if s["f"] == "todos" else FILTROS[s["f"]][0].format(**f)
    op = "total += d" if s["agg"] == "soma" else "total += 1"
    corpo = ["    total = 0", "    while %s > 0:" % x, "        d = %s %% 10" % x] + (["        if %s:" % cond, "            " + op] if cond else ["        " + op]) + \
            ["        %s = %s // 10" % (x, x), "    return total"]
    filt = "todos os dígitos" if not cond else "os dígitos %s" % FILTROS[s["f"]][1].format(**f)
    return corpo, "%s %s de %s (decimal, %s >= 0)" % ({"soma": "soma", "conta": "conta"}[s["agg"]], filt, x, x), [x], ("nat", 0, 99999)


MOLDES = {k[5:]: (v, globals()["render_" + k[5:]]) for k, v in dict(globals()).items() if k.startswith("spec_")}
ESTRUTURAIS = {"faixa": ("n", "op", "tipo"), "desconto": ("n",), "validacao": ("erro", "expr"), "agrega": ("agg", "f", "t"), "busca": ("modo", "f"),
               "booleana": ("c1", "c2", "op"), "texto": ("modo",), "tabela": ("mult",), "limita": ("estilo",), "mapa": ("t", "f"), "acumulado": ("inclui",),
               "vizinhos": ("op", "dif_tipo"), "digitos": ("agg", "f")}


def canon(spec):
    """forma canônica: escolhas que NÃO mudam o código não podem mudar a assinatura (senão a mesma função cai em duas partições)"""
    s = dict(spec)
    if s["m"] == "validacao" and s["expr"] == "div":
        s["erro"] = "zero_b"
    if s["m"] == "agrega" and s["agg"] in ("conta", "maior"):
        s["t"] = "id"
    return s


def assinatura(spec):
    spec = canon(spec)
    s = dict(spec, dif_tipo=spec.get("dif") is None)
    if s.get("f") in ("par", "impar"):     # par/ímpar diferem só por uma constante: mesma estrutura
        s["f"] = "paridade"
    return spec["m"] + "|" + "|".join("%s=%s" % (k, s[k]) for k in ESTRUTURAIS[spec["m"]])


def particao_de(assin):
    """composição inteira numa só partição; moldes novos só no teste"""
    if assin.split("|")[0] in NOVOS:
        return "teste"
    h = int(hashlib.sha256(("e4|" + assin).encode()).hexdigest(), 16) % 100
    return "treino" if h < 70 else "dev" if h < 80 else "cal" if h < 90 else "teste"


def sortear_nomes(r):
    nomes = {k: r.choice(v) for k, v in NUM.items()}
    if nomes["a"] == nomes["b"]:
        nomes["b"] = "y" if nomes["a"] != "y" else "b"
    return nomes, r.choice(FN)


def montar(spec, nomes, nome):
    spec = canon(spec)
    corpo, desc, params, ent = MOLDES[spec["m"]][1](spec, nomes)
    src = "def %s(%s):\n%s\n" % (nome, ", ".join(params), "\n".join(corpo))
    return normalizar(src), desc, params, ent


def normalizar(src):
    return ast.unparse(ast.parse(src)) + "\n"


def entrada(ent, n_params, r):
    tipo, lo, hi = ent
    if tipo == "int":
        return [r.randint(lo, hi) for _ in range(n_params)]
    if tipo == "nat":
        return [r.choice((r.randint(0, 99), r.randint(0, 99999)))]
    if tipo == "lst":
        return [[r.randint(lo, hi) for _ in range(r.randint(0, 7))]]
    if tipo == "str":
        return ["".join(r.choice("abxoAB c") for _ in range(r.randint(0, 9)))]
    if tipo == "item":
        return [r.choice("abcdefg"), r.randint(0, 10)][:n_params]
    raise ValueError(tipo)


def executar(src, nome, args):
    res = RD._ex(src, nome, args)
    return repr(res[1]) if res[0] == "ok" else "erro:%s" % res[1]


def casos(src, nome, ent, n_params, r, n=40):
    out, vistos = [], set()
    for _ in range(n * 4):
        a = entrada(ent, n_params, r); k = json.dumps(a)
        if k not in vistos:
            vistos.add(k); out.append(a)
        if len(out) >= n:
            break
    return [[a, executar(src, nome, a)] for a in out]


def _mutar(src, r):
    """defeito: troca atômica (operador/constante/...) ou variável errada"""
    if r.random() < 0.75:
        cs = RD.candidatos(src)
        return RD.aplicar(src, r.choice(cs)) if cs else None
    from .repair_oos import _variavel
    return _variavel(src, r)


ACOPLADAS = {"faixa": ("n", "L", "vals"), "desconto": ("n", "L", "P")}   # chaves que só fazem sentido juntas (nº de faixas e listas)


def _modificar(spec, r):
    """redesenha UMA escolha do spec (estrutural ou constante) mantendo o molde; chaves acopladas são redesenhadas juntas"""
    for _ in range(20):
        novo = MOLDES[spec["m"]][0](r)
        k = r.choice([k for k in spec if k != "m"])
        grupo = ACOPLADAS.get(spec["m"], ()) if k in ACOPLADAS.get(spec["m"], ()) else (k,)
        s2 = canon(dict(spec, **{g: novo[g] for g in grupo}))
        if s2 != canon(spec):
            return s2
    return None


NAO_SEI = ["Faça {f} enviar um e-mail para o gerente com o resultado.", "Altere {f} para ler os valores do arquivo config.txt.",
           "Faça {f} salvar o resultado no banco de dados da empresa.", "Corrija a função {g}, que está dando resultado errado.",
           "Faça {f} devolver True e False ao mesmo tempo.", "Mude {f} para consultar a cotação do dólar na internet.",
           "Altere {f} para que ela adivinhe o que o usuário quer."]


def tarefa(r, spec, tipo, ident):
    nomes, nome = sortear_nomes(r)
    src, desc, params, ent = montar(spec, nomes, nome)
    np_ = len(params); stub = normalizar("def %s(%s):\n    pass\n" % (nome, ", ".join(params)))
    base = {"id": ident, "tipo": tipo, "molde": spec["m"], "assinatura": assinatura(spec), "spec": spec, "nome": nome, "params": params}
    cs = casos(src, nome, ent, np_, r)
    if tipo == "nao_sei":
        g = r.choice([x for x in FN if x != nome])
        return dict(base, pedido=r.choice(NAO_SEI).format(f=nome, g=g), codigo=src, alvo="<nao_sei>", visivel=[], oculto=[])
    if tipo == "criar":     # exemplos informativos: saídas diferentes entre si quando possível
        ex = [cs[0]] + [c for c in cs[1:] if c[1] != cs[0][1]][:1]
        ex = ex if len(ex) == 2 else cs[:2]
        cs = ex + [c for c in cs if c not in ex]
        exs = "; ".join("%s(%s) == %s" % (nome, ", ".join(repr(a) for a in x[0]), x[1]) for x in ex)
        ped = "Escreva a função %s(%s) que %s. Exemplos: %s." % (nome, ", ".join(params), desc, exs)
        return dict(base, pedido=ped, codigo=stub, alvo=src, visivel=cs[:3], oculto=cs[3:15])
    if tipo == "reparar":
        ruim = _mutar(src, r)
        if not ruim:
            return None
        try:
            ruim = normalizar(ruim)
        except SyntaxError:
            return None
        if ruim == src:
            return None
        dif = [c for c in cs if executar(ruim, nome, c[0]) != c[1]]
        if not dif:
            return None
        a, exp = dif[0]; got = executar(ruim, nome, a)
        ped = "Corrija %s, que deveria fazer o seguinte: %s. Com %s(%s) ela devolve %s, mas o esperado é %s." % (nome, desc, nome, ", ".join(repr(x) for x in a), got, exp)
        resto = [c for c in cs if c is not dif[0]]
        return dict(base, pedido=ped, codigo=ruim, alvo=src, visivel=[dif[0]] + resto[:2], oculto=resto[2:14])
    # modificar: P (entrada) -> P' (alvo); testes do comportamento novo + regressão
    s2 = _modificar(spec, r)
    if not s2:
        return None
    src2, desc2, params2, _ = montar(s2, nomes, nome)       # mesmos nomes: só o comportamento pedido muda
    if params2 != params:
        return None
    cs2 = [[a, executar(src2, nome, a)] for a, _ in cs]
    novo = [c2 for c, c2 in zip(cs, cs2) if c[1] != c2[1]]; reg = [c2 for c, c2 in zip(cs, cs2) if c[1] == c2[1]]
    if len(novo) < 2 or len(reg) < 2 or src2 == src:
        return None
    ped = "Altere %s. Hoje ela %s. Depois da mudança, ela %s." % (nome, desc, desc2)
    return dict(base, pedido=ped, codigo=src, alvo=src2, visivel=[novo[0], reg[0], novo[1]], oculto=novo[2:9] + reg[1:8],
                spec_novo=s2, assinatura_nova=assinatura(s2))


TIPOS = (("criar", 0.35), ("reparar", 0.30), ("modificar", 0.30), ("nao_sei", 0.05))


def gerar_particao(nome, n, semente, permitido):
    r = random.Random("%s|%s|%s" % (VERSAO, nome, semente)); out, tent = [], 0
    moldes = [m for m in MOLDES if (m in NOVOS) == (nome == "teste_novo")]
    while len(out) < n:
        tent += 1
        if tent > n * 100:
            raise RuntimeError("não gerei %s" % nome)
        spec = MOLDES[r.choice(moldes)][0](r)
        if not permitido(assinatura(spec)):
            continue
        u = r.random(); acc = 0
        for tipo, p in TIPOS:
            acc += p
            if u < acc:
                break
        t = tarefa(r, spec, tipo, "%s-%05d" % (nome, len(out)))
        if t is None or (tipo == "modificar" and not permitido(t["assinatura_nova"])):
            continue
        out.append(t)
    return out


def gerar(semente=1, n_treino=60000, n_dev=400, n_cal=400, n_teste=400, n_teste_novo=200):
    ds = {"treino": gerar_particao("treino", n_treino, semente, lambda a: particao_de(a) == "treino"),
          "dev": gerar_particao("dev", n_dev, semente, lambda a: particao_de(a) == "dev"),
          "cal": gerar_particao("cal", n_cal, semente, lambda a: particao_de(a) == "cal"),
          "teste": gerar_particao("teste", n_teste, semente, lambda a: particao_de(a) == "teste" and a.split("|")[0] not in NOVOS),
          "teste_novo": gerar_particao("teste_novo", n_teste_novo, semente, lambda a: True)}
    h = lambda v: hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()  # noqa: E731
    man = {"formato": "lia-e4-dataset/1", "gerador": VERSAO, "semente": semente, "licenca": "próprio (sintético)", "moldes_novos_so_teste": list(NOVOS),
           "particoes": {k: {"n": len(v), "hash": h(v), "tipos": {t: sum(e["tipo"] == t for e in v) for t, _ in TIPOS},
                             "assinaturas": len({e["assinatura"] for e in v}), "moldes": sorted({e["molde"] for e in v})} for k, v in ds.items()}}
    man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode()).hexdigest()
    return ds, man


def sem_vazamento(ds):
    """assinaturas estruturais (entrada e alvo) e alvos não podem cruzar partições; moldes novos fora de treino/dev/cal"""
    erros = []
    def ass(v):
        return {e["assinatura"] for e in v} | {e.get("assinatura_nova") for e in v if e.get("assinatura_nova")}
    ks = list(ds)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            if {a, b} == {"teste", "teste_novo"}:
                continue
            if ass(ds[a]) & ass(ds[b]):
                erros.append("assinaturas em comum: %s/%s" % (a, b))
            if {e["alvo"] for e in ds[a] if e["alvo"] != "<nao_sei>"} & {e["alvo"] for e in ds[b] if e["alvo"] != "<nao_sei>"}:
                erros.append("alvos idênticos: %s/%s" % (a, b))
    for k in ("treino", "dev", "cal"):
        if k in ds and {e["molde"] for e in ds[k]} & set(NOVOS):
            erros.append("molde novo em %s" % k)
    return erros


def linhas_mudadas(a, b):
    return sum(1 for l in difflib.ndiff(a.splitlines(), b.splitlines()) if l[:1] in "+-")

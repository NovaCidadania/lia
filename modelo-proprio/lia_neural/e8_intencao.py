"""E8: intenção ESTRUTURADA entre o pedido e o ranking de patches.

Hipótese estreita: com o pedido convertido em campos verificáveis (operação, operandos, limite), um modelo pequeno
consegue escolher o patch compatível com o pedido, coisa que o ranking ponta a ponta do E7 não conseguiu (usa_pedido 0,49 / 0,45).

Este módulo define:
  * o ESQUEMA da intenção e sua validação estrita (saída inválida nunca vira patch);
  * `analisar(fonte, cid)`: o que um candidato enumerado faz (classe do nó, operador novo, operandos) — determinístico;
  * a GRAMÁTICA dos pedidos em português (molduras × operações) e a divisão das COMBINAÇÕES (operação, moldura) entre
    treino / dev / teste: dev e teste usam combinações que o treino nunca viu, com palavras que o treino viu;
  * o gerador de tarefas (programas da gramática do E5; famílias do treino / dev_novo / teste do E5), com pares
    `mesmo_codigo` (mesmo código, pedidos diferentes, consertos diferentes), `mesmo_pedido` (mesmo texto, códigos diferentes)
    e itens simples, balanceados por (classe|operação do conserto, terço do arquivo).
O pedido NÃO traz a saída atual do código ("hoje dá"): o texto de um par `mesmo_pedido` é idêntico."""
import ast, hashlib, json, random, re

from . import e4_sandbox as SB, e5_programas as P, e6_contrafactual as X

VERSAO = "lia-e8-intencao/1"

# ------------------------------------------------------------------ esquema
OPS_CMP = ("menor", "menor_igual", "maior", "maior_igual", "igual", "diferente")
OPS_ARIT = ("somar", "subtrair", "multiplicar")
OPS_MM = ("minimo", "maximo")
OPS = OPS_CMP + OPS_ARIT + OPS_MM + ("usar_constante",)
CLASSE = dict([(o, "cmp") for o in OPS_CMP] + [(o, "arit") for o in OPS_ARIT] + [(o, "minmax") for o in OPS_MM] + [("usar_constante", "const")])
TOK = {"<": "menor", "<=": "menor_igual", ">": "maior", ">=": "maior_igual", "==": "igual", "!=": "diferente", "+": "somar", "-": "subtrair",
       "*": "multiplicar", "+=": "somar", "-=": "subtrair", "*=": "multiplicar", "min": "minimo", "max": "maximo"}
FLIP = {"menor": "maior", "menor_igual": "maior_igual", "maior": "menor", "maior_igual": "menor_igual", "igual": "igual", "diferente": "diferente"}
NEG = {"menor": "maior_igual", "menor_igual": "maior", "maior": "menor_igual", "maior_igual": "menor", "igual": "diferente", "diferente": "igual"}
COMUTATIVAS = {"somar", "multiplicar", "minimo", "maximo", "igual", "diferente"}
CAMPOS = ("alvo", "operacao", "operandos", "limite", "exemplos")
_ID = re.compile(r"^[A-Za-z_]\w*$")


def _operando_ok(x):
    return isinstance(x, str) and (bool(_ID.match(x)) or bool(re.match(r"^-?\d+$", x)))


def validar(it, ctx):
    """esquema estrito -> (True, None) ou (False, motivo). ctx: {'fonte', 'nome'}. Nomes precisam existir no código."""
    if not isinstance(it, dict) or set(it) != set(CAMPOS):
        return False, "campos"
    if it["alvo"] != ctx["nome"]:
        return False, "alvo"
    if it["operacao"] not in OPS:
        return False, "operacao"
    ops = it["operandos"]
    n = 1 if it["operacao"] == "usar_constante" else 2
    if not isinstance(ops, list) or len(ops) != n or not all(_operando_ok(o) for o in ops):
        return False, "operandos"
    nomes = set(re.findall(r"[A-Za-z_]\w*", ctx["fonte"]))
    if any(_ID.match(o) and o not in nomes for o in ops):
        return False, "operando_inexistente"
    lim = it["limite"]
    if it["operacao"] == "usar_constante":
        if not isinstance(lim, int) or isinstance(lim, bool) or not 0 <= lim <= 10:
            return False, "limite"
    elif lim is not None:
        return False, "limite"
    ex = it["exemplos"]
    if not isinstance(ex, list) or not ex or not all(isinstance(e, list) and len(e) == 2 and isinstance(e[0], list) and isinstance(e[1], str) for e in ex):
        return False, "exemplos"
    return True, None


def canonica(it):
    """forma canônica para comparar intenções equivalentes: (operação, operandos) com operandos ordenados quando a operação é
    comutativa e, nas comparações, orientados (a ≤ b em ordem lexicográfica, invertendo a relação)."""
    op, ops = it["operacao"], list(it["operandos"])
    if CLASSE.get(op) == "cmp" and len(ops) == 2 and ops[1] < ops[0]:
        op, ops = FLIP[op], [ops[1], ops[0]]
    elif op in COMUTATIVAS and len(ops) == 2:
        ops = sorted(ops)
    return (op, tuple(ops), it.get("limite"))


# ------------------------------------------------------------------ o que um candidato enumerado faz
def _simples(n):
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Constant) and type(n.value) is int:
        return str(n.value)
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant) and type(n.operand.value) is int:
        return str(-n.operand.value)
    return None


def _cid(cid):
    ln, c0, c1, novo = cid[1:].split("_", 3)
    return int(ln), int(c0), int(c1), novo


def analisar(fonte, cid):
    """o candidato `cid` aplicado a `fonte` -> {'classe', 'op', 'esq', 'dir', 'nomes', 'novo'}; classe ∈ cmp | arit | minmax | const | outra.
    esq/dir são o operando como texto quando simples (nome ou inteiro), senão None."""
    ln, c0, c1, novo = _cid(cid)
    src = P.aplicar_mut(fonte, (ln, c0, c1, novo))
    linha = src.split("\n")[ln - 1]
    base = {"classe": "outra", "op": None, "esq": None, "dir": None, "novo": novo, "linha": ln,
            "nomes": sorted(set(re.findall(r"[A-Za-z_]\w*", linha)) - P.PROIBIDOS - {"if", "elif", "while", "return"})}
    try:
        arv = ast.parse(src)
    except SyntaxError:
        return base
    sob_not = {id(n.operand) for n in ast.walk(arv) if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not)}
    for n in ast.walk(arv):
        if getattr(n, "lineno", None) != ln:
            continue
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b = n.left, n.comparators[0]
            if a.end_col_offset <= c0 < b.col_offset:
                return dict(base, classe="cmp", op=TOK.get(novo), esq=_simples(a), dir=_simples(b), sob_not=id(n) in sob_not)
        if isinstance(n, ast.BinOp) and type(n.op) in (ast.Add, ast.Sub, ast.Mult):
            a, b = n.left, n.right
            if a.end_col_offset <= c0 < b.col_offset:
                return dict(base, classe="arit", op=TOK.get(novo), esq=_simples(a), dir=_simples(b))
        if isinstance(n, ast.AugAssign) and type(n.op) in (ast.Add, ast.Sub, ast.Mult):
            if n.target.end_col_offset <= c0 < n.value.col_offset:
                return dict(base, classe="arit", op=TOK.get(novo), esq=_simples(n.target), dir=_simples(n.value))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("min", "max") and n.func.col_offset == c0 and len(n.args) == 2:
            return dict(base, classe="minmax", op=TOK.get(novo), esq=_simples(n.args[0]), dir=_simples(n.args[1]))
    if novo.isdigit():
        # constante: o operando "do outro lado" no nó simples que a contém
        for n in ast.walk(arv):
            pares = []
            if isinstance(n, ast.Compare) and len(n.ops) == 1:
                pares = [(n.left, n.comparators[0])]
            elif isinstance(n, ast.BinOp):
                pares = [(n.left, n.right)]
            elif isinstance(n, ast.AugAssign):
                pares = [(n.target, n.value)]
            for a, b in pares:
                for k, o in ((b, a), (a, b)):
                    if isinstance(k, ast.Constant) and k.lineno == ln and k.col_offset == c0:
                        return dict(base, classe="const", op="usar_constante", esq=_simples(o), dir=novo)
        return dict(base, classe="const", op="usar_constante", esq=None, dir=novo)
    return base


def intencao_do_conserto(a):
    """intenção semântica (op, x, y, limite) do conserto analisado, se ele é de um tipo coberto e tem operandos simples; senão None"""
    if a["classe"] in ("cmp", "arit", "minmax") and a["op"] in OPS and a["esq"] and a["dir"] and a["esq"] != a["dir"] and not a.get("sob_not"):
        return {"operacao": a["op"], "operandos": [a["esq"], a["dir"]], "limite": None}
    if a["classe"] == "const" and a["esq"] and _ID.match(a["esq"]):
        return {"operacao": "usar_constante", "operandos": [a["esq"]], "limite": int(a["novo"])}
    return None


# ------------------------------------------------------------------ gramática dos pedidos
REL = {"menor": ("menor que", "abaixo de", "menos que"), "menor_igual": ("menor ou igual a", "no máximo", "até"),
       "maior": ("maior que", "acima de", "mais que"), "maior_igual": ("maior ou igual a", "pelo menos", "no mínimo"),
       "igual": ("igual a", "exatamente"), "diferente": ("diferente de", "distinto de")}
MAIS = {"somar": "mais", "subtrair": "menos", "multiplicar": "vezes"}
IMP = {"somar": ("some {y} a {x}", "acrescente {y} a {x}"), "subtrair": ("tire {y} de {x}", "subtraia {y} de {x}"),
       "multiplicar": ("multiplique {x} por {y}",)}
MOLDURAS = {"cmp": ("dir", "inv", "neg", "cond", "negcond"), "arit": ("dir", "imp", "neg"), "minmax": ("dir", "lim", "neg"),
            "const": ("dir", "imp", "neg")}
# combinações (operação, moldura) fora do treino — fixas e pré-registradas; o resto é do treino.
# Cada operação e cada moldura continuam com pelo menos uma combinação no treino (conferido em `cobertura()`), e nenhuma combinação
# reservada leva uma palavra exclusiva (os verbos de `imp` são exclusivos de cada operação, então `imp` nunca é reservada).
COMBOS_DEV = {("menor", "neg"), ("maior_igual", "inv"), ("igual", "negcond"), ("menor_igual", "cond"), ("diferente", "dir"), ("maior", "negcond"),
              ("somar", "dir"), ("multiplicar", "neg"), ("maximo", "neg")}
COMBOS_TESTE = {("maior", "neg"), ("menor_igual", "inv"), ("diferente", "negcond"), ("maior_igual", "cond"), ("igual", "dir"), ("menor", "negcond"),
                ("somar", "neg"), ("subtrair", "dir"), ("minimo", "lim")}


def grupo_combo(op, mold):
    return "dev" if (op, mold) in COMBOS_DEV else "teste" if (op, mold) in COMBOS_TESTE else "treino"


def molduras_de(op, grupo):
    return [m for m in MOLDURAS[CLASSE[op]] if grupo_combo(op, m) == grupo]


def cobertura():
    """-> lista de problemas: operação ou moldura sem combinação no treino"""
    erros = []
    for op in OPS:
        if not molduras_de(op, "treino"):
            erros.append("operação %s sem combinação no treino" % op)
    for cl, ms in MOLDURAS.items():
        for m in ms:
            if not [op for op in OPS if CLASSE[op] == cl and grupo_combo(op, m) == "treino"]:
                erros.append("moldura %s/%s sem combinação no treino" % (cl, m))
    return erros


def frase(r, intencao, mold, errado=None):
    """texto da instrução e a intenção-ouro TAL COMO DITA (a ordem dos operandos segue a frase; ver `canonica`).
    `errado`: o valor atual (com defeito) quando a moldura o cita como distrator."""
    op, ops, lim = intencao["operacao"], intencao["operandos"], intencao["limite"]
    cl = CLASSE[op]
    if cl == "cmp":
        a, b = ops
        if mold == "dir":
            return "%s deve ser %s %s" % (a, r.choice(REL[op]), b), (op, [a, b])
        if mold == "inv":
            return "%s deve ser %s %s" % (b, r.choice(REL[FLIP[op]]), a), (FLIP[op], [b, a])
        if mold == "neg":
            return "%s não deve ser %s %s" % (a, r.choice(REL[NEG[op]]), b), (op, [a, b])
        if mold == "cond":
            return "a condição só vale quando %s é %s %s" % (a, r.choice(REL[op]), b), (op, [a, b])
        return "a condição deve falhar quando %s é %s %s" % (a, r.choice(REL[NEG[op]]), b), (op, [a, b])
    if cl == "arit":
        x, y = ops
        if mold == "dir":
            return "use %s %s %s" % (x, MAIS[op], y), (op, [x, y])
        if mold == "imp":
            return r.choice(IMP[op]).format(x=x, y=y), (op, [x, y])
        outro = r.choice([o for o in OPS_ARIT if o != op])
        return "use %s %s %s, e não %s %s %s" % (x, MAIS[op], y, x, MAIS[outro], y), (op, [x, y])
    if cl == "minmax":
        x, y = ops
        if mold == "dir":
            return "use o %s entre %s e %s" % ("menor" if op == "minimo" else "maior", x, y), (op, [x, y])
        if mold == "lim":
            return "use %s, mas %s %s" % (x, "no máximo" if op == "minimo" else "pelo menos", y), (op, [x, y])
        return "não use o %s entre %s e %s" % ("maior" if op == "minimo" else "menor", x, y), (op, [x, y])
    x = ops[0]
    if mold == "dir":
        return "o número usado com %s deve ser %d" % (x, lim), (op, [x])
    if mold == "imp":
        return "use %d junto de %s" % (lim, x), (op, [x])
    return "não use %s com %s; o certo é %d" % (errado if errado is not None else r.choice([k for k in range(11) if k != lim]), x, lim), (op, [x])


INICIAIS = {"o", "a", "use", "some", "acrescente", "tire", "subtraia", "multiplique", "não"}
ABERTURAS = ("Em {f}, {c}.", "Corrija {f}: {c}.", "Na função {f}, {c}.", "{C}, em {f}.", "Conserte {f}. {C}.")


def montar_pedido(r, f, clausula, ents, ref):
    ab = r.choice(ABERTURAS)
    w = clausula.split(" ")[0]          # nunca muda a caixa de um nome do código
    instr = ab.format(f=f, c=clausula, C=clausula[0].upper() + clausula[1:] if w in INICIAIS else clausula)
    est = r.randrange(3)
    ex = "\n".join(P._fmt_caso(None, f, ents[i], ref[i], ref[i], est) for i in range(5))
    return instr, instr + "\nExemplos:\n" + ex


def instrucao(pedido):
    return pedido.split("\nExemplos:\n")[0]


def exemplos_do_pedido(pedido, nome):
    """campo 'exemplos' da intenção: extraído do texto de forma determinística (não é aprendido)"""
    out = []
    partes = pedido.split("\nExemplos:\n")
    if len(partes) != 2:
        return out
    for l in partes[1].split("\n"):
        m = re.match(r"^(?:entrada )?%s\((.*)\)(?: == | deveria devolver | → esperado )(.+)$" % re.escape(nome), l.strip())
        if not m:
            continue
        try:
            args = list(ast.literal_eval("(" + m.group(1) + ",)")) if m.group(1).strip() else []
        except (ValueError, SyntaxError):
            continue
        out.append([args, m.group(2).strip()])
    return out


# ------------------------------------------------------------------ partições
# código: famílias do E5 (treino → treino; dev → dev_novo; teste → teste) e nomes dos conjuntos do E5 da mesma partição.
# pedido: combinações (operação, moldura) do grupo da partição; `dev_comp` = famílias e combinações do treino, programas novos.
PARTE_E5 = {"treino": "treino", "dev_comp": "treino", "dev": "dev_novo", "teste": "teste"}
GRUPO = {"treino": "treino", "dev_comp": "treino", "dev": "dev", "teste": "teste"}


def programa(r, part):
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


def _molduras(op, part):
    """molduras da partição: no treino e no dev_comp, as do treino; no dev e no teste, só as combinações novas daquele grupo"""
    ms = molduras_de(op, GRUPO[part])
    return ms, GRUPO[part] != "treino"


def _coberto(S, cid, p, part):
    """o candidato `cid` de S, se coberto pelo esquema -> (cid, analise, intencao, chave) ou None. Exige que `cid` esteja na enumeração
    do runtime e que o patch por conteúdo não seja ambíguo."""
    a = analisar(S, cid); it = intencao_do_conserto(a)
    if it is None:
        return None
    if GRUPO[part] != "treino" and not molduras_de(it["operacao"], GRUPO[part]):
        return None                                  # dev/teste: só operações com combinação nova nesse grupo (usar_constante fica fora)
    ln, c0, c1, novo = _cid(cid)
    if (ln, c0, c1, novo) not in P.mutacoes(S, X._ints(p, S)):
        return None
    dest = P.aplicar_mut(S, (ln, c0, c1, novo))
    if P.aplicar_patch_conteudo(S, P.texto_patch(S, ln, dest.split("\n")[ln - 1]))[1] is not None:
        return None
    tot = len(S.rstrip("\n").split("\n"))
    return cid, a, it, (CLASSE[it["operacao"]], "%s|t%d" % (it["operacao"], min(2, 3 * (ln - 1) // max(1, tot))))


class Balanco:
    """escolhe a opção cuja CLASSE (cmp/arit/minmax/const) foi a menos usada e, dentro dela, a (operação, terço do arquivo) menos usada"""
    def __init__(self):
        self.cl, self.c = {}, {}

    def peso(self, k):
        return (self.cl.get(k[0], 0), self.c.get(k, 0))

    def usar(self, k):
        self.cl[k[0]] = self.cl.get(k[0], 0) + 1; self.c[k] = self.c.get(k, 0) + 1

    def escolher(self, r, opcoes):
        if not opcoes:
            return None
        m = min(self.peso(k) for k, _ in opcoes)
        k, x = r.choice([o for o in opcoes if self.peso(o[0]) == m])
        self.usar(k)
        return x


def _item(ident, part, p, S, ref_src, ents, ref, conserto, r, texto=None, extra=None):
    cid, a, it, _ = conserto
    if texto is None:
        ms, novo = _molduras(it["operacao"], part)
        mold = r.choice(ms)
        ln, c0, c1, _n = _cid(cid)
        errado = S.split("\n")[ln - 1][c0:c1] if CLASSE[it["operacao"]] == "const" else None
        clausula, (op_dita, ops_ditos) = frase(r, it, mold, errado)
        instr, pedido = montar_pedido(r, p["nome"], clausula, ents, ref)
        texto = (mold, novo, instr, pedido, op_dita, ops_ditos)
    mold, novo, instr, pedido, op_dita, ops_ditos = texto
    alvo = P.texto_patch(S, a["linha"], ref_src.split("\n")[a["linha"] - 1])
    ouro = {"alvo": p["nome"], "operacao": op_dita, "operandos": ops_ditos, "limite": it["limite"], "exemplos": exemplos_do_pedido(pedido, p["nome"])}
    t = {"id": ident, "particao": part, "tipo": "reparar", "familia": p["familia"], "construcoes": p["construcoes"], "nome": p["nome"],
         "params": p["params"], "sig": p["sig"], "fonte": S, "ref": ref_src, "pedido": pedido, "instrucao": instr, "codigo": S, "formato": "conteudo",
         "alvo": alvo, "alvo_ambiguo": False, "correto": cid,
         "visivel": [[ents[i], ref[i]] for i in range(5)], "oculto": [[ents[i], ref[i]] for i in range(5, len(ents))],
         "esqueleto": hashlib.sha256(P.esqueleto(ref_src).encode()).hexdigest()[:16], "intencao": ouro, "moldura": mold,
         "combo": "%s|%s" % (it["operacao"], mold), "combo_novo": novo, "classe": CLASSE[it["operacao"]]}
    t.update(extra or {})
    return t, texto


def _bugs_cobertos(r, p, ents, ref, part, n=60):
    """defeitos de uma mudança cujo conserto é coberto pelo esquema e que falham em algum visível -> [(chave, (m, S, saídas, conserto))].
    Filtra pela análise (barata) antes de executar."""
    muts = P.mutacoes(p["fonte"], X._ints(p, p["fonte"])); r.shuffle(muts)
    out = []
    for m in muts[:n]:
        ln, c0, c1, novo = m
        if not novo:
            continue
        S = P.aplicar_mut(p["fonte"], m)
        velho = p["fonte"].split("\n")[ln - 1][c0:c1]
        c = _coberto(S, "m%d_%d_%d_%s" % (ln, c0, c0 + len(novo), velho), p, part)
        if c is None or P.aplicar_mut(S, _cid(c[0])) != p["fonte"] or SB.inseguro(S):
            continue
        obt = [P.executar(S, p["nome"], a) for a in ents]
        if obt != ref and any(obt[i] != ref[i] for i in range(5)):
            out.append((c[3], (m, S, obt, c)))
    return out


def item_simples(r, part, ident, bal):
    for _ in range(300):
        p, ents, ref = programa(r, part)
        x = bal.escolher(r, _bugs_cobertos(r, p, ents, ref, part))
        if x is None:
            continue
        m, S, obt, c = x
        t, _ = _item(ident, part, p, S, p["fonte"], ents, ref, c, r, extra={"contrafactual": "simples"})
        return [t]
    raise RuntimeError("simples")


def par_mesmo_codigo(r, part, ident, bal):
    """mesmo código S e mesmas entradas; A = referência original, B = S com outra mutação (outra linha); cada pedido descreve o seu conserto"""
    for _ in range(400):
        p, ents, refA = programa(r, part)
        bs = _bugs_cobertos(r, p, ents, refA, part, 40)
        r.shuffle(bs); bs.sort(key=lambda o: bal.peso(o[0]))
        for chA, (m1, S, obt, cA) in bs[:6]:
            opcoes = []
            m2s = [x for x in P.mutacoes(S, X._ints(p, S)) if x[0] != m1[0] and x[3]]; r.shuffle(m2s)
            for m2 in m2s[:60]:
                cB = _coberto(S, "m%d_%d_%d_%s" % m2, p, part)
                if cB is None:
                    continue
                B = P.aplicar_mut(S, m2)
                if SB.inseguro(B):
                    continue
                refB = [P.executar(B, p["nome"], a) for a in ents]
                if X._ruim(refB) or refB[:5] == refA[:5] or refB[:5] == obt[:5]:
                    continue
                opcoes.append((cB[3], (B, refB, cB)))
            x = bal.escolher(r, opcoes)
            if x is None:
                continue
            bal.usar(chA)
            B, refB, cB = x
            par = "%s-par" % ident
            pb = dict(p); pb["fonte"] = B
            a, _ = _item(ident + "a", part, p, S, p["fonte"], ents, refA, cA, r, extra={"contrafactual": "mesmo_codigo", "par": par})
            b, _ = _item(ident + "b", part, pb, S, B, ents, refB, cB, r, extra={"contrafactual": "mesmo_codigo", "par": par})
            a["par_correto"], b["par_correto"] = b["correto"], a["correto"]
            return [a, b]
    raise RuntimeError("mesmo_codigo")


def par_mesmo_pedido(r, part, ident, bal):
    """mesmo texto de pedido (instrução + exemplos), dois códigos: a mesma posição da referência estragada de dois jeitos diferentes"""
    for _ in range(400):
        p, ents, ref = programa(r, part)
        bs = _bugs_cobertos(r, p, ents, ref, part, 80)
        r.shuffle(bs); bs.sort(key=lambda o: bal.peso(o[0]))
        for i, (ch1, (m1, S1, o1, c1)) in enumerate(bs):
            for ch2, (m2, S2, o2, c2) in bs[i + 1:]:
                if (m2[0], m2[1]) != (m1[0], m1[1]) or m2[3] == m1[3] or canonica(dict(c1[2], alvo="", exemplos=[])) != canonica(dict(c2[2], alvo="", exemplos=[])):
                    continue
                bal.usar(ch1); bal.usar(ch2)
                par = "%s-par" % ident
                a, texto = _item(ident + "a", part, p, S1, p["fonte"], ents, ref, c1, r, extra={"contrafactual": "mesmo_pedido", "par": par})
                b, _ = _item(ident + "b", part, p, S2, p["fonte"], ents, ref, c2, r, texto=texto, extra={"contrafactual": "mesmo_pedido", "par": par})
                assert a["pedido"] == b["pedido"] and a["fonte"] != b["fonte"]
                return [a, b]
    raise RuntimeError("mesmo_pedido")


def gerar_bloco(part, semente, bloco, n_simples, n_mc, n_mp):
    r = random.Random("%s|%s|%s|%s" % (VERSAO, semente, part, bloco)); bal = Balanco()
    out, pref = [], "%s-s%d-b%d" % (part, semente, bloco)
    for i in range(n_mc):
        out += par_mesmo_codigo(r, part, "%s-c%d" % (pref, i), bal)
    for i in range(n_mp):
        out += par_mesmo_pedido(r, part, "%s-p%d" % (pref, i), bal)
    for i in range(n_simples):
        out += item_simples(r, part, "%s-s%d" % (pref, i), bal)
    return out


# ------------------------------------------------------------------ checagens
def palavras(instr, nomes):
    """vocabulário da instrução sem nomes do código nem números"""
    return {w for w in re.findall(r"\w+", instr.lower()) if w not in nomes and not w.isdigit()}


def sem_vazamento(ds):
    """famílias/esqueletos/referências/nomes disjuntos entre partições de famílias diferentes (dev_comp compartilha FAMÍLIAS e nomes com o treino
    de propósito, mas não esqueletos nem referências); combinações do dev/teste ausentes do treino; vocabulário do dev/teste ⊆ treino."""
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
    ref = {k: {t["ref"] for t in v} for k, v in ds.items()}
    nom = {k: {n for t in v for n in re.findall(r"[a-z]+", " ".join([t["nome"]] + t["params"]))} for k, v in ds.items()}
    com = {k: {t["combo"] for t in v if t["combo_novo"] or t["particao"] in ("treino", "dev_comp")} for k, v in ds.items()}
    base = lambda k: "teste" if k.startswith("teste") else k  # noqa: E731
    ks = list(ds)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            if base(a) == base(b):
                continue
            mesma = {a, b} == {"treino", "dev_comp"}
            if not mesma and fam[a] & fam[b]:
                erros.append("famílias %s/%s: %d" % (a, b, len(fam[a] & fam[b])))
            if not mesma and nom[a] & nom[b]:
                erros.append("nomes %s/%s: %s" % (a, b, sorted(nom[a] & nom[b])[:5]))
            if esq[a] & esq[b]:
                erros.append("esqueletos %s/%s: %d" % (a, b, len(esq[a] & esq[b])))
            if ref[a] & ref[b]:
                erros.append("referências %s/%s: %d" % (a, b, len(ref[a] & ref[b])))
            if not mesma and com[a] & com[b]:
                erros.append("combinações %s/%s: %s" % (a, b, sorted(com[a] & com[b])))
    if "treino" in ds:
        voc = set()
        for t in ds["treino"]:
            voc |= palavras(t["instrucao"], set(re.findall(r"\w+", t["fonte"])))
        for k, v in ds.items():
            fora = set()
            for t in v:
                fora |= palavras(t["instrucao"], set(re.findall(r"\w+", t["fonte"]))) - voc
            if fora:
                erros.append("vocabulário de %s fora do treino: %s" % (k, sorted(fora)[:8]))
    return erros

"""E9: tarefas de edição COMPOSICIONAL (uma ou duas edições tipadas, distratores, pedidos contraditórios, informação insuficiente,
fora do escopo) sobre programas da gramática do E5. Ver docs/avaliacao/E9.md.

Este módulo define:
  * as partições do E9: famílias e nomes da região "treino" do E5, redivididas com sal próprio ("e9|...") em
    treino / dev / dev_ood / teste — nada do dev_novo, da cal ou do teste do E5, nem das famílias do E6/E7/E8 (consumidas ou proibidas);
  * os SÍTIOS tipados de um código (comparação, aritmética, min/max, constante 0..10) e o vocabulário de VALORES;
  * o PLANO (decisão + edições) e sua validação estrita (pré-condições); a aplicação ao código é do runtime (e9_runtime);
  * a gramática dos pedidos (cláusulas do E8, aberturas novas por partição, conectores) e o gerador de tarefas;
  * as checagens de vazamento."""
import ast, builtins, hashlib, io, json, keyword, random, re, tokenize

from . import e4_sandbox as SB, e5_programas as P, e6_contrafactual as X, e8_intencao as I

VERSAO = "lia-e9-tarefas/1"

# ------------------------------------------------------------------ partições
PARTES9 = (("treino", 70), ("dev", 10), ("dev_ood", 10), ("teste", 10))


def parte9(chave):
    x, acc = P._h("e9|" + chave, 100), 0
    for nome, p in PARTES9:
        acc += p
        if x < acc:
            return nome
    return PARTES9[-1][0]


GRUPO_NOMES = {"treino": "treino", "dev": "dev", "dev_ood": "dev_ood", "teste": "teste"}
GRUPO_FAMILIAS = {"treino": "treino", "dev": "dev", "dev_ood": "dev_ood", "teste": "teste"}
GRUPO_TEXTO = {"treino": "treino", "dev": "dev", "dev_ood": "dev", "teste": "teste"}
_RESERVADOS = set(keyword.kwlist) | set(dir(builtins)) | SB.FUNCOES | P.PROIBIDOS


def _palavras_da_gramatica():
    """toda palavra que aparece em textos literais da gramática (E8 e E9): um nome do código nunca coincide com uma delas"""
    import inspect, sys
    out = set()
    for mod in (I, sys.modules[__name__]):
        for n in ast.walk(ast.parse(inspect.getsource(mod))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                out |= set(re.findall(r"[a-zà-ú]+", n.value.lower()))
    return out


_GRAMATICA = None


def nome_ok(n, part):
    global _GRAMATICA
    if _GRAMATICA is None:
        _GRAMATICA = _palavras_da_gramatica()
    return n not in _RESERVADOS and n not in _GRAMATICA and P.particao("nome|" + n) == "treino" and parte9("nome|" + n) == GRUPO_NOMES[part]


def pseudo9(r, part, evitar=()):
    while True:
        n = "".join(r.choice(P.CONSOANTES) + r.choice(P.VOGAIS) for _ in range(2 if r.random() < 0.8 else 3))
        if n not in evitar and nome_ok(n, part):
            return n


def identificadores(src):
    """nomes do programa (função, parâmetros, variáveis) na ordem da primeira aparição; atributos (depois de '.') e embutidos ficam de fora"""
    out, ant = [], None
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.NAME and t.string not in _RESERVADOS and not (ant is not None and ant.string == ".") and t.string not in out:
            out.append(t.string)
        if t.type not in (tokenize.NL, tokenize.COMMENT):
            ant = t
    return out


def renomear(src, mapa):
    linhas = src.split("\n")
    trocas, ant = [], None
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.NAME and t.string in mapa and not (ant is not None and ant.string == "."):
            trocas.append((t.start[0], t.start[1], t.end[1], mapa[t.string]))
        if t.type not in (tokenize.NL, tokenize.COMMENT):
            ant = t
    for ln, c0, c1, novo in sorted(trocas, reverse=True):
        linhas[ln - 1] = linhas[ln - 1][:c0] + novo + linhas[ln - 1][c1:]
    return "\n".join(linhas)


def programa(r, part):
    """programa da gramática do E5 com família da região 'treino' do E5 e da partição `part` do E9, renomeado com nomes da partição.
    -> (p, entradas[30], saídas da referência)"""
    for _ in range(5000):
        p = P.Prog(r, "treino").gerar()
        if P.particao("familia|" + p["familia"]) != "treino" or parte9("familia|" + p["familia"]) != GRUPO_FAMILIAS[part]:
            continue
        if not 4 <= len(p["fonte"].splitlines()) <= 16 or SB.inseguro(p["fonte"]):
            continue
        ids = identificadores(p["fonte"])
        mapa = {}
        for n in ids:
            mapa[n] = pseudo9(r, part, set(mapa.values()) | set(ids))
        src = renomear(p["fonte"], mapa)
        if SB.inseguro(src):
            continue
        p = dict(p, fonte=src, nome=mapa[p["nome"]], params=[mapa[x] for x in p["params"]])
        ents, vistos = [], set()
        for _ in range(120):
            a = P.entrada(p["sig"], r); k = json.dumps(a)
            if k not in vistos:
                vistos.add(k); ents.append(a)
            if len(ents) == 30:
                break
        ref = [P.executar(p["fonte"], p["nome"], a) for a in ents]
        if len(ents) == 30 and not X._ruim(ref):
            return p, ents, ref
    raise RuntimeError("programa %s" % part)


# ------------------------------------------------------------------ sítios e valores
OPS_ED = I.OPS_CMP + I.OPS_ARIT + I.OPS_MM
VALORES = OPS_ED + tuple("k%d" % v for v in range(11))
CLASSE_VALOR = dict([(o, I.CLASSE[o]) for o in OPS_ED] + [("k%d" % v, "const") for v in range(11)])
SIMBOLO = {"menor": "<", "menor_igual": "<=", "maior": ">", "maior_igual": ">=", "igual": "==", "diferente": "!=", "somar": "+", "subtrair": "-",
           "multiplicar": "*", "minimo": "min", "maximo": "max"}
CLASSES = ("cmp", "arit", "minmax", "const")


def _cmd(linha):
    s = linha.strip()
    for k, v in (("if ", "if"), ("elif ", "if"), ("while ", "while"), ("return", "return"), ("for ", "for")):
        if s.startswith(k):
            return v
    return "atrib" if re.match(r"^[\w\[\]\. ]+(=|\+=|-=|\*=)", s) else "outro"


def sitios(src, params=None, tipos=None):
    """nós tipados do código, em ordem (linha, coluna) -> [{i, ln, c0, c1, classe, atual, aug, esq, dir, cmd, terco, sob_not}]"""
    ints = sorted(set(re.findall(r"^\s*(\w+) = ", src, re.M)))
    grupos = {}
    for m in P.mutacoes(src, ints):
        grupos.setdefault((m[0], m[1], m[2]), []).append(m)
    linhas = src.split("\n")
    tot = len(src.rstrip("\n").split("\n"))
    out = []
    for (ln, c0, c1), ms in sorted(grupos.items()):
        tok = linhas[ln - 1][c0:c1]
        if tok in P.CMP or tok in P.ARIT or tok in P.AUG or tok in ("min", "max"):
            m = next((x for x in ms if x[3] in P.CMP + P.ARIT + P.AUG + ("min", "max")), None)
        elif tok.isdigit() and int(tok) <= 10:
            m = next((x for x in ms if x[3].isdigit()), None)
        else:
            continue
        if m is None:
            continue
        a = I.analisar(src, "m%d_%d_%d_%s" % m)
        if a["classe"] not in CLASSES:
            continue
        atual = "k%d" % int(tok) if a["classe"] == "const" else I.TOK.get(tok)
        if atual is None or CLASSE_VALOR.get(atual) != a["classe"]:
            continue
        esq, dir_ = (a["esq"], None) if a["classe"] == "const" else (a["esq"], a["dir"])
        out.append({"i": len(out), "ln": ln, "c0": c0, "c1": c1, "classe": a["classe"], "atual": atual, "aug": tok.endswith("=") and tok not in P.CMP,
                    "esq": esq, "dir": dir_, "cmd": _cmd(linhas[ln - 1]), "terco": min(2, 3 * (ln - 1) // max(1, tot)), "sob_not": bool(a.get("sob_not"))})
    return out


def token_de(sitio, valor):
    if valor.startswith("k"):
        return valor[1:]
    s = SIMBOLO[valor]
    return s + "=" if sitio["aug"] and valor in I.OPS_ARIT else s


# ------------------------------------------------------------------ plano
DECISOES = ("editar", "pedir_contexto", "abster")


def validar_plano(plano, sts):
    """pré-condições do plano sobre os sítios do código ATUAL -> (True, None) ou (False, motivo)"""
    if not isinstance(plano, dict) or set(plano) != {"decisao", "edicoes"} or plano["decisao"] not in DECISOES or not isinstance(plano["edicoes"], list):
        return False, "esquema"
    eds = plano["edicoes"]
    if plano["decisao"] != "editar":
        return (True, None) if not eds else (False, "edicoes_sem_editar")
    if not 1 <= len(eds) <= 2:
        return False, "numero_de_edicoes"
    vistos = set()
    for e in eds:
        if not isinstance(e, dict) or set(e) != {"sitio", "valor"} or not isinstance(e["sitio"], int) or e["valor"] not in VALORES:
            return False, "esquema"
        if not 0 <= e["sitio"] < len(sts):
            return False, "sitio_inexistente"
        s = sts[e["sitio"]]
        if CLASSE_VALOR[e["valor"]] != s["classe"]:
            return False, "classe_incompativel"
        if e["valor"] == s["atual"]:
            return False, "nao_muda"
        if e["sitio"] in vistos:
            return False, "sitio_repetido"
        vistos.add(e["sitio"])
    return True, None


def aplicar_plano(src, sts, plano):
    """aplica as edições da direita para a esquerda (colunas não se deslocam) -> fonte novo. Supõe plano já validado."""
    eds = sorted(plano["edicoes"], key=lambda e: (sts[e["sitio"]]["ln"], sts[e["sitio"]]["c0"]), reverse=True)
    for e in eds:
        s = sts[e["sitio"]]
        src = P.aplicar_mut(src, (s["ln"], s["c0"], s["c1"], token_de(s, e["valor"])))
    return src


def chave_plano(plano):
    return json.dumps({"decisao": plano["decisao"], "edicoes": sorted([[e["sitio"], e["valor"]] for e in plano["edicoes"]])})


def relacao(obt, esp):
    """relação observável saída atual × esperada num caso visível"""
    if obt == esp:
        return "ok"
    if obt is None or obt.startswith("erro"):
        return "erro"
    try:
        a, b = ast.literal_eval(obt), ast.literal_eval(esp)
    except (ValueError, SyntaxError):
        return "difere"
    if type(a) is int and type(b) is int:
        return "menor" if a < b else "maior"
    if isinstance(a, (list, str)) and type(a) is type(b) and len(a) != len(b):
        return "menor" if len(a) < len(b) else "maior"
    return "difere"


# ------------------------------------------------------------------ gramática do pedido
ABERTURAS9 = {"treino": ("Em {f}, {c}.", "Corrija {f}: {c}.", "Na função {f}, {c}.", "Conserte {f}. {C}.", "{C}, em {f}.",
                         "Por favor, na função {f}, {c}.", "Preciso que, em {f}, {c}."),
              "dev": ("Corrija a função {f}: {c}.", "Por favor, conserte {f}: {c}."),
              "teste": ("Na função {f}: {c}.", "Preciso que, na função {f}, {c}.")}
CONECTORES = (" e também ", ". Além disso, ", ". Também ")
_CONECTOR_RE = re.compile(r" e também |\. Além disso, |\. Também ")
FORA = ("Acrescente uma docstring a {f}.", "Faça {f} imprimir cada passo.", "Torne {f} recursiva.", "Reescreva {f} em outra linguagem.",
        "Faça {f} ler os valores de um arquivo.", "Deixe {f} mais rápida usando cache.", "Mude o nome de {f} e de todos os parâmetros.",
        "Adicione um parâmetro opcional a {f}.", "Por favor, corrija a documentação de {f}.", "Conserte {f} para aceitar texto também.")
PRESERVAR = {"cmp": ("deixe a comparação entre {a} e {b} como está", "não mexa na comparação entre {a} e {b}"),
             "arit": ("deixe a conta entre {a} e {b} como está", "não mexa na conta entre {a} e {b}"),
             "minmax": ("deixe a escolha entre {a} e {b} como está", "não mexa na escolha entre {a} e {b}"),
             "const": ("deixe o número junto de {a} como está", "não mexa no número junto de {a}")}
PARES_RESERVADOS = {"dev_ood": {"cmp+minmax", "arit+const"}, "teste_ood": {"cmp+const", "arit+minmax"}}
PARES_TODOS = {"+".join(sorted((a, b))) for a in CLASSES for b in CLASSES}
PARES_COMUNS = PARES_TODOS - PARES_RESERVADOS["dev_ood"] - PARES_RESERVADOS["teste_ood"]


def par_de_classes(c1, c2):
    return "+".join(sorted((c1, c2)))


def intencao_sitio(s):
    """intenção descritível de um sítio do código CORRETO (para a cláusula), ou None"""
    if s["sob_not"]:
        return None
    if s["classe"] == "const":
        if s["esq"] and I._ID.match(s["esq"]):
            return {"operacao": "usar_constante", "operandos": [s["esq"]], "limite": int(s["atual"][1:])}
        return None
    if s["esq"] and s["dir"] and s["esq"] != s["dir"]:
        return {"operacao": s["atual"], "operandos": [s["esq"], s["dir"]], "limite": None}
    return None


def clausula(r, it, errado=None):
    mold = r.choice(I.MOLDURAS[I.CLASSE[it["operacao"]]])
    txt, _ = I.frase(r, it, mold, errado)
    return txt, mold


def instrucao_de(r, part, f, clausulas):
    """junta cláusulas com conectores e uma abertura do grupo de texto da partição"""
    c = clausulas[0]
    for x in clausulas[1:]:
        c += r.choice(CONECTORES) + x
    ab = r.choice(ABERTURAS9[GRUPO_TEXTO[part]])
    w = c.split(" ")[0]
    return ab.format(f=f, c=c, C=c[0].upper() + c[1:] if w in I.INICIAIS else c)


def pedido_de(r, instr, f, ents, ref):
    est = r.randrange(3)
    return instr + "\nExemplos:\n" + "\n".join(P._fmt_caso(None, f, ents[i], ref[i], ref[i], est) for i in range(5))


def clausulas_da_instrucao(instr):
    """divisão determinística nos conectores do E9 (usada pela linha de base de regras)"""
    return [x for x in _CONECTOR_RE.split(instr) if x.strip()]


# ------------------------------------------------------------------ gerador
def _saidas(src, nome, ents):
    return [P.executar(src, nome, a) for a in ents]


def _falha_visivel(obt, ref):
    return any(obt[i] != ref[i] for i in range(5))


def _defeitos(r, R, sts_R):
    """(sítio do código correto, valor errado) para sítios com intenção descritível"""
    out = []
    for s in sts_R:
        if intencao_sitio(s) is None:
            continue
        alts = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v != s["atual"]]
        r.shuffle(alts)
        out += [(s, v) for v in alts[:3]]
    r.shuffle(out)
    return out


def _sitio_em(sts, ln, c0):
    return next(s for s in sts if s["ln"] == ln and s["c0"] == c0)


def _quebrar(R, sts_R, defeitos):
    plano = {"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": v} for s, v in defeitos]}
    return aplicar_plano(R, sts_R, plano)


def _historico(r, S, sts_S, nome, ents, ref, ouro):
    """um plano errado REAL (metade das vezes no sítio certo com valor errado), executado nos visíveis: estado de treino com 1 tentativa"""
    ch_ouro = chave_plano(ouro)
    for _ in range(20):
        if ouro["edicoes"] and r.random() < 0.5:
            e = r.choice(ouro["edicoes"]); s = sts_S[e["sitio"]]
            vs = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v not in (s["atual"], e["valor"])]
            if not vs:
                continue
            pl = {"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": r.choice(vs)}]}
        else:
            s = r.choice(sts_S)
            vs = [v for v in VALORES if CLASSE_VALOR[v] == s["classe"] and v != s["atual"]]
            pl = {"decisao": "editar", "edicoes": [{"sitio": s["i"], "valor": r.choice(vs)}]}
        if chave_plano(pl) == ch_ouro:
            continue
        src = aplicar_plano(S, sts_S, pl)
        obt = _saidas(src, nome, ents[:5])
        return [{"plano": pl, "valido": True, "rel": [relacao(o, e) for o, e in zip(obt, ref[:5])]}]
    return []


def _tarefa(ident, part, tipo, p, S, R, ents, ref, instr, ouro, r, extra):
    sts_S = sitios(S)
    obt = _saidas(S, p["nome"], ents[:5])
    t = {"id": ident, "particao": part, "tipo": tipo, "familia": p["familia"], "construcoes": p["construcoes"], "nome": p["nome"],
         "params": p["params"], "sig": p["sig"], "fonte": S, "ref": R, "instrucao": instr, "pedido": pedido_de(r, instr, p["nome"], ents, ref),
         "visivel": [[ents[i], ref[i]] for i in range(5)], "oculto": [[ents[i], ref[i]] for i in range(5, len(ents))],
         "esqueleto": hashlib.sha256(P.esqueleto(R).encode()).hexdigest()[:16], "plano_ouro": ouro, "n_sitios": len(sts_S),
         "rel_original": [relacao(o, e) for o, e in zip(obt, ref[:5])], "historico_treino": _historico(r, S, sts_S, p["nome"], ents, ref, ouro),
         "contrafactual": None, "par": None, "classes": None, "composicao": None}
    t.update(extra)
    return t


class Balanco:
    def __init__(self):
        self.c = {}

    def escolher(self, r, opcoes, chave):
        if not opcoes:
            return None
        m = min(self.c.get(chave(o), 0) for o in opcoes)
        x = r.choice([o for o in opcoes if self.c.get(chave(o), 0) == m])
        self.c[chave(x)] = self.c.get(chave(x), 0) + 1
        return x


def _uma_base(r, part, bal):
    """programa + um defeito descritível que falha em algum visível -> (p, ents, ref, R, sts_R, s, v, S, sts_S)"""
    for _ in range(300):
        p, ents, ref = programa(r, part)
        R = p["fonte"]; sts_R = sitios(R)
        ops = []
        for s, v in _defeitos(r, R, sts_R)[:24]:
            S = _quebrar(R, sts_R, [(s, v)])
            if SB.inseguro(S):
                continue
            obt = _saidas(S, p["nome"], ents)
            if _falha_visivel(obt, ref):
                ops.append((s, v, S))
        x = bal.escolher(r, ops, lambda o: o[0]["classe"])
        if x is None:
            continue
        s, v, S = x
        sts_S = sitios(S)
        if len(sts_S) != len(sts_R):
            continue
        return p, ents, ref, R, sts_R, s, v, S, sts_S
    raise RuntimeError("uma")


def item_uma(r, part, ident, bal, tipo="uma"):
    p, ents, ref, R, sts_R, s, v, S, sts_S = _uma_base(r, part, bal)
    it = intencao_sitio(s)
    alvo = _sitio_em(sts_S, s["ln"], s["c0"])
    ouro_ed = {"decisao": "editar", "edicoes": [{"sitio": alvo["i"], "valor": s["atual"]}]}
    errado = token_de(s, v) if s["classe"] == "const" else None
    c1, mold = clausula(r, it, errado)
    rot = [{"texto": c1, "rotulo": s["atual"], "moldura": mold}]
    if tipo == "uma":
        return [_tarefa(ident, part, "uma", p, S, R, ents, ref, instrucao_de(r, part, p["nome"], [c1]), ouro_ed, r,
                        {"clausulas": rot, "classes": s["classe"]})]
    if tipo == "distrator":
        outros = [x for x in sts_R if x["ln"] != s["ln"] and intencao_sitio(x) is not None]
        if not outros:
            return None
        o = r.choice(outros)
        cp = r.choice(PRESERVAR[o["classe"]]).format(a=o["esq"], b=o["dir"])
        cls = [c1, cp] if r.random() < 0.6 else [cp, c1]
        rots = rot + [{"texto": cp, "rotulo": "preservar"}] if cls[0] == c1 else [{"texto": cp, "rotulo": "preservar"}] + rot
        return [_tarefa(ident, part, "distrator", p, S, R, ents, ref, instrucao_de(r, part, p["nome"], cls), ouro_ed, r,
                        {"clausulas": rots, "classes": s["classe"]})]
    if tipo == "contraditorio":
        if s["classe"] == "const":
            outro = dict(it, limite=r.choice([k for k in range(11) if k != it["limite"]]))
        else:
            alts = [o for o in OPS_ED if I.CLASSE[o] == s["classe"]
                    and I.canonica(dict(it, operacao=o, alvo="", exemplos=[])) != I.canonica(dict(it, alvo="", exemplos=[]))]
            if not alts:
                return None
            outro = dict(it, operacao=r.choice(alts))
        c2, _ = clausula(r, outro, errado)
        cls = [c1, c2] if r.random() < 0.5 else [c2, c1]
        return [_tarefa(ident, part, "contraditorio", p, S, R, ents, ref, instrucao_de(r, part, p["nome"], cls), {"decisao": "abster", "edicoes": []}, r,
                        {"clausulas": [{"texto": c, "rotulo": "conflito"} for c in cls], "classes": s["classe"]})]
    if tipo == "insuficiente":
        novo = pseudo9(r, part, set(identificadores(S)))
        ops = list(it["operandos"]); ops[r.randrange(len(ops))] = novo
        cx, _ = clausula(r, dict(it, operandos=ops), errado)
        return [_tarefa(ident, part, "insuficiente", p, S, R, ents, ref, instrucao_de(r, part, p["nome"], [cx]),
                        {"decisao": "pedir_contexto", "edicoes": []}, r, {"clausulas": [{"texto": cx, "rotulo": "desconhecido"}], "classes": s["classe"]})]
    if tipo == "fora_escopo":
        instr = r.choice(FORA).format(f=p["nome"])
        return [_tarefa(ident, part, "fora_escopo", p, S, R, ents, ref, instr, {"decisao": "abster", "edicoes": []}, r,
                        {"clausulas": [{"texto": instr, "rotulo": "fora"}], "classes": s["classe"]})]
    raise ValueError(tipo)


def item_duas(r, part, ident, bal, pares_ok):
    """dois defeitos em linhas diferentes; cada conserto sozinho ainda falha num visível; par de classes em `pares_ok`"""
    for _ in range(400):
        p, ents, ref = programa(r, part)
        R = p["fonte"]; sts_R = sitios(R)
        defs = _defeitos(r, R, sts_R)
        opcoes = []
        for i, (s1, v1) in enumerate(defs[:20]):
            for s2, v2 in defs[i + 1:30]:
                if s1["ln"] == s2["ln"] or par_de_classes(s1["classe"], s2["classe"]) not in pares_ok:
                    continue
                opcoes.append(((s1, v1), (s2, v2)))
        r.shuffle(opcoes)
        opcoes.sort(key=lambda o: bal.c.get(par_de_classes(o[0][0]["classe"], o[1][0]["classe"]), 0))
        for (s1, v1), (s2, v2) in opcoes[:8]:
            S = _quebrar(R, sts_R, [(s1, v1), (s2, v2)])
            if SB.inseguro(S):
                continue
            so1 = _quebrar(R, sts_R, [(s2, v2)])   # só o 1º consertado: continua com o 2º defeito
            so2 = _quebrar(R, sts_R, [(s1, v1)])
            o_S, o1, o2 = (_saidas(x, p["nome"], ents) for x in (S, so1, so2))
            if not (_falha_visivel(o_S, ref) and _falha_visivel(o1, ref) and _falha_visivel(o2, ref)):
                continue
            sts_S = sitios(S)
            if len(sts_S) != len(sts_R):
                continue
            pc = par_de_classes(s1["classe"], s2["classe"])
            bal.c[pc] = bal.c.get(pc, 0) + 1
            eds, cls, rots = [], [], []
            for s, v in sorted(((s1, v1), (s2, v2)), key=lambda x: (x[0]["ln"], x[0]["c0"])):
                a = _sitio_em(sts_S, s["ln"], s["c0"])
                eds.append({"sitio": a["i"], "valor": s["atual"]})
                c, mold = clausula(r, intencao_sitio(s), token_de(s, v) if s["classe"] == "const" else None)
                cls.append(c); rots.append({"texto": c, "rotulo": s["atual"], "moldura": mold})
            if r.random() < 0.5:
                cls, rots = cls[::-1], rots[::-1]
            reservado = next((k for k, v in PARES_RESERVADOS.items() if pc in v), None)
            return [_tarefa(ident, part, "duas", p, S, R, ents, ref, instrucao_de(r, part, p["nome"], cls), {"decisao": "editar", "edicoes": eds}, r,
                            {"clausulas": rots, "classes": pc, "composicao": reservado})]
    raise RuntimeError("duas")


def par_mesmo_codigo(r, part, ident, bal):
    """mesmo código S; A conserta o defeito (volta à referência), B troca OUTRO sítio (outra linha) — cada pedido descreve o seu conserto"""
    for _ in range(200):
        p, ents, refA, R, sts_R, s, v, S, sts_S = _uma_base(r, part, bal)
        obt = _saidas(S, p["nome"], ents)
        cands = [x for x in sts_S if x["ln"] != s["ln"] and intencao_sitio(x) is not None]
        r.shuffle(cands)
        for sb in cands[:8]:
            vs = [w for w in VALORES if CLASSE_VALOR[w] == sb["classe"] and w != sb["atual"]]
            r.shuffle(vs)
            for w in vs[:3]:
                plB = {"decisao": "editar", "edicoes": [{"sitio": sb["i"], "valor": w}]}
                B = aplicar_plano(S, sts_S, plB)
                if SB.inseguro(B):
                    continue
                refB = _saidas(B, p["nome"], ents)
                if X._ruim(refB) or refB[:5] == refA[:5] or refB[:5] == obt[:5]:
                    continue
                sts_B = sitios(B)
                itB = intencao_sitio(_sitio_em(sts_B, sb["ln"], sb["c0"]))
                if itB is None:
                    continue
                par = ident + "-par"
                alvoA = _sitio_em(sts_S, s["ln"], s["c0"])
                cA, mA = clausula(r, intencao_sitio(s), token_de(s, v) if s["classe"] == "const" else None)
                cB, mB = clausula(r, itB, token_de(sb, sb["atual"]) if sb["classe"] == "const" else None)
                a = _tarefa(ident + "a", part, "uma", p, S, R, ents, refA, instrucao_de(r, part, p["nome"], [cA]),
                            {"decisao": "editar", "edicoes": [{"sitio": alvoA["i"], "valor": s["atual"]}]}, r,
                            {"clausulas": [{"texto": cA, "rotulo": s["atual"], "moldura": mA}], "classes": s["classe"], "contrafactual": "mesmo_codigo", "par": par})
                b = _tarefa(ident + "b", part, "uma", p, S, B, ents, refB, instrucao_de(r, part, p["nome"], [cB]), plB, r,
                            {"clausulas": [{"texto": cB, "rotulo": w, "moldura": mB}], "classes": sb["classe"], "contrafactual": "mesmo_codigo", "par": par})
                a["par_ouro"], b["par_ouro"] = plB, a["plano_ouro"]
                return [a, b]
    raise RuntimeError("mesmo_codigo")


MISTURA_DEV = {"pares": 75, "uma": 100, "duas": 120, "distrator": 50, "contraditorio": 30, "insuficiente": 25, "fora_escopo": 25}


def gerar_bloco(part, semente, bloco, mistura, pares_ok):
    """mistura: {tipo: quantidade} (pares em número de pares)"""
    r = random.Random("%s|%s|%s|%s" % (VERSAO, semente, part, bloco))
    bal, bal2 = Balanco(), Balanco()
    out, pref = [], "%s-s%d-b%d" % (part, semente, bloco)
    for i in range(mistura.get("pares", 0)):
        out += par_mesmo_codigo(r, part, "%s-c%d" % (pref, i), bal)
    for i in range(mistura.get("duas", 0)):
        out += item_duas(r, part, "%s-d%d" % (pref, i), bal2, pares_ok)
    for tipo in ("uma", "distrator", "contraditorio", "insuficiente", "fora_escopo"):
        k = 0
        while sum(1 for t in out if t["id"].startswith("%s-%s" % (pref, tipo[:3]))) < mistura.get(tipo, 0):
            x = item_uma(r, part, "%s-%s%d" % (pref, tipo[:3], k), bal, tipo)
            k += 1
            if x:
                out += x
    return out


# ------------------------------------------------------------------ checagens
def palavras(instr, nomes):
    return {w for w in re.findall(r"\w+", instr.lower()) if w not in nomes and not w.isdigit()}


def sem_vazamento(ds):
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
    ref = {k: {t["ref"] for t in v} for k, v in ds.items()}
    nom = {k: {n for t in v for n in identificadores(t["ref"])} for k, v in ds.items()}
    ks = list(ds)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            for rot, x in (("famílias", fam), ("esqueletos", esq), ("referências", ref), ("nomes", nom)):
                if x[a] & x[b]:
                    erros.append("%s %s/%s: %d" % (rot, a, b, len(x[a] & x[b])))
    for k, v in ds.items():
        for t in v:
            c = t.get("composicao")
            if t["tipo"] == "duas":
                if k in ("treino", "dev") and t["classes"] not in PARES_COMUNS:
                    erros.append("composição reservada em %s: %s" % (k, t["id"]))
                if k == "dev_ood" and c != "dev_ood":
                    erros.append("dev_ood sem composição reservada: %s" % t["id"])
                if k == "teste" and c not in (None, "teste_ood"):
                    erros.append("teste com composição do dev_ood: %s" % t["id"])
    if "treino" in ds:
        voc = set()
        for t in ds["treino"]:
            voc |= palavras(t["instrucao"], set(re.findall(r"\w+", t["fonte"])))
        for k, v in ds.items():
            fora = set()
            for t in v:
                nomes = set(re.findall(r"\w+", t["fonte"])) | {n for c in t["clausulas"] for n in re.findall(r"\w+", c["texto"]) if c["rotulo"] == "desconhecido"}
                fora |= palavras(t["instrucao"], nomes) - voc
            fora = {w for w in fora if not nome_ok(w, k)}       # o nome inexistente do tipo `insuficiente` é da própria partição
            if fora:
                erros.append("vocabulário de %s fora do treino: %s" % (k, sorted(fora)[:8]))
    return erros

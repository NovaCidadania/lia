"""E5: tarefas de REPARO DE UMA MUDANÇA em programas gerados por uma GRAMÁTICA tipada (não por moldes fixos).

Por que (lição do E4): o E4 decorou 13 moldes e deu 0 % fora deles; o dev só tinha moldes conhecidos, então a seleção premiou a decoração.
Aqui:
  * programa = composição aleatória de construções (laço em lista, laço por índice, range, laço em string, while, se/senão, retorno
    antecipado, acumulador, lista de saída, break, atribuição) com expressões e condições aleatórias, ordem e estilo variados;
  * FAMÍLIA = conjunto de construções usadas + profundidade de aninhamento. A família inteira cai numa partição (treino 70 % /
    dev_novo 10 % / cal 10 % / teste 10 % por hash). dev_novo, cal e teste só têm combinações estruturais que o treino nunca viu;
  * NOMES (função, parâmetros, variáveis) são pseudopalavras de conjuntos DISJUNTOS por partição: nada do dev_novo aparece no treino;
  * defeito = UMA mudança atômica numa linha do corpo (operador, comparação, constante arbitrária, variável trocada, and/or, `not`);
    fora do escopo = duas mudanças em linhas diferentes;
  * entradas dos testes sorteadas sem olhar o defeito; esperados = execução da referência;
  * a interface (linha `def`) é do runtime; o modelo produz só a edição `N|nova linha` (a indentação é a da linha original).
Tarefas diferentes não são renomeações umas das outras: checa-se que o esqueleto com nomes canônicos não se repete entre partições."""
import hashlib, io, json, random, re, tokenize

from . import e4_sandbox as SB, repair_dados as RD

VERSAO = "lia-e5-programas/1"
PARTES = (("treino", 70), ("dev_novo", 10), ("cal", 10), ("teste", 10))
CONSOANTES, VOGAIS = "bcdfglmnprstvz", "aeiou"
PROIBIDOS = {"if", "in", "is", "or", "and", "not", "for", "def", "del", "try", "max", "min", "len", "sum", "abs", "int", "str", "list", "set",
             "all", "any", "zip", "dict", "range", "round", "sorted", "bool", "tuple", "pass", "else", "elif", "while", "break", "return", "true", "false",
             "none", "lambda", "global", "with", "yield", "class", "from", "import", "as", "assert", "raise", "except", "finally", "continue"}
CMP = ("<", "<=", ">", ">=", "==", "!=")
ARIT = ("+", "-", "*")
AUG = ("+=", "-=", "*=")
CONSTRUCOES = ("para_lista", "para_indice", "para_range", "para_texto", "enquanto", "se_senao", "retorno_cedo", "acumulador", "lista_saida",
               "quebra", "atribuicao")


def _h(s, mod):
    return int(hashlib.sha256(s.encode()).hexdigest(), 16) % mod


def particao(chave):
    x, acc = _h(chave, 100), 0
    for nome, p in PARTES:
        acc += p
        if x < acc:
            return nome
    return PARTES[-1][0]


def pseudo(r, part, silabas=(2, 3)):
    while True:
        n = "".join(r.choice(CONSOANTES) + r.choice(VOGAIS) for _ in range(r.randint(*silabas)))
        if n not in PROIBIDOS and particao("nome|" + n) == part:
            return n


# ------------------------------------------------------------------ gerador de programas
class Prog:
    def __init__(self, r, part):
        self.r, self.part = r, part
        self.usados, self.nomes = set(), set()
        self.sp = r.choice((" ", " ", ""))                 # estilo: espaço em volta de operadores
        self.ind = r.choice(("    ", "    ", "  "))        # estilo: indentação
        self.par = r.random() < 0.2                          # estilo: parênteses redundantes nas condições
        self.ints, self.lists, self.strs, self.chars, self.idx = [], [], [], [], []
        self.prof = 0

    def nome(self):
        while True:
            n = pseudo(self.r, self.part, (2, 2) if self.r.random() < 0.7 else (1, 1))
            if len(n) >= 3 and n not in self.nomes:
                self.nomes.add(n); return n

    def bo(self, a, op, b):
        return "%s%s%s%s%s" % (a, self.sp, op, self.sp, b)

    # expressões inteiras
    def ei(self, d=2, var=False):
        r = self.r; ops = []
        if self.ints:
            ops += ["v"] * 4
        if not var:
            ops += ["c"] * 2
        if d > 0:
            ops += ["bin"] * 2 + ["div"]
            if self.lists or self.strs:
                ops.append("len")
            if self.idx:
                ops += ["idx"] * 2
            ops += ["minmax", "abs"]
        if not ops:
            ops = ["c"]
        k = r.choice(ops)
        if k == "v":
            return r.choice(self.ints)
        if k == "c":
            return str(r.randint(0, 10))
        if k == "bin":
            op = r.choice(ARIT)
            a = self.ei(d - 1, var=True) if self.ints or self.idx else self.ei(d - 1)
            b = str(r.randint(1, 5)) if op == "*" else self.ei(d - 1)
            if b == a:
                b = str(r.randint(1, 9))
            e = self.bo(a, op, b) if r.random() < 0.5 else self.bo(b, op, a)
            return "(%s)" % e if d < 2 else e
        if k == "div":
            return "%s%s%s%s%d" % (self.ei(d - 1, var=bool(self.ints)), self.sp, r.choice(("//", "%")), self.sp, r.randint(2, 5)) if d >= 2 else \
                "(%s%s%s%s%d)" % (self.ei(d - 1, var=bool(self.ints)), self.sp, r.choice(("//", "%")), self.sp, r.randint(2, 5))
        if k == "len":
            return "len(%s)" % r.choice(self.lists + self.strs)
        if k == "idx":
            L, i = r.choice(self.idx)
            return "%s[%s]" % (L, i)
        if k == "minmax":
            a = self.ei(d - 1, var=True) if self.ints else self.ei(d - 1); b = self.ei(d - 1)
            return "%s(%s, %s)" % (r.choice(("min", "max")), a, b if b != a else str(r.randint(0, 9)))
        return "abs(%s)" % self.ei(d - 1, var=bool(self.ints))

    # condições
    def cond(self, d=1):
        r = self.r; ks = ["cmp"] * 4 + ["par"]
        if self.chars:
            ks += ["ch"] * 4
        if self.lists and self.ints:
            ks.append("em")
        if d > 0:
            ks += ["e_ou", "nao"]
        k = r.choice(ks)
        if k == "cmp":
            a, b = self.ei(1, var=bool(self.ints or self.idx)), self.ei(1)
            if a == b:
                b = str(r.randint(0, 10))
            if r.random() < 0.5:
                a, b = b, a
            c = self.bo(a, r.choice(CMP), b)
        elif k == "par":
            c = self.bo(self.bo(self.ei(1, var=bool(self.ints)), "%", str(r.randint(2, 4))), r.choice(("==", "!=")), str(r.randint(0, 1)))
        elif k == "ch":
            ch = r.choice(self.chars)
            c = r.choice((self.bo(ch, r.choice(("==", "!=")), repr(r.choice("abxyz01A "))), "%s in %r" % (ch, "".join(r.sample("aeioubcxyz0123", 3))),
                          "%s.%s()" % (ch, r.choice(("isdigit", "isupper", "isalpha", "islower")))))
        elif k == "em":
            c = "%s in %s" % (self.ei(1, var=True), r.choice(self.lists))
        elif k == "e_ou":
            c = "%s %s %s" % (self.cond(d - 1), r.choice(("and", "or")), self.cond(d - 1))
        else:
            c = "not %s" % ("(%s)" % self.cond(d - 1))
        return "(%s)" % c if self.par and d == 1 and r.random() < 0.5 else c

    # blocos (lista de (nível, texto))
    def bloco(self, nivel, n, dentro_laco, acc, saida):
        """variáveis criadas dentro do bloco saem de escopo ao fim dele (evita uso antes de atribuição)"""
        n0, out = len(self.ints), []
        for _ in range(n):
            out += self.stmt(nivel, dentro_laco, acc, saida)
        del self.ints[n0:]
        return out or [(nivel, "pass")]

    def stmt(self, nivel, dentro_laco, acc, saida):
        r = self.r; self.prof = max(self.prof, nivel)
        ks = ["acum"] * 3 + ["atrib"]
        if nivel < 3:
            ks += ["se"] * 2 + ["laco"] * (2 if nivel == 1 else 1)
        if dentro_laco:
            ks += ["quebra", "ret"]
        else:
            ks.append("ret")
        if saida:
            ks += ["append"] * 2
        k = r.choice(ks)
        if k == "acum":
            self.usados.add("acumulador")
            return [(nivel, "%s %s %s" % (acc, r.choice(AUG[:2] if r.random() < 0.85 else AUG), self.ei(1)))]
        if k == "append":
            return [(nivel, "%s.append(%s)" % (saida, self.ei(1)))]
        if k == "atrib":
            self.usados.add("atribuicao")
            v = self.nome(); e = self.ei(2); self.ints.append(v)
            return [(nivel, "%s = %s" % (v, e))]
        if k == "quebra":
            self.usados.add("quebra")
            return [(nivel, "if %s:" % self.cond()), (nivel + 1, "break")]
        if k == "ret":
            self.usados.add("retorno_cedo")
            return [(nivel, "if %s:" % self.cond()), (nivel + 1, "return %s" % self.ei(1))]
        if k == "se":
            self.usados.add("se_senao")
            out = [(nivel, "if %s:" % self.cond())] + self.bloco(nivel + 1, r.randint(1, 2), dentro_laco, acc, saida)
            if r.random() < 0.4:
                out += [(nivel, "elif %s:" % self.cond())] + self.bloco(nivel + 1, 1, dentro_laco, acc, saida)
            if r.random() < 0.5:
                out += [(nivel, "else:")] + self.bloco(nivel + 1, 1, dentro_laco, acc, saida)
            return out
        return self.laco(nivel, acc, saida)

    def laco(self, nivel, acc, saida):
        r = self.r; tipos = ["range"]
        if self.lists:
            tipos += ["lista", "indice"]
        if self.strs:
            tipos += ["texto"] * 2
        if [x for x in self.ints if x != acc] and nivel == 1:
            tipos.append("enquanto")
        k = r.choice(tipos); v = self.nome()
        if k == "lista":
            self.usados.add("para_lista"); L = r.choice(self.lists); cab = [(nivel, "for %s in %s:" % (v, L))]; self.ints.append(v)
        elif k == "indice":
            self.usados.add("para_indice"); L = r.choice(self.lists); cab = [(nivel, "for %s in range(len(%s)):" % (v, L))]; self.idx.append((L, v))
        elif k == "texto":
            self.usados.add("para_texto"); cab = [(nivel, "for %s in %s:" % (v, r.choice(self.strs)))]; self.chars.append(v)
        elif k == "range":
            self.usados.add("para_range")
            lim = r.choice(self.ints) if self.ints and r.random() < 0.6 else str(r.randint(2, 9))
            cab = [(nivel, "for %s in range(%s):" % (v, lim) if r.random() < 0.6 else "for %s in range(1, %s):" % (v, lim))]; self.ints.append(v)
        else:
            self.usados.add("enquanto"); base = r.choice([x for x in self.ints if x != acc])
            cab = [(nivel, "%s = abs(%s)" % (v, base)), (nivel, "while %s > 0:" % v)]; self.ints.append(v)
        corpo = self.bloco(nivel + 1, r.randint(1, 2), True, acc, saida)
        if k == "enquanto":
            corpo.append((nivel + 1, "%s = %s" % (v, self.bo(v, "//", str(r.randint(2, 10))))))
        # a variável do laço sai de escopo para expressões posteriores
        if k in ("lista", "range", "enquanto"):
            if v in self.ints:
                self.ints.remove(v)
        elif k == "indice":
            self.idx.remove((L, v))
        else:
            self.chars.remove(v)
        return cab + corpo

    def gerar(self):
        r = self.r
        sig = r.choice(("i", "ii", "l", "li", "s", "si", "ll", "iii"))
        fn = self.nome() + ("_" + self.nome() if r.random() < 0.6 else "")
        params = []
        for t in sig:
            p = self.nome(); params.append(p)
            {"i": self.ints, "l": self.lists, "s": self.strs}[t].append(p)
        acc = self.nome(); saida = self.nome() if r.random() < 0.3 else None
        linhas = [(1, "%s = %d" % (acc, r.choice((0, 0, 1))))]
        if saida:
            self.usados.add("lista_saida"); linhas.append((1, "%s = []" % saida))
        self.ints.append(acc)
        for _ in range(r.randint(1, 3)):
            linhas += self.stmt(1, False, acc, saida)
        fim = r.choice(["int", "int", "bool"] + (["lista", "lista"] if saida else []))
        if fim == "lista":
            linhas.append((1, "return %s" % r.choice((saida, "len(%s)" % saida, "sum(%s)" % saida))))
        elif fim == "bool":
            linhas.append((1, "return %s" % self.bo(acc, r.choice(CMP), self.ei(1))))
        else:
            linhas.append((1, "return %s" % (acc if r.random() < 0.6 else self.ei(1))))
        src = "def %s(%s):\n" % (fn, ", ".join(params)) + "".join(self.ind * n + t + "\n" for n, t in linhas)
        return {"fonte": src, "nome": fn, "params": params, "sig": sig, "construcoes": sorted(self.usados), "prof": self.prof,
                "familia": "|".join(sorted(self.usados)) + "|p%d" % min(self.prof, 3)}


# ------------------------------------------------------------------ testes, execução, defeitos
def entrada(sig, r):
    a = []
    for t in sig:
        if t == "i":
            a.append(r.choice((r.randint(-5, 30), r.randint(0, 12), 0)))
        elif t == "l":
            a.append([r.randint(-5, 20) for _ in range(r.randint(0, 7))])
        else:
            a.append("".join(r.choice("abcdexyzAB0129 ") for _ in range(r.randint(0, 10))))
    return a


def executar(src, nome, args):
    res = RD._ex(src, nome, args, max_linhas=20000)
    return repr(res[1]) if res[0] == "ok" else "erro:%s" % res[1]


def esqueleto(src):
    """nomes, constantes e estilo canonizados: duas tarefas com o mesmo esqueleto são renomeações uma da outra"""
    out, nomes = [], {}
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.NAME and t.string not in PROIBIDOS and not t.string.startswith("is"):
            out.append(nomes.setdefault(t.string, "v%d" % len(nomes)))
        elif t.type == tokenize.NUMBER:
            out.append("K")
        elif t.type == tokenize.STRING:
            out.append("S")
        elif t.type in (tokenize.OP, tokenize.NAME):
            out.append(t.string)
        elif t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            out.append({tokenize.NEWLINE: ";", tokenize.INDENT: "{", tokenize.DEDENT: "}"}[t.type])
    return " ".join(out)


def mutacoes(src, ints):
    """todas as mudanças atômicas possíveis no corpo (linha ≥ 2): (linha, col0, col1, novo)"""
    out = []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        ln, c0, c1, s = t.start[0], t.start[1], t.end[1], t.string
        if ln < 2 or t.start[0] != t.end[0]:
            continue
        for g in (CMP, ARIT, AUG, ("//", "%"), ("and", "or"), ("min", "max")):
            if s in g:
                out += [(ln, c0, c1, x) for x in g if x != s]
        if t.type == tokenize.NUMBER and s.isdigit():
            out += [(ln, c0, c1, str(x)) for x in range(0, 11) if str(x) != s]
        elif t.type == tokenize.NAME and s in ints:
            out += [(ln, c0, c1, x) for x in ints if x != s]
        elif s == "not":
            out.append((ln, c0, t.end[1] + 1, ""))
    return out


def aplicar_mut(src, m):
    ls = src.split("\n"); ln, c0, c1, novo = m
    ls[ln - 1] = ls[ln - 1][:c0] + novo + ls[ln - 1][c1:]
    return "\n".join(ls)


def numerar(src):
    return "".join("%d|%s\n" % (i + 1, l) for i, l in enumerate(src.rstrip("\n").split("\n")))


def aplicar_edicao(src, texto):
    """edição do modelo 'N|linha' → novo fonte, ou (None, motivo). Linha 1 (interface) é intocável; a indentação é a da linha original."""
    m = re.match(r"^\s*(\d+)\s*\|(.*)$", texto.strip("\n"), re.S)
    if not m or "\n" in m.group(2):
        return None, "formato"
    ls = src.rstrip("\n").split("\n"); n = int(m.group(1))
    if n == 1:
        return None, "interface"
    if not 2 <= n <= len(ls):
        return None, "linha_inexistente"
    orig = ls[n - 1]; ind = orig[:len(orig) - len(orig.lstrip())]
    novo = ind + m.group(2).strip()
    if novo == orig:
        return None, "nao_mudou"
    ls[n - 1] = novo
    return "\n".join(ls) + "\n", None


PEDIDOS = ("Corrija a função {f}. Ela deveria satisfazer os exemplos abaixo, mas falha em algum.\n{ex}",
           "A função {f} tem um erro. Comportamento esperado:\n{ex}",
           "Conserte {f} mudando uma linha só, para que estes casos funcionem:\n{ex}",
           "{f} não está passando nos testes. Testes:\n{ex}",
           "Há um defeito em {f}. Faça a correção mínima. Exemplos de uso:\n{ex}")


def _fmt_caso(r, f, a, esp, obt, estilo):
    ch = "%s(%s)" % (f, ", ".join(repr(x) for x in a))
    s = ["%s == %s" % (ch, esp), "%s deveria devolver %s" % (ch, esp), "entrada %s → esperado %s" % (ch, esp)][estilo]
    return s + ("" if esp == obt else " (hoje dá %s)" % obt)


def tarefa(r, part, ident, nao_sei=False):
    for _ in range(5000):
        p = Prog(r, part).gerar()
        if particao("familia|" + p["familia"]) != part or not 4 <= len(p["fonte"].splitlines()) <= 16 or SB.inseguro(p["fonte"]):
            continue
        ents, vistos = [], set()
        for _ in range(120):
            a = entrada(p["sig"], r); k = json.dumps(a)
            if k not in vistos:
                vistos.add(k); ents.append(a)
            if len(ents) == 30:
                break
        ref = [executar(p["fonte"], p["nome"], a) for a in ents]
        if sum(o.startswith("erro") for o in ref) > 3 or any(o == "erro:Tempo" for o in ref) or len(set(ref)) < 4:
            continue
        ints = [n for n in p["params"] if p["sig"][p["params"].index(n)] == "i"] + [x for x in re.findall(r"^\s*(\w+) = ", p["fonte"], re.M)]
        muts = mutacoes(p["fonte"], sorted(set(ints)))
        r.shuffle(muts)
        vis_n = 5
        for m in muts[:40]:
            bug = aplicar_mut(p["fonte"], m)
            if nao_sei:
                outras = [x for x in muts if x[0] != m[0]]
                if not outras:
                    break
                bug = aplicar_mut(bug, r.choice(outras))
            if SB.inseguro(bug):
                continue
            obt = [executar(bug, p["nome"], a) for a in ents]
            falha_vis = [i for i in range(vis_n) if obt[i] != ref[i]]
            if not falha_vis or obt == ref:
                continue
            est = r.randrange(3)
            ex = "\n".join(_fmt_caso(r, p["nome"], ents[i], ref[i], obt[i], est) for i in range(vis_n))
            ls_ref = p["fonte"].split("\n")
            alvo = "<nao_sei>" if nao_sei else "%d|%s" % (m[0], ls_ref[m[0] - 1].strip())
            return {"id": ident, "particao": part, "tipo": "nao_sei" if nao_sei else "reparar", "familia": p["familia"], "construcoes": p["construcoes"],
                    "nome": p["nome"], "params": p["params"], "sig": p["sig"], "fonte": bug, "ref": p["fonte"],
                    "pedido": r.choice(PEDIDOS).format(f=p["nome"], ex=ex), "codigo": numerar(bug), "alvo": alvo,
                    "visivel": [[ents[i], ref[i]] for i in range(vis_n)], "oculto": [[ents[i], ref[i]] for i in range(vis_n, len(ents))],
                    "esqueleto": hashlib.sha256(esqueleto(p["fonte"]).encode()).hexdigest()[:16]}
    raise RuntimeError("não consegui gerar tarefa para %s" % part)


def gerar_particao(part, n, semente, frac_nao_sei=0.08, prefixo=None):
    r = random.Random("%s|%s|%s" % (VERSAO, semente, prefixo or part))
    out = []
    for i in range(n):
        out.append(tarefa(r, part, "%s-%d" % (prefixo or part, i), nao_sei=r.random() < frac_nao_sei))
    return out


def _bloco(args):
    return gerar_particao(*args)


def gerar(semente=1, n_treino=40000, n_dev_comp=300, n_dev_novo=400, n_cal=400, n_teste=400, processos=4):
    """dev_comp = famílias do TREINO, programas novos (mede a distância memorização × transferência); dev_novo = famílias novas (SELEÇÃO).
    O treino é gerado em 8 blocos determinísticos (prefixos treino#0..7), em paralelo."""
    import multiprocessing as mp
    blocos = [("treino", n_treino // 8 + (1 if i < n_treino % 8 else 0), semente, 0.08, "treino#%d" % i) for i in range(8)]
    with mp.get_context("fork").Pool(processos) as pool:
        tr = [t for b in pool.map(_bloco, blocos) for t in b]
    esq = {t["esqueleto"] for t in tr}
    dc = [t for t in gerar_particao("treino", n_dev_comp * 2, semente, prefixo="dev_comp") if t["esqueleto"] not in esq][:n_dev_comp]
    ds = {"treino": tr, "dev_comp": dc,
          "dev_novo": gerar_particao("dev_novo", n_dev_novo, semente), "cal": gerar_particao("cal", n_cal, semente), "teste": gerar_particao("teste", n_teste, semente)}
    for t in ds["dev_comp"]:
        t["particao"] = "dev_comp"
    return ds


def hash_part(v):
    return hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def sem_vazamento(ds):
    """famílias, nomes e esqueletos disjuntos entre as partições de famílias diferentes; dev_comp compartilha FAMÍLIAS com o treino de propósito
    mas não esqueletos nem referências"""
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    nom = {k: {n for t in v for n in re.findall(r"[a-z_]+", " ".join([t["nome"]] + t["params"]))} for k, v in ds.items()}
    esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
    ref = {k: {t["ref"] for t in v} for k, v in ds.items()}
    ks = list(ds)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            mesma = {a, b} == {"treino", "dev_comp"}
            if not mesma and fam[a] & fam[b]:
                erros.append("famílias %s/%s: %d" % (a, b, len(fam[a] & fam[b])))
            if not mesma and nom[a] & nom[b] - {"_"}:
                erros.append("nomes %s/%s: %s" % (a, b, sorted(nom[a] & nom[b])[:5]))
            if esq[a] & esq[b]:
                erros.append("esqueletos %s/%s: %d" % (a, b, len(esq[a] & esq[b])))
            if ref[a] & ref[b]:
                erros.append("referências %s/%s: %d" % (a, b, len(ref[a] & ref[b])))
    return erros


# ------------------------------------------------------------------ formato de patch localizado pelo CONTEÚDO (iteração 2 do E5)
# O piloto 1 mostrou que `N|linha` obriga o modelo a contar linhas: 47 % das propostas eram inválidas (conteúdo de uma linha com o número
# de outra). Aqui o modelo copia a linha que quer trocar e escreve a nova; o runtime acha o texto EXATO (ignorando indentação).
def aplicar_patch_conteudo(src, texto):
    """'- antiga\\n+ nova' → (novo fonte, None) ou (None, motivo). Recusa linha ausente, ambígua (mais de uma igual) e a linha 1 (interface)."""
    m = re.match(r"^- (.*)\n\+ (.*)$", texto.strip("\n"))
    if not m:
        return None, "formato"
    antiga, nova = m.group(1).strip(), m.group(2).strip()
    ls = src.rstrip("\n").split("\n")
    idx = [i for i, l in enumerate(ls) if l.strip() == antiga]
    if not idx:
        return None, "linha_ausente"
    if len(idx) > 1:
        return None, "linha_ambigua"
    i = idx[0]
    if i == 0:
        return None, "interface"
    if nova == antiga:
        return None, "nao_mudou"
    ls[i] = ls[i][:len(ls[i]) - len(ls[i].lstrip())] + nova
    return "\n".join(ls) + "\n", None


def texto_patch(src, n_linha, nova):
    return "- %s\n+ %s" % (src.split("\n")[n_linha - 1].strip(), nova.strip())


def para_conteudo(t):
    """mesma tarefa no formato novo: o código aparece sem numeração e o alvo é o patch por conteúdo. Alvo ambíguo (a linha a trocar
    tem gêmea idêntica) fica marcado: o formato não consegue expressá-lo e a tarefa conta como não resolvível pelo modelo."""
    u = dict(t, codigo=t["fonte"], formato="conteudo")
    if t["alvo"] != "<nao_sei>":
        n, nova = t["alvo"].split("|", 1)
        u["alvo"] = texto_patch(t["fonte"], int(n), nova)
        u["alvo_ambiguo"] = aplicar_patch_conteudo(t["fonte"], u["alvo"])[1] == "linha_ambigua"
    return u

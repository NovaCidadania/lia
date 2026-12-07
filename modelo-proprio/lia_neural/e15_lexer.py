"""E15 §4.3: lexer próprio (C, TypeScript/JavaScript, PHP, C#, Python) e catálogo de edições de um token.

O lexer ignora comentários, strings e linhas de pré-processador (#include/#define em C). Cada edição troca um token por outro e
tem a inversa no catálogo; aplicar uma edição é substituição de texto por posição, e o patch é um diff unificado real."""
import difflib, re

LINGUAGENS = ("c", "ts", "php", "cs", "py")

_OPS = sorted(["===", "!==", "<=>", "**=", "<<=", ">>=", "...", "?->", "??=", "->", "=>", "::", "==", "!=", "<=", ">=", "&&", "||", "++", "--",
               "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<", ">>", "**", "//", "??", "?.",
               "<", ">", "+", "-", "*", "/", "%", "=", "!", "&", "|", "^", "~", "?", ":", ";", ",", ".", "(", ")", "[", "]", "{", "}", "@", "$", "#", "\\"],
              key=len, reverse=True)
_OPS_PY = [o for o in _OPS if o not in ("===", "!==", "<=>", "&&", "||", "++", "--", "?->", "??=", "??", "?.", "=>", "::", "$")]

REL = {"<": ["<=", ">"], "<=": ["<", ">="], ">": [">=", "<"], ">=": [">", "<="]}
EQ = {"==": ["!="], "!=": ["=="], "===": ["!=="], "!==": ["==="]}
ARIT = {"+": ["-"], "-": ["+"], "*": ["/"], "/": ["*"]}
LOG = {"&&": ["||"], "||": ["&&"]}
LOG_PY = {"and": ["or"], "or": ["and"]}
BOOL = {"c": {"true": "false", "false": "true", "TRUE": "FALSE", "FALSE": "TRUE"}, "ts": {"true": "false", "false": "true"},
        "php": {"true": "false", "false": "true"}, "cs": {"true": "false", "false": "true"}, "py": {"True": "False", "False": "True"}}
MINMAX = {"min": "max", "max": "min", "MIN": "MAX", "MAX": "MIN", "Min": "Max", "Max": "Min"}
CLASSES = ("rel", "eq", "arit", "log", "num", "bool", "minmax")


def linguagem_de(caminho):
    ext = caminho.rsplit(".", 1)[-1].lower()
    return {"c": "c", "h": "c", "ts": "ts", "tsx": "ts", "js": "ts", "mjs": "ts", "php": "php", "cs": "cs", "py": "py"}.get(ext)


def tokens(src, L):
    """lista de (tipo, texto, inicio, fim, linha); tipo em ident/num/op/str/coment"""
    out, i, n, linha = [], 0, len(src), 1
    ops = _OPS_PY if L == "py" else _OPS
    inicio_linha = True
    while i < n:
        c = src[i]
        if c == "\n":
            linha += 1; i += 1; inicio_linha = True
            continue
        if c in " \t\r\f\v":
            i += 1
            continue
        j = i
        # pré-processador C e comentários
        if L == "c" and inicio_linha and c == "#":
            while j < n and src[j] != "\n":
                if src[j] == "\\" and j + 1 < n and src[j + 1] == "\n":
                    j += 1; linha += 1
                j += 1
            out.append(("coment", src[i:j], i, j, linha)); i = j
            continue
        inicio_linha = False
        if L != "py" and src.startswith("//", i) or (L in ("py", "php") and c == "#" and not src.startswith("#[", i)):
            while j < n and src[j] != "\n":
                j += 1
            out.append(("coment", src[i:j], i, j, linha)); i = j
            continue
        if L != "py" and src.startswith("/*", i):
            k = src.find("*/", i + 2)
            j = n if k < 0 else k + 2
            out.append(("coment", src[i:j], i, j, linha)); linha += src.count("\n", i, j); i = j
            continue
        if L == "php" and src.startswith("<?php", i):
            out.append(("coment", "<?php", i, i + 5, linha)); i += 5
            continue
        # strings
        m = re.match(r"(?i)[rbuf]{0,2}('''|\"\"\")", src[i:i + 5]) if L == "py" else None
        if m:
            q = m.group(1); k = src.find(q, i + m.end())
            j = n if k < 0 else k + 3
            out.append(("str", src[i:j], i, j, linha)); linha += src.count("\n", i, j); i = j
            continue
        m = re.match(r"(?i)[rbuf]{1,2}(?=['\"])", src[i:i + 3]) if L == "py" else None
        pre = len(m.group(0)) if m else 0
        if L == "cs" and c in "@$" and i + 1 < n and src[i + 1] in "\"$@":
            pre = 2 if i + 2 < n and src[i + 1] in "$@" and src[i + 2] == '"' else 1
        if (src[i + pre] if i + pre < n else "") in "\"'`":
            q = src[i + pre]; j = i + pre + 1
            verbatim = L == "cs" and "@" in src[i:i + pre]
            while j < n:
                if src[j] == "\\" and not verbatim:
                    j += 2
                    continue
                if src[j] == q:
                    if verbatim and j + 1 < n and src[j + 1] == q:
                        j += 2
                        continue
                    j += 1
                    break
                if src[j] == "\n" and q != "`" and L != "php":
                    break
                j += 1
            out.append(("str", src[i:j], i, j, linha)); linha += src.count("\n", i, j); i = j
            continue
        m = re.match(r"[A-Za-z_À-￿][A-Za-z0-9_À-￿]*", src[i:i + 200])
        if m:
            j = i + m.end()
            out.append(("ident", src[i:j], i, j, linha)); i = j
            continue
        m = re.match(r"0[xXbB][0-9a-fA-F_]+[uUlL]*|\d[\d_]*(\.\d+)?([eE][+-]?\d+)?[uUlLfFdDmM]*", src[i:i + 60])
        if m:
            j = i + m.end()
            out.append(("num", src[i:j], i, j, linha)); i = j
            continue
        for o in ops:
            if src.startswith(o, i):
                out.append(("op", o, i, i + len(o), linha)); i += len(o)
                break
        else:
            out.append(("op", c, i, i + 1, linha)); i += 1
    return out


def _significativos(toks):
    return [t for t in toks if t[0] != "coment"]


def edicoes(src, L, linhas=None):
    """edições do catálogo; linhas=(a,b) restringe ao trecho [a,b] (1-based, inclusivo)"""
    toks = _significativos(tokens(src, L))
    genericos = _genericos(toks) if L in ("ts", "cs") else set()
    eds = []
    for k, (tp, tx, a, b, ln) in enumerate(toks):
        if linhas and not (linhas[0] <= ln <= linhas[1]):
            continue
        if k in genericos:
            continue
        ant = toks[k - 1] if k else None
        prox = toks[k + 1] if k + 1 < len(toks) else None
        alt, cl = [], None
        if tp == "op":
            binario = ant is not None and (ant[0] in ("ident", "num", "str") or ant[1] in (")", "]")) and not (ant[0] == "ident" and ant[1] in (
                "return", "case", "yield", "await", "in", "of", "typeof", "new", "throw", "echo", "print", "not", "else", "do"))
            if tx in REL and binario:
                alt, cl = REL[tx], "rel"
            elif tx in EQ and (L != "py" or tx in ("==", "!=")):
                alt, cl = EQ[tx], "eq"
            elif tx in ARIT and binario and not (prox is not None and prox[1] == tx):
                if tx in ("*", "/") and L == "c" and ant[0] == "ident" and prox is not None and prox[0] == "ident" and (ant[1] in _TIPOS_C or ant[1][:1].isupper()):
                    continue
                alt, cl = ARIT[tx], "arit"
            elif tx in LOG and L != "py":
                alt, cl = LOG[tx], "log"
        elif tp == "ident":
            if L == "py" and tx in LOG_PY:
                alt, cl = LOG_PY[tx], "log"
            elif tx in BOOL[L]:
                alt, cl = [BOOL[L][tx]], "bool"
            elif tx in MINMAX and prox is not None and prox[1] == "(" and not (ant is not None and ant[1] in ("def", "function", "fn")):
                alt, cl = [MINMAX[tx]], "minmax"
        elif tp == "num" and re.fullmatch(r"\d+", tx):
            v = int(tx)
            if v < 10 ** 6 and not (ant is not None and ant[1] in ("[",) and L == "c" and False):
                alt, cl = ([str(v + 1)] + ([str(v - 1)] if v >= 1 else [])), "num"
        for nv in alt:
            eds.append({"pos": a, "fim": b, "original": tx, "novo": nv, "classe": cl, "linha": ln, "tok": k})
    return eds


def _genericos(toks):
    """índices de < e > que delimitam argumentos de tipo (TS/C#): Nome<...> sem operadores de expressão no meio"""
    pula = set()
    for k, t in enumerate(toks):
        if t[1] != "<" or k == 0 or toks[k - 1][0] != "ident":
            continue
        ant = toks[k - 1][1]
        prox = toks[k + 1] if k + 1 < len(toks) else None
        if not (ant[:1].isupper() or ant in ("useState", "useRef", "queryRaw", "executeRaw") or (prox is not None and prox[0] == "ident" and prox[1][:1].isupper()
                                                                                                 and prox[1] not in ("MAX", "MIN"))):
            continue
        if prox is None or not (prox[0] == "ident" or prox[1] in ("{", "[", "(")):
            continue
        prof, j = 0, k
        while j < len(toks) and j < k + 60:
            tx = toks[j][1]
            if tx == "<":
                prof += 1
            elif tx == ">":
                prof -= 1
                if prof == 0:
                    break
            elif tx == ">>":
                prof -= 2
                if prof <= 0:
                    break
            elif tx in (";", "&&", "||", "==", "===", "!=", "!==", "+", "-", "return"):
                j = -1
                break
            j += 1
        if j > 0 and j < len(toks):
            pula.add(k); pula.add(j)
    return pula


_TIPOS_C = {"char", "int", "void", "long", "short", "unsigned", "signed", "double", "float", "const", "struct", "gchar", "gint", "guint",
            "gboolean", "gsize", "gpointer", "size_t", "FILE", "uint8_t", "uint32_t", "int64_t", "uint64_t", "gint64", "guint64", "GString",
            "GPtrArray", "GHashTable", "GError", "GList", "GSList", "GArray", "GBytes", "JsonNode", "JsonObject", "JsonArray", "static"}


def chave(ed):
    return "%d:%s" % (ed["pos"], ed["novo"])


def aplicar(src, ed):
    assert src[ed["pos"]:ed["fim"]] == ed["original"], "edição fora de sincronia"
    return src[:ed["pos"]] + ed["novo"] + src[ed["fim"]:]


def inversa(src_mut, ed_mut):
    """a edição, no mutante, que desfaz ed_mut (existe no catálogo por construção)"""
    a = ed_mut["pos"]
    return {"pos": a, "fim": a + len(ed_mut["novo"]), "original": ed_mut["novo"], "novo": ed_mut["original"], "classe": ed_mut["classe"],
            "linha": ed_mut["linha"]}


def diff(antes, depois, caminho):
    return "".join(difflib.unified_diff(antes.splitlines(True), depois.splitlines(True), "a/" + caminho, "b/" + caminho))


# ------------------------------------------------------------------ tokens para o modelo
_KW = {"if", "else", "for", "while", "return", "break", "continue", "switch", "case", "default", "do", "new", "null", "NULL", "nil", "None",
       "true", "false", "True", "False", "TRUE", "FALSE", "function", "def", "class", "public", "private", "protected", "static", "const",
       "let", "var", "int", "char", "void", "bool", "string", "this", "self", "in", "not", "and", "or", "is", "async", "await", "foreach",
       "as", "try", "catch", "throw", "lambda", "yield", "struct", "sizeof", "len", "range", "min", "max", "MIN", "MAX", "Math", "count",
       "length", "size", "echo", "isset", "empty", "array", "elif", "pass", "import", "from", "using", "namespace", "float", "double", "long"}


def token_modelo(t):
    """forma normalizada do token para o vocabulário: palavras-chave e operadores literais; identificadores em sub-palavras; números
    pequenos literais, grandes por classe; strings por classe"""
    tp, tx = t[0], t[1]
    if tp == "op":
        return [tx]
    if tp == "num":
        return [tx] if re.fullmatch(r"\d", tx) else ["<NUM>"]
    if tp == "str":
        return ["<STR>"]
    if tp == "ident":
        if tx in _KW:
            return [tx]
        partes = [p.lower() for p in re.findall(r"[A-Z]?[a-zÀ-￿]+|[A-Z]+(?![a-z])|\d+", tx)] or [tx.lower()]
        return ["▁" + partes[0]] + partes[1:3]
    return ["<UNK>"]

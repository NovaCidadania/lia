"""E15 §6.1: interpretação (A) — pedido (docstring) → contrato executável [(args, saída)].

Sistemas: `doctest` (biblioteca padrão; linha de base simples), regras com os formatos fixados no pré-registro, e um rotulador neural de
spans (ARG/OUT) treinado em docstrings SINTÉTICAS montadas com problemas de MBPP-treino. Métrica: contrato exato (conjunto normalizado
igual ao ouro) e precisão/revocação por exemplo."""
import ast, doctest, hashlib, json, os, random, re, time

import torch
import torch.nn as nn
import torch.nn.functional as Fn

from . import e15_funcoes as FN

FORMATOS = ("doctest", "igual", "seta", "seta_gorda", "seta_u", "should", "result_is", "input_output")
TAGS = ("O", "B-ARG", "I-ARG", "B-OUT", "I-OUT")


# ------------------------------------------------------------------ sistemas simples
def parser_doctest(doc, entry):
    out = []
    try:
        exs = doctest.DocTestParser().get_examples(doc)
    except Exception:  # noqa: BLE001
        return []
    for ex in exs:
        c = FN.chamada(ex.source, entry)
        if c and ex.want.strip():
            p = FN.normalizar_par(c[2], ex.want.strip())
            if p:
                out.append(p)
    return sorted(set(out))


_SEP_REGRAS = [r"==", r"->", r"=>", r"➞", r"should return", r"the result is"]


def parser_regras(doc, entry):
    out, i = [], 0
    while True:
        c = FN.chamada(doc, entry, i)
        if not c:
            break
        k, j, args = c
        linha = doc[j:].split("\n", 1)[0]
        antes = doc[max(0, k - 4):k]
        saida = None
        m = re.match(r"\s*(%s)\s*(.+)$" % "|".join(map(re.escape, _SEP_REGRAS)), linha)
        if m:
            saida = m.group(2)
        elif ">>>" in antes and not linha.strip():
            nxt = doc[j:].split("\n")[1:2]
            saida = nxt[0] if nxt else None
        if saida is not None:
            s = saida.strip().rstrip(".,;")
            for n in range(len(s), 0, -1):
                p = FN.normalizar_par(args, s[:n].strip())
                if p:
                    out.append(p)
                    break
        i = j
    for m in re.finditer(r"Input:\s*(.+?)\s*Output:\s*(.+)", doc):
        p = FN.normalizar_par(m.group(1).strip(), m.group(2).strip().rstrip(".,;"))
        if p:
            out.append(p)
    return sorted(set(out))


# ------------------------------------------------------------------ docstrings sintéticas (treino/validação do parser neural)
def _asserts_mbpp(m):
    """[(entry, args_src, out_src)] a partir de `assert f(args) == out`"""
    out = []
    for t in m["test_list"]:
        try:
            tree = ast.parse(t)
        except SyntaxError:
            continue
        a = tree.body[0] if tree.body else None
        if not (isinstance(a, ast.Assert) and isinstance(a.test, ast.Compare) and len(a.test.ops) == 1 and isinstance(a.test.ops[0], ast.Eq)):
            continue
        call, rhs = a.test.left, a.test.comparators[0]
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
            continue
        try:
            for x in call.args:
                ast.literal_eval(x)
            ast.literal_eval(rhs)
        except Exception:  # noqa: BLE001
            continue
        args_src = ", ".join(ast.get_source_segment(t, x) for x in call.args)
        out.append((call.func.id, args_src, ast.get_source_segment(t, rhs)))
    return out


def render(entry, args, saida, fmt, r):
    """devolve (texto, [(ini_arg, fim_arg), (ini_out, fim_out)]) relativos ao texto"""
    chamada = "%s(%s)" % (entry, args)
    a0 = len(entry) + 1
    if fmt == "doctest":
        pre = ">>> "; txt = pre + chamada + "\n" + saida
        return txt, (len(pre) + a0, len(pre) + a0 + len(args)), (len(pre) + len(chamada) + 1, len(txt))
    if fmt == "input_output":
        pre = "Input: "; mid = r.choice(["  Output: ", "\nOutput: "]); txt = pre + args + mid + saida
        return txt, (len(pre), len(pre) + len(args)), (len(pre) + len(args) + len(mid), len(txt))
    sep = {"igual": " == ", "seta": " -> ", "seta_gorda": " => ", "seta_u": " ➞ ", "should": " should return ", "result_is": None}[fmt]
    if fmt == "result_is":
        pre = "for "; mid = " the result is "; txt = pre + chamada + mid + saida + r.choice(["", "."])
        return txt, (len(pre) + a0, len(pre) + a0 + len(args)), (len(pre) + len(chamada) + len(mid), len(pre) + len(chamada) + len(mid) + len(saida))
    txt = chamada + sep + saida
    return txt, (a0, a0 + len(args)), (len(chamada) + len(sep), len(txt))


INTROS = ["", "For example:", "Examples:", "Example:", "e.g.", "Sample usage:", "Here are some examples."]
RUIDO = ["Note that the input may be empty.", "The function should be efficient.", "Return the result.", "You may assume valid input.",
         "If there is no answer, follow the rules above.", "Use a helper if needed."]


def docstring_sintetica(m, r):
    """docstring + rótulos de spans + contrato-ouro normalizado; None se o problema não tem asserts literais"""
    exs = _asserts_mbpp(m)
    if not exs:
        return None
    entry = exs[0][0]
    linhas = ['def %s(...):' % entry, '    """' + m["text"]]
    if r.random() < 0.5:
        linhas.append("    " + r.choice(RUIDO))
    intro = r.choice(INTROS)
    if intro:
        linhas.append("    " + intro)
    texto = "\n".join(linhas) + "\n"
    spans, ouro = [], []
    usar = exs[:r.randint(1, len(exs))]
    fmt_fixo = r.choice(FORMATOS) if r.random() < 0.7 else None
    for e, a, o in usar:
        fmt = fmt_fixo or r.choice(FORMATOS)
        txt, sa, so = render(e, a, o, fmt, r)
        base = len(texto) + 4
        texto += "    " + txt.replace("\n", "\n    ") + "\n"
        # deslocamento pelo recuo das linhas seguintes (doctest/input_output com quebra)
        def ajusta(p, t=txt, b=base):
            return b + p + 4 * t[:p].count("\n")
        spans.append((ajusta(sa[0]), ajusta(sa[1]), "ARG")); spans.append((ajusta(so[0]), ajusta(so[1]), "OUT"))
        np_ = FN.normalizar_par(a, o)
        if np_:
            ouro.append(np_)
        if r.random() < 0.2:
            texto += "    " + r.choice(RUIDO) + "\n"
    texto += '    """\n'
    return {"doc": texto, "entry": entry, "spans": spans, "ouro": sorted(set(ouro))}


# ------------------------------------------------------------------ rotulador neural
_TOK = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"|[A-Za-z_][A-Za-z_0-9]*|\d+(?:\.\d+)?|>>>|==>|==|=>|->|➞|\S")
N_HASH = 4096


def tokenizar(doc):
    return [(m.group(0), m.start(), m.end()) for m in _TOK.finditer(doc)]


def _id(tok, entry):
    if tok == entry:
        return 1
    if tok.startswith(("'", '"')):
        return 2
    if re.fullmatch(r"\d+(\.\d+)?", tok):
        return 3
    return 10 + int(hashlib.md5(tok.lower().encode()).hexdigest()[:8], 16) % N_HASH


def rotulos(toks, spans):
    tags = [0] * len(toks)
    for a, b, tipo in spans:
        prim = True
        for i, (_, s, e) in enumerate(toks):
            if s >= a and e <= b:
                tags[i] = TAGS.index(("B-" if prim else "I-") + tipo); prim = False
    return tags


class Rotulador(nn.Module):
    def __init__(self, d=96, camadas=2):
        super().__init__()
        self.emb = nn.Embedding(10 + N_HASH, d)
        self.pos = nn.Embedding(1024, d)
        enc = nn.TransformerEncoderLayer(d, 4, 4 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(enc, camadas, enable_nested_tensor=False)
        self.out = nn.Linear(d, len(TAGS))

    def forward(self, ids):
        p = torch.arange(ids.shape[1]).clamp(max=1023).unsqueeze(0)
        return self.out(self.enc(self.emb(ids) + self.pos(p)))


def parse_neural(rede, doc, entry):
    toks = tokenizar(doc)[:1024]
    if not toks:
        return []
    with torch.no_grad():
        tg = rede(torch.tensor([[_id(t, entry) for t, _, _ in toks]])).argmax(-1)[0].tolist()
    spans, cur = [], None
    for (t, s, e), g in zip(toks, tg):
        nome = TAGS[g]
        if nome.startswith("B-") or (nome.startswith("I-") and (cur is None or cur[2] != nome[2:])):
            if cur:
                spans.append(cur)
            cur = [s, e, nome[2:]]
        elif nome.startswith("I-"):
            cur[1] = e
        else:
            if cur:
                spans.append(cur); cur = None
    if cur:
        spans.append(cur)
    out, arg = [], None
    for s, e, tipo in spans:
        if tipo == "ARG":
            arg = doc[s:e]
        elif arg is not None:
            p = FN.normalizar_par(arg, doc[s:e].strip().rstrip(".,;"))
            if p:
                out.append(p)
            arg = None
    return sorted(set(out))


def treinar_rotulador(exs_tr, exs_val, saida, semente, minutos=10, lote=16, log=print):
    torch.manual_seed(semente); r = random.Random(semente)
    rede = Rotulador(); opt = torch.optim.AdamW(rede.parameters(), lr=5e-4, weight_decay=0.01)
    prep = []
    for ex in exs_tr:
        toks = tokenizar(ex["doc"])[:1024]
        prep.append((torch.tensor([_id(t, ex["entry"]) for t, _, _ in toks]), torch.tensor(rotulos(toks, ex["spans"]))))
    t0 = time.time(); passo = 0; melhor = -1.0
    os.makedirs(saida, exist_ok=True)
    while time.time() - t0 < minutos * 60:
        rede.train()
        b = r.sample(prep, min(lote, len(prep)))
        n = max(len(x) for x, _ in b)
        ids = torch.zeros(len(b), n, dtype=torch.long); y = torch.full((len(b), n), -100, dtype=torch.long)
        for i, (x, t) in enumerate(b):
            ids[i, :len(x)] = x; y[i, :len(t)] = t
            if r.random() < 0.1:
                m = torch.rand(len(x)) < 0.1
                ids[i, :len(x)][m] = 10 + torch.randint(0, N_HASH, (int(m.sum()),))
        perda = Fn.cross_entropy(rede(ids).reshape(-1, len(TAGS)), y.reshape(-1), ignore_index=-100)
        opt.zero_grad(); perda.backward(); opt.step(); passo += 1
        if passo % 250 == 0:
            rede.eval()
            v = sum(parse_neural(rede, e["doc"], e["entry"]) == e["ouro"] for e in exs_val) / max(1, len(exs_val))
            log(json.dumps({"passo": passo, "perda": round(float(perda), 4), "validacao_exato": round(v, 4), "segundos": round(time.time() - t0)}))
            if v > melhor:
                melhor = v; torch.save(rede.state_dict(), os.path.join(saida, "rotulador.pt"))
    meta = {"semente": semente, "passos": passo, "melhor_validacao": melhor, "segundos": round(time.time() - t0), "exemplos": len(prep),
            "sha256": hashlib.sha256(open(os.path.join(saida, "rotulador.pt"), "rb").read()).hexdigest() if melhor >= 0 else None}
    json.dump(meta, open(os.path.join(saida, "meta.json"), "w"), indent=1)
    return meta


def carregar_rotulador(d):
    rede = Rotulador(); rede.load_state_dict(torch.load(os.path.join(d, "rotulador.pt"))); rede.eval()
    return rede

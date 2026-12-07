"""E16 §4: tarefas do piloto e linhas de base sem modelo.

Trilha B (geração/aplicação de patch, sinal de coding limitado a função isolada): problema do MBPP; o workspace tem só um stub
`solucao.py`; o patch precisa substituir o stub por uma implementação. Visíveis = os 3 asserts do MBPP (o modelo os vê); independentes
= challenge_test_list + até 40 entradas diferenciais com a saída da solução canônica (o modelo nunca as vê).
Trilha A (diagnóstico E15, NÃO é prova de coding): tarefas de reparo de mutação de um token do E15 (só MBPP); o modelo precisa
localizar a linha e REESCREVÊ-LA (texto livre), não escolher um índice do catálogo.

Partições (as mesmas faixas do E15; nada de 11–510 do MBPP nem de HumanEval, que pertencem ao teste fechado / dev do E15):
  treino = MBPP 601–974 (B) e tarefas_treino.jsonl do E15, fonte mbpp (A); validação = MBPP 511–600 (B) e tarefas_validacao.jsonl, fonte mbpp (A)."""
import hashlib, json, os, random, re

from . import e15_funcoes as FN, e15_lexer as X, e15_ambiente as A15, e15_tarefas as T15

VERSAO = "lia-e16-tarefas/1"
DADOS_E15 = os.path.expanduser("~/.lia/modelo-proprio/e15-dados-v1")
ALVO = "solucao.py"
FAIXAS_B = {"treino": (601, 974), "validacao": (511, 600)}
ARQ_A = {"treino": "tarefas_treino.jsonl", "validacao": "tarefas_validacao.jsonl"}
PROIBIDO = "tarefas_teste.jsonl"


def _rng(*partes):
    return random.Random(int(hashlib.sha256(("e16|" + "|".join(map(str, partes))).encode()).hexdigest()[:16], 16))


def stub(entry):
    return "def %s(*args):\n    raise NotImplementedError\n" % entry


def numerar(texto):
    return "".join("%d| %s\n" % (i + 1, l) for i, l in enumerate(texto.split("\n")[:-1] if texto.endswith("\n") else texto.split("\n")))


def _norm(codigo):
    c = codigo.replace("\r\n", "\n").replace("\r", "\n")
    return c if c.endswith("\n") else c + "\n"


# ------------------------------------------------------------------ trilha B
def tarefas_b(part):
    a, b = FAIXAS_B[part]
    out, motivos = [], {}
    for p in FN.carregar_mbpp():
        if not (a <= p["task_id"] <= b):
            continue
        prep, mot = T15.preparar_problema(p, "mbpp", _rng("b", p["task_id"]))
        if not prep:
            motivos[mot] = motivos.get(mot, 0) + 1
            continue
        s = stub(prep["entry"])
        out.append({"id": "B|mbpp|%d" % p["task_id"], "trilha": "B", "particao": part, "cluster": "mbpp|%d" % p["task_id"],
                    "pedido": prep["pedido"], "entry": prep["entry"], "arquivos": {ALVO: s}, "alvo": ALVO, "regiao": [1, 2],
                    "visiveis": prep["vis"], "setup": prep["setup"],
                    # avaliador / rótulo de treino
                    "independentes": prep["ocu"], "referencia": _norm(prep["codigo"]), "base_independentes": None})
    return out, motivos


# ------------------------------------------------------------------ trilha A (diagnóstico)
def _e15(part):
    return [json.loads(l) for l in open(os.path.join(DADOS_E15, ARQ_A[part]))]


def tarefas_a(part):
    mb = {p["task_id"]: p for p in FN.carregar_mbpp()}
    out, motivos = [], {}
    for t in _e15(part):
        if t["fonte"] != "mbpp":
            continue
        pid = int(t["cluster"].split("|")[1])
        d, orig = _norm(t["d"]), _norm(t["original"])
        ld, lo = d.split("\n"), orig.split("\n")
        dif = [i for i, (x, y) in enumerate(zip(ld, lo)) if x != y]
        if len(ld) != len(lo) or len(dif) != 1:
            motivos["mutacao_multilinha"] = motivos.get("mutacao_multilinha", 0) + 1
            continue
        prep, mot = T15.preparar_problema(mb[pid], "mbpp", _rng("a", pid))
        if not prep:
            motivos[mot] = motivos.get(mot, 0) + 1
            continue
        base = FN.executar([t["d"]], prep["ocu"], prep["setup"])[0]
        linha = dif[0] + 1
        out.append({"id": "A|" + t["id"], "trilha": "A", "particao": part, "cluster": t["cluster"], "pedido": t["pedido"], "entry": prep["entry"],
                    "arquivos": {ALVO: d}, "alvo": ALVO, "visiveis": list(t["contrato"]["testes"]), "setup": prep["setup"],
                    "e15_candidatos": t["candidatos"], "e15_tabela": t["tabela"] if part == "treino" else None, "e15_d_res": t["d_res"],
                    # avaliador / rótulo de treino
                    "independentes": prep["ocu"], "base_independentes": [o for o, _ in base], "linha_correta": linha,
                    "texto_correto": lo[dif[0]], "referencia": orig})
    return out, motivos


def hash_lista(ts):
    return T15.hash_lista(ts)


# ------------------------------------------------------------------ propositores sem modelo (mesmo orçamento do runtime)
def op_linha(texto, n, novo):
    linhas = texto.split("\n")
    return {"arquivo": ALVO, "ini": n, "fim": n, "antigo": linhas[n - 1] + "\n", "novo": novo + "\n"}


def op_stub(t, codigo):
    s = t["arquivos"][ALVO]
    return {"arquivo": ALVO, "ini": 1, "fim": s.count("\n"), "antigo": s, "novo": _norm(codigo)}


def propositor_nulo(t, ws, fb):
    return []


def _palavras(s):
    return set(re.findall(r"[a-z]+", s.lower())) - {"a", "the", "to", "of", "write", "function", "given", "in", "and", "for", "python", "is"}


def propositor_recuperacao(treino_b):
    """linha de base sem modelo aprendido (B): as 10 soluções de TREINO cujo pedido mais se parece (Jaccard de palavras), com o nome da
    função trocado pelo nome pedido no teste visível. Ordem fixa por tarefa."""
    idx = [(_palavras(x["pedido"]), x["entry"], x["referencia"]) for x in treino_b]
    cache = {}

    def prop(t, ws, fb):
        if t["id"] not in cache:
            q = _palavras(t["pedido"])
            ord_ = sorted(idx, key=lambda x: -len(q & x[0]) / max(1, len(q | x[0])))[:10]
            cache[t["id"]] = [op_stub(t, re.sub(r"\b%s\b" % re.escape(e), t["entry"], cod)) for _, e, cod in ord_]
        return cache[t["id"]]
    return prop


def propositor_catalogo(ordem="regras"):
    """linha de base sem modelo (A): o catálogo E15 de edições de um token, na ordem das regras (E15 §6.2) ou por posição; cada edição
    vira a reescrita da linha que ela toca."""
    def prop(t, ws, fb):
        d = t["arquivos"][ALVO]
        cs = list(t["e15_candidatos"])
        if ordem == "regras":
            cs.sort(key=lambda c: (A15.ORDEM_REGRAS.index(c["classe"]), c["pos"], c["novo"]))
        else:
            cs.sort(key=lambda c: (c["pos"], c["novo"]))
        out = []
        for c in cs:
            novo = X.aplicar(d, c)
            ln = d[:c["pos"]].count("\n") + 1
            out.append(op_linha(d, ln, novo.split("\n")[ln - 1]))
        return out
    return prop

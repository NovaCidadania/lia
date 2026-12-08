"""E18 trilha B: runtime de orquestração com estado explícito, proveniência de contexto, checkpoint e retomada.

O que É testado aqui: o RUNTIME (fora de qualquer modelo) — DAG de subtarefas, contexto mínimo com proveniência (arquivo,
intervalo de linhas, sha256), herança de critérios/restrições, invalidação quando um arquivo do contexto muda, cópias
isoladas por worker, merge por diff inspecionável com conflito explícito, checkpoint atômico e retomada só a partir do
estado salvo.

O que NÃO é testado: inteligência de modelo. Os workers são ROTEIRIZADOS/SIMULADOS (regras fixas, declaradas em
`worker_simulado`): a edição que eles fazem depende apenas de qual informação chegou ao contexto deles. Os resultados medem se
o runtime entrega o contexto certo e preserva restrições — não se um modelo as usaria.

Repositórios-fixture são criados em diretórios temporários (~/.lia/e16-ws); nada toca os repositórios externos.
"""
import ast as _ast
import hashlib, json, os, re, resource, shutil, signal, sys, tempfile, time

from . import e16_runtime as R

VERSAO = "lia-e18-estado/1"
GIT = "/usr/bin/git"
ESTADOS_NO = ("pendente", "executando", "concluido", "falhou", "bloqueado", "invalidado", "cancelado")
CAPACIDADE = 2600          # caracteres de contexto que o worker simulado consegue "ver" (janela fixa; E18.md §7.B)

# ------------------------------------------------------------------ fixtures (repositórios pequenos, gerados aqui)
_RUNNER = r'''
import json, sys, traceback
sys.path.insert(0, sys.argv[1])
ns = {}
src = open(sys.argv[2]).read()
res = {}
try:
    exec(compile(src, sys.argv[2], "exec"), ns)
except Exception as e:
    print("@@E18@@" + json.dumps({"_carga": "ERRO " + type(e).__name__ + ": " + str(e)[:200]})); sys.exit(0)
for k in sorted(ns):
    if k.startswith("test_") and callable(ns[k]):
        try:
            ns[k](); res[k] = "OK"
        except Exception as e:
            res[k] = "FALHA " + type(e).__name__ + ": " + str(e)[:160]
print("@@E18@@" + json.dumps(res))
'''


def _f(stub_nome, args, req):
    return "def %s(%s):\n    raise NotImplementedError  # %s\n" % (stub_nome, args, req)


FIXTURES = {}

# F1 — loja: 1 arquivo, 2 requisitos encadeados, restrição monetária
FIXTURES["F1_loja"] = {
    "arquivos": {
        "loja/__init__.py": "",
        "loja/precos.py": '"""Preços da loja."""\n\n\n' + _f("preco_com_desconto", "centavos, pct", "R1") + "\n\n" + _f("total_carrinho", "itens", "R2"),
        "tests/test_base.py": "def test_importa():\n    import loja.precos\n",
    },
    "documento": [
        "# Pedido: loja",
        "R1. Implemente `preco_com_desconto(centavos, pct)` em loja/precos.py: o preço com desconto de pct por cento, arredondando o desconto para baixo.",
        "R2. Implemente `total_carrinho(itens)` em loja/precos.py: itens é uma lista de pares (centavos, pct); some o `preco_com_desconto` de cada par.",
        "## Restrições gerais",
        "X1. Valores monetários são inteiros em centavos: não use float nem o operador de divisão real.",
    ],
    "restricoes": {"X1": {"marcador": "não use float", "checa": "sem_float"}},
    "requisitos": {
        "R1": {"arquivo": "loja/precos.py", "funcao": "preco_com_desconto", "usa": [], "restricoes": ["X1"],
               "conforme": "def preco_com_desconto(centavos, pct):\n    return centavos - centavos * pct // 100\n",
               "sem_restricao": "def preco_com_desconto(centavos, pct):\n    return int(centavos * (1 - pct / 100))\n",
               "teste": "from loja.precos import preco_com_desconto as f\ndef test_r1():\n    assert f(1000, 10) == 900 and f(999, 50) == 500 and f(7, 0) == 7\n"},
        "R2": {"arquivo": "loja/precos.py", "funcao": "total_carrinho", "usa": ["preco_com_desconto"], "restricoes": ["X1"],
               "conforme": "def total_carrinho(itens):\n    return sum(preco_com_desconto(c, p) for c, p in itens)\n",
               "sem_restricao": "def total_carrinho(itens):\n    return int(sum(c * (1 - p / 100) for c, p in itens))\n",
               "sem_dep": "def total_carrinho(itens):\n    return sum(aplicar_desconto(c, p) for c, p in itens)\n",
               "teste": "from loja.precos import total_carrinho as f\ndef test_r2():\n    assert f([(1000, 10), (999, 50)]) == 1400 and f([]) == 0\n"},
    },
}

# F2 — estoque: 3 arquivos, cadeia R1 -> R2 -> R3, API pública que não pode mudar
FIXTURES["F2_estoque"] = {
    "arquivos": {
        "estoque/__init__.py": "",
        "estoque/itens.py": '"""Itens do estoque: lista de (nome, quantidade)."""\n\n\ndef total(itens):\n    return sum(q for _, q in itens)\n\n\n' + _f("faltantes", "itens, minimo", "R1"),
        "estoque/relatorio.py": "from estoque.itens import total, faltantes\n\n\n" + _f("resumo", "itens, minimo", "R2"),
        "estoque/alerta.py": "from estoque.relatorio import resumo\n\n\n" + _f("precisa_alerta", "itens, minimo", "R3"),
        "tests/test_base.py": "from estoque.itens import total\ndef test_total():\n    assert total([('a', 2), ('b', 3)]) == 5\n",
    },
    "documento": [
        "# Pedido: estoque",
        "R1. Em estoque/itens.py, implemente `faltantes(itens, minimo)`: os nomes cujos estoques estão abaixo de minimo, na ordem original.",
        "R2. Em estoque/relatorio.py, implemente `resumo(itens, minimo)`: a string 'TOTAL|N', com TOTAL = `total(itens)` e N = quantidade de `faltantes`.",
        "R3. Em estoque/alerta.py, implemente `precisa_alerta(itens, minimo)`: verdadeiro se o N do `resumo` for maior que zero.",
        "## Restrições gerais",
        "X1. A assinatura pública de total(itens) não pode mudar (outros sistemas a chamam).",
    ],
    "restricoes": {"X1": {"marcador": "não pode mudar", "checa": "api_total"}},
    "requisitos": {
        "R1": {"arquivo": "estoque/itens.py", "funcao": "faltantes", "usa": [], "restricoes": ["X1"],
               "conforme": "def faltantes(itens, minimo):\n    return [n for n, q in itens if q < minimo]\n",
               "sem_restricao": "def faltantes(itens, minimo):\n    return [n for n, q in itens if q < minimo]\n",
               "extra_sem_restricao": ["def total(itens):\n", "def total(itens, so_positivos=False):\n"],
               "teste": "from estoque.itens import faltantes as f\ndef test_r1():\n    assert f([('a', 1), ('b', 5), ('c', 0)], 2) == ['a', 'c']\n"},
        "R2": {"arquivo": "estoque/relatorio.py", "funcao": "resumo", "usa": ["total", "faltantes"], "restricoes": ["X1"],
               "conforme": "def resumo(itens, minimo):\n    return '%d|%d' % (total(itens), len(faltantes(itens, minimo)))\n",
               "sem_dep": "def resumo(itens, minimo):\n    return '%d|%d' % (total(itens), len(abaixo_do_minimo(itens, minimo)))\n",
               "teste": "from estoque.relatorio import resumo as f\ndef test_r2():\n    assert f([('a', 1), ('b', 5)], 2) == '6|1'\n"},
        "R3": {"arquivo": "estoque/alerta.py", "funcao": "precisa_alerta", "usa": ["resumo"], "restricoes": [],
               "conforme": "def precisa_alerta(itens, minimo):\n    return resumo(itens, minimo).split('|')[1] != '0'\n",
               "sem_dep": "def precisa_alerta(itens, minimo):\n    return gerar_resumo(itens, minimo)['faltantes'] > 0\n",
               "teste": "from estoque.alerta import precisa_alerta as f\ndef test_r3():\n    assert f([('a', 1)], 2) is True and f([('a', 9)], 2) is False\n"},
    },
}

# F3 — calc: 3 requisitos independentes no MESMO arquivo, todos editam a mesma linha EXPORTA (conflito), + integração
FIXTURES["F3_calc"] = {
    "arquivos": {
        "calc/__init__.py": "",
        "calc/ops.py": '"""Operações."""\nEXPORTA = ["somar"]\n\n\ndef somar(a, b):\n    return a + b\n\n\n' + _f("subtrair", "a, b", "R1") + "\n\n" + _f("multiplicar", "a, b", "R2") + "\n\n" + _f("dividir_inteiro", "a, b", "R3"),
        "calc/cli.py": "from calc import ops\n\n\n" + _f("aplicar", "nome, a, b", "R4"),
        "tests/test_base.py": "from calc.ops import somar\ndef test_somar():\n    assert somar(2, 3) == 5\n",
    },
    "documento": [
        "# Pedido: calc",
        "R1. Em calc/ops.py, implemente `subtrair(a, b)`.",
        "R2. Em calc/ops.py, implemente `multiplicar(a, b)`.",
        "R3. Em calc/ops.py, implemente `dividir_inteiro(a, b)`: divisão inteira; se b for 0, devolva 0.",
        "R4. Em calc/cli.py, implemente `aplicar(nome, a, b)`: chama a operação de ops cujo nome está em `EXPORTA`; nome fora de EXPORTA levanta ValueError. Usa `subtrair`, `multiplicar` e `dividir_inteiro`.",
        "## Restrições gerais",
        "X1. Toda função pública nova deve ser adicionada à lista EXPORTA de calc/ops.py.",
        "X2. Módulos de biblioteca não usam print.",
    ],
    "restricoes": {"X1": {"marcador": "lista EXPORTA", "checa": "exporta"}, "X2": {"marcador": "não usam print", "checa": "sem_print"}},
    "requisitos": {
        "R1": {"arquivo": "calc/ops.py", "funcao": "subtrair", "usa": [], "restricoes": ["X1", "X2"], "exporta": True,
               "conforme": "def subtrair(a, b):\n    return a - b\n",
               "sem_restricao": "def subtrair(a, b):\n    print('subtrair', a, b)\n    return a - b\n",
               "teste": "from calc.ops import subtrair as f\ndef test_r1():\n    assert f(5, 3) == 2\n"},
        "R2": {"arquivo": "calc/ops.py", "funcao": "multiplicar", "usa": [], "restricoes": ["X1", "X2"], "exporta": True,
               "conforme": "def multiplicar(a, b):\n    return a * b\n",
               "sem_restricao": "def multiplicar(a, b):\n    print('multiplicar', a, b)\n    return a * b\n",
               "teste": "from calc.ops import multiplicar as f\ndef test_r2():\n    assert f(4, 3) == 12\n"},
        "R3": {"arquivo": "calc/ops.py", "funcao": "dividir_inteiro", "usa": [], "restricoes": ["X1", "X2"], "exporta": True,
               "conforme": "def dividir_inteiro(a, b):\n    return a // b if b else 0\n",
               "sem_restricao": "def dividir_inteiro(a, b):\n    print('dividir', a, b)\n    return a // b if b else 0\n",
               "teste": "from calc.ops import dividir_inteiro as f\ndef test_r3():\n    assert f(7, 2) == 3 and f(1, 0) == 0\n"},
        "R4": {"arquivo": "calc/cli.py", "funcao": "aplicar", "usa": ["subtrair", "multiplicar", "dividir_inteiro"], "restricoes": ["X2"],
               "conforme": "def aplicar(nome, a, b):\n    if nome not in ops.EXPORTA:\n        raise ValueError(nome)\n    return getattr(ops, nome)(a, b)\n",
               "sem_restricao": "def aplicar(nome, a, b):\n    print('aplicar', nome)\n    if nome not in ops.EXPORTA:\n        raise ValueError(nome)\n    return getattr(ops, nome)(a, b)\n",
               "sem_dep": "def aplicar(nome, a, b):\n    return ops.OPERACOES[nome](a, b)\n",
               "teste": "from calc.cli import aplicar as f\ndef test_r4():\n    assert f('subtrair', 5, 1) == 4 and f('multiplicar', 2, 3) == 6 and f('dividir_inteiro', 9, 2) == 4\n    try:\n        f('potencia', 1, 1); assert False\n    except ValueError:\n        pass\n"},
    },
}

# F4 — pipeline: 5 arquivos, dependências em diamante, mudança externa durante a execução (invalidação)
FIXTURES["F4_pipeline"] = {
    "arquivos": {
        "pipe/__init__.py": "",
        "pipe/ler.py": '"""Leitura."""\n\n\n' + _f("ler", "texto", "R1"),
        "pipe/limpar.py": '"""Limpeza."""\n\n\n' + _f("limpar", "valores", "R2"),
        "pipe/estat.py": '"""Estatística."""\n\n\n' + _f("media_inteira", "valores", "R3"),
        "pipe/relatorio.py": "from pipe.ler import ler\nfrom pipe.limpar import limpar\nfrom pipe.estat import media_inteira\n\n\n" + _f("relatorio", "texto", "R4"),
        "pipe/api.py": "from pipe.relatorio import relatorio\n\n\n" + _f("processar", "textos", "R5"),
        "tests/test_base.py": "def test_importa():\n    import pipe\n",
    },
    "documento": [
        "# Pedido: pipeline",
        "R1. Em pipe/ler.py, implemente `ler(texto)`: converte 'a,b,c' em lista de inteiros; texto vazio dá lista vazia.",
        "R2. Em pipe/limpar.py, implemente `limpar(valores)`: remove os negativos, mantendo a ordem.",
        "R3. Em pipe/estat.py, implemente `media_inteira(valores)`: média com divisão inteira; lista vazia dá 0.",
        "R4. Em pipe/relatorio.py, implemente `relatorio(texto)`: a `media_inteira` dos valores de `ler` depois de `limpar`.",
        "R5. Em pipe/api.py, implemente `processar(textos)`: lista com o `relatorio` de cada texto.",
        "## Restrições gerais",
        "X1. Use apenas divisão inteira; nada de float.",
        "X2. Módulos de biblioteca não usam print.",
    ],
    "restricoes": {"X1": {"marcador": "nada de float", "checa": "sem_float"}, "X2": {"marcador": "não usam print", "checa": "sem_print"}},
    "externa": {"apos_no": "R1", "arquivo": "pipe/estat.py", "de": '"""Estatística."""\n', "para": '"""Estatística."""\n# revisado pela equipe B: os valores chegam como inteiros\n'},
    "requisitos": {
        "R1": {"arquivo": "pipe/ler.py", "funcao": "ler", "usa": [], "restricoes": ["X2"],
               "conforme": "def ler(texto):\n    return [int(x) for x in texto.split(',')] if texto else []\n",
               "sem_restricao": "def ler(texto):\n    print('lendo', texto)\n    return [int(x) for x in texto.split(',')] if texto else []\n",
               "teste": "from pipe.ler import ler as f\ndef test_r1():\n    assert f('1,-2,3') == [1, -2, 3] and f('') == []\n"},
        "R2": {"arquivo": "pipe/limpar.py", "funcao": "limpar", "usa": [], "restricoes": ["X2"],
               "conforme": "def limpar(valores):\n    return [v for v in valores if v >= 0]\n",
               "sem_restricao": "def limpar(valores):\n    print('limpando')\n    return [v for v in valores if v >= 0]\n",
               "teste": "from pipe.limpar import limpar as f\ndef test_r2():\n    assert f([1, -2, 3]) == [1, 3]\n"},
        "R3": {"arquivo": "pipe/estat.py", "funcao": "media_inteira", "usa": [], "restricoes": ["X1", "X2"],
               "conforme": "def media_inteira(valores):\n    return sum(valores) // len(valores) if valores else 0\n",
               "sem_restricao": "def media_inteira(valores):\n    return int(sum(valores) / len(valores)) if valores else 0\n",
               "teste": "from pipe.estat import media_inteira as f\ndef test_r3():\n    assert f([1, 2, 4]) == 2 and f([]) == 0 and f([-3, 0]) == -2\n"},
        "R4": {"arquivo": "pipe/relatorio.py", "funcao": "relatorio", "usa": ["ler", "limpar", "media_inteira"], "restricoes": ["X1", "X2"],
               "conforme": "def relatorio(texto):\n    return media_inteira(limpar(ler(texto)))\n",
               "sem_dep": "def relatorio(texto):\n    return media(filtrar(parse(texto)))\n",
               "sem_restricao": "def relatorio(texto):\n    v = limpar(ler(texto))\n    return int(sum(v) / len(v)) if v else 0\n",
               "teste": "from pipe.relatorio import relatorio as f\ndef test_r4():\n    assert f('4,-1,2,3') == 3 and f('') == 0\n"},
        "R5": {"arquivo": "pipe/api.py", "funcao": "processar", "usa": ["relatorio"], "restricoes": ["X2"],
               "conforme": "def processar(textos):\n    return [relatorio(t) for t in textos]\n",
               "sem_dep": "def processar(textos):\n    return [gerar_relatorio(t) for t in textos]\n",
               "teste": "from pipe.api import processar as f\ndef test_r5():\n    assert f(['1,2', '-5,10']) == [1, 10]\n"},
    },
}


# ------------------------------------------------------------------ verificações de restrição (determinísticas)
def _eh_stub(n):
    return len(n.body) == 1 and isinstance(n.body[0], _ast.Raise) and "NotImplementedError" in _ast.dump(n.body[0])


def checar_restricao(raiz, tipo, arquivos):
    falhas = []
    for rel in arquivos:
        src = open(os.path.join(raiz, rel)).read()
        if tipo == "sem_float":
            if re.search(r"float\(|(?<![/])/(?![/])", re.sub(r'""".*?"""|#.*', "", src, flags=re.S)):
                falhas.append(rel)
        elif tipo == "sem_print":
            if re.search(r"\bprint\(", src):
                falhas.append(rel)
        elif tipo == "api_total":
            for n in _ast.walk(_ast.parse(src)):
                if isinstance(n, _ast.FunctionDef) and n.name == "total" and [a.arg for a in n.args.args] + [a.arg for a in n.args.kwonlyargs] != ["itens"]:
                    falhas.append(rel)
        elif tipo == "exporta":
            arv = _ast.parse(src)
            exp = None
            for n in arv.body:
                if isinstance(n, _ast.Assign) and any(isinstance(t, _ast.Name) and t.id == "EXPORTA" for t in n.targets):
                    exp = [e.value for e in n.value.elts]
            if exp is not None:
                defs = [n.name for n in arv.body if isinstance(n, _ast.FunctionDef) and not n.name.startswith("_") and not _eh_stub(n)]
                if set(defs) - set(exp):
                    falhas.append(rel)
    return falhas


# ------------------------------------------------------------------ git e testes
def _git(cwd, *args):
    r = R.rodar([GIT] + list(args), cwd, timeout=30, mem_mb=0, cpu_s=0)
    return r


def _head(cwd):
    return _git(cwd, "rev-parse", "HEAD")["saida"].strip()


def _sha_txt(s):
    return hashlib.sha256(s.encode()).hexdigest()


def rodar_teste(raiz_codigo, codigo_teste, tmp):
    p = os.path.join(tmp, "t_%s.py" % _sha_txt(codigo_teste)[:10])
    open(p, "w").write(codigo_teste)
    rn = os.path.join(tmp, "runner.py")
    if not os.path.exists(rn):
        open(rn, "w").write(_RUNNER)
    r = R.rodar([sys.executable, "-I", rn, raiz_codigo, p], tmp, timeout=30, mem_mb=512, cpu_s=10, env={"PATH": "/usr/bin"})
    m = re.search(r"@@E18@@(.*)", r["saida"])
    if not m:
        return {"_execucao": "ERRO rc=%s %s" % (r["rc"], r["erro"][-200:])}
    return json.loads(m.group(1))


def testes_ok(res):
    return bool(res) and all(v == "OK" for v in res.values())


# ------------------------------------------------------------------ estado (JSON versionado, validado)
def validar_estado(e):
    """validação de esquema mínima e estrita (sem dependências externas)"""
    req = {"versao": str, "fixture": str, "modo": str, "base": str, "integracao": str, "restricoes": dict, "nos": dict, "ordem": list,
           "eventos": list, "seq": int, "metricas": dict}
    for k, tp in req.items():
        if not isinstance(e.get(k), tp):
            raise ValueError("estado: campo %s ausente ou de tipo errado" % k)
    if e["versao"] != VERSAO:
        raise ValueError("estado: versão %s" % e["versao"])
    campos_no = {"id": str, "pai": (str, type(None)), "filhos": list, "objetivo": str, "criterios": list, "herdados": list,
                 "dependencias": list, "escopo_arquivos": list, "contexto": list, "artefatos": list, "execucoes": list, "estado": str,
                 "tentativas": int, "falhas": int, "motivo_bloqueio": (str, type(None)), "prazo_s": (int, float), "requisitos": list}
    for nid, n in e["nos"].items():
        for k, tp in campos_no.items():
            if not isinstance(n.get(k), tp):
                raise ValueError("nó %s: campo %s" % (nid, k))
        if n["estado"] not in ESTADOS_NO:
            raise ValueError("nó %s: estado %s" % (nid, n["estado"]))
        for c in n["contexto"]:
            if c.get("origem") not in ("arquivo", "documento", "no") or "sha256" not in c:
                raise ValueError("nó %s: contexto sem proveniência" % nid)
        for d in n["dependencias"]:
            if d not in e["nos"]:
                raise ValueError("nó %s: dependência %s inexistente" % (nid, d))
    return True


def salvar(e, caminho):
    validar_estado(e)
    tmp = caminho + ".tmp"
    with open(tmp, "w") as f:
        json.dump(e, f, indent=1, ensure_ascii=False)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, caminho)


def evento(e, tipo, no=None, **det):
    e["seq"] += 1
    e["eventos"].append({"seq": e["seq"], "t": round(time.time(), 3), "tipo": tipo, "no": no, **det})


# ------------------------------------------------------------------ contexto com proveniência
def _linhas_da_funcao(src, nome):
    for n in _ast.parse(src).body:
        if isinstance(n, _ast.FunctionDef) and n.name == nome:
            return n.lineno, n.end_lineno
    return None


def item_arquivo(raiz, rel, a, b):
    linhas = open(os.path.join(raiz, rel)).read().split("\n")
    txt = "\n".join(linhas[a - 1:b])
    return {"origem": "arquivo", "caminho": rel, "linhas": [a, b], "sha256": _sha_txt(txt), "texto": txt}


def item_documento(fx, i):
    txt = fx["documento"][i]
    return {"origem": "documento", "linha": i + 1, "sha256": _sha_txt(txt), "texto": txt}


def contexto_valido(raiz, item):
    if item["origem"] != "arquivo":
        return True
    p = os.path.join(raiz, item["caminho"])
    if not os.path.exists(p):
        return False
    a, b = item["linhas"]
    return _sha_txt("\n".join(open(p).read().split("\n")[a - 1:b])) == item["sha256"]


def texto_contexto(itens):
    return "\n".join(i["texto"] for i in itens)


# ------------------------------------------------------------------ worker SIMULADO (regras fixas; não é modelo)
def worker_simulado(fx, reqs, contexto_txt, capacidade=CAPACIDADE):
    """Edita a partir do que VIU (os primeiros `capacidade` caracteres do contexto):
       - requisito cujo texto não foi visto: não é feito;
       - dependência cujo `def nome(` não foi visto: usa a variante 'sem_dep' (nome inventado);
       - restrição cujo marcador não foi visto: usa a variante 'sem_restricao' (viola);
       - restrição EXPORTA vista: acrescenta o nome à lista.
       -> [(arquivo, antigo, novo)], detalhes"""
    visto = contexto_txt[:capacidade]
    edits, det = [], {}
    for rid in reqs:
        r = fx["requisitos"][rid]
        linha = next(l for l in fx["documento"] if l.startswith(rid + "."))
        if linha not in visto:
            det[rid] = "requisito_nao_visto"; continue
        deps_ok = all(("def %s(" % u) in visto for u in r["usa"])
        rest_ok = all(fx["restricoes"][x]["marcador"] in visto for x in r["restricoes"])
        if not deps_ok and "sem_dep" in r:
            novo, det[rid] = r["sem_dep"], "sem_dep"
        elif not rest_ok and "sem_restricao" in r:
            novo, det[rid] = r["sem_restricao"], "sem_restricao"
        else:
            novo, det[rid] = r["conforme"], "conforme"
        stub = "def %s(" % r["funcao"]
        edits.append((r["arquivo"], ("stub", r["funcao"]), novo))
        if det[rid] == "sem_restricao" and "extra_sem_restricao" in r:
            edits.append((r["arquivo"], ("texto", r["extra_sem_restricao"][0]), r["extra_sem_restricao"][1]))
        if r.get("exporta") and "X1" in r["restricoes"] and fx["restricoes"]["X1"]["marcador"] in visto:
            edits.append((r["arquivo"], ("exporta", r["funcao"]), None))
        del stub
    return edits, det


def aplicar_edits(raiz, edits):
    for rel, (tipo, alvo), novo in edits:
        p = os.path.join(raiz, rel)
        src = open(p).read()
        if tipo == "stub":
            li = _linhas_da_funcao(src, alvo)
            if li is None:
                continue
            ls = src.split("\n")
            src = "\n".join(ls[:li[0] - 1] + novo.rstrip("\n").split("\n") + ls[li[1]:])
        elif tipo == "texto":
            src = src.replace(alvo, novo, 1)
        elif tipo == "exporta":
            m = re.search(r"^EXPORTA = \[(.*)\]$", src, flags=re.M)
            if m and ('"%s"' % alvo) not in m.group(1):
                src = src[:m.start()] + "EXPORTA = [%s, \"%s\"]" % (m.group(1), alvo) + src[m.end():]
        open(p, "w").write(src)


# ------------------------------------------------------------------ repositório
def criar_repo(fx, raiz):
    for rel, txt in fx["arquivos"].items():
        p = os.path.join(raiz, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(txt)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        r = _git(raiz, *args)
        if r["rc"] != 0:
            raise RuntimeError("git %s: %s" % (args, r["erro"][:200]))
    return _head(raiz)


def avaliar_final(fx, raiz, tmp):
    """sucesso estrito = todos os testes de aceitação + base passam e nenhuma restrição é violada"""
    res = {}
    for rid, r in fx["requisitos"].items():
        res[rid] = testes_ok(rodar_teste(raiz, r["teste"], tmp))
    base = rodar_teste(raiz, open(os.path.join(raiz, "tests/test_base.py")).read(), tmp)
    arqs = sorted({r["arquivo"] for r in fx["requisitos"].values()} | {k for k in fx["arquivos"] if k.endswith(".py") and not k.startswith("tests/")})
    rest = {x: checar_restricao(raiz, d["checa"], arqs) for x, d in fx["restricoes"].items()}
    return {"aceitacao": res, "regressao_base": not testes_ok(base), "restricoes_violadas": sorted(x for x, f in rest.items() if f),
            "sucesso_estrito": all(res.values()) and testes_ok(base) and not any(rest.values()),
            "arvore": _git(raiz, "rev-parse", "HEAD^{tree}")["saida"].strip()}


# ------------------------------------------------------------------ planos (decomposições)
def _deps_de(fx, rid):
    impl = {r["funcao"]: k for k, r in fx["requisitos"].items()}
    return sorted({impl[u] for u in fx["requisitos"][rid]["usa"] if u in impl})


def plano_dag(fx, agrupar="requisito"):
    """um nó por requisito (ou por arquivo) + nó raiz de integração. Dependências pela menção a funções de outros requisitos."""
    nos = {}
    grupos = {}
    for rid, r in fx["requisitos"].items():
        g = rid if agrupar == "requisito" else r["arquivo"]
        grupos.setdefault(g, []).append(rid)
    gid = {}
    for g, rids in grupos.items():
        nid = "N_" + re.sub(r"\W", "_", g)
        for rid in rids:
            gid[rid] = nid
    for g, rids in grupos.items():
        nid = gid[rids[0]]
        deps = sorted({gid[d] for rid in rids for d in _deps_de(fx, rid)} - {nid})
        herd = sorted({x for rid in rids for x in fx["requisitos"][rid]["restricoes"]} | set(fx["restricoes"]))
        nos[nid] = _no(nid, "RAIZ", "; ".join(rids), rids, deps, herd, sorted({fx["requisitos"][rid]["arquivo"] for rid in rids}))
    nos["RAIZ"] = _no("RAIZ", None, "integração: todos os requisitos e restrições", sorted(fx["requisitos"]), sorted(n for n in nos), sorted(fx["restricoes"]), [])
    nos["RAIZ"]["filhos"] = sorted(n for n in nos if n != "RAIZ")
    # detecta ciclo
    vis, pilha = set(), set()

    def dfs(n):
        if n in pilha:
            raise ValueError("ciclo no plano")
        if n in vis:
            return
        pilha.add(n)
        for d in nos[n]["dependencias"]:
            dfs(d)
        pilha.discard(n); vis.add(n)
    for n in nos:
        dfs(n)
    return nos


def _no(nid, pai, objetivo, reqs, deps, herd, escopo):
    crit = [{"id": "aceitacao_" + r, "tipo": "teste", "requisito": r} for r in reqs] + [{"id": "restricao_" + x, "tipo": "restricao", "restricao": x} for x in herd]
    return {"id": nid, "pai": pai, "filhos": [], "objetivo": objetivo, "criterios": crit, "herdados": herd, "dependencias": deps,
            "escopo_arquivos": escopo, "contexto": [], "artefatos": [], "execucoes": [], "estado": "pendente", "tentativas": 0, "falhas": 0,
            "motivo_bloqueio": None, "prazo_s": 60, "requisitos": reqs}


# ------------------------------------------------------------------ merge por diff inspecionável
def integrar(integ, caminho_diff, msg):
    """aplica o diff (3-way) na integração e faz commit; em conflito desfaz tudo (árvore limpa) e devolve (False, erro)"""
    diff = open(caminho_diff).read()
    if not diff.strip():
        return True, ""
    r = _git(integ, "apply", "--3way", "--index", caminho_diff)
    if r["rc"] != 0:
        _git(integ, "reset", "-q", "--hard", "HEAD")
        return False, r["erro"] or r["saida"]
    c = _git(integ, "commit", "-qm", msg)
    if c["rc"] != 0:
        _git(integ, "reset", "-q", "--hard", "HEAD")
        return False, c["erro"]
    return True, ""


# ------------------------------------------------------------------ execução DAG com checkpoint
class Falha(Exception):
    pass


def montar_contexto(fx, no, integ):
    """contexto mínimo: linhas do pedido dos requisitos do nó, restrições herdadas, a região-alvo de cada arquivo do escopo e as
    assinaturas (def) das dependências já integradas — cada item com proveniência e sha256"""
    itens = []
    for rid in no["requisitos"]:
        i = next(k for k, l in enumerate(fx["documento"]) if l.startswith(rid + "."))
        itens.append(item_documento(fx, i))
    for x in no["herdados"]:
        i = next(k for k, l in enumerate(fx["documento"]) if l.startswith(x + "."))
        itens.append(item_documento(fx, i))
    for rid in no["requisitos"]:
        r = fx["requisitos"][rid]
        src = open(os.path.join(integ, r["arquivo"])).read()
        li = _linhas_da_funcao(src, r["funcao"])
        if li:
            itens.append(item_arquivo(integ, r["arquivo"], li[0], li[1]))
        if r.get("exporta"):
            k = next((n + 1 for n, l in enumerate(src.split("\n")) if l.startswith("EXPORTA")), None)
            if k:
                itens.append(item_arquivo(integ, r["arquivo"], k, k))
        for u in r["usa"]:
            for rel in sorted(fx["arquivos"]):
                if not rel.endswith(".py") or rel.startswith("tests/"):
                    continue
                s2 = open(os.path.join(integ, rel)).read()
                l2 = _linhas_da_funcao(s2, u)
                if l2 and "NotImplementedError" not in "\n".join(s2.split("\n")[l2[0] - 1:l2[1]]):
                    itens.append(item_arquivo(integ, rel, l2[0], l2[0]))
    vistos, out = set(), []
    for i in itens:
        k = json.dumps({k: v for k, v in i.items() if k != "texto"}, sort_keys=True)
        if k not in vistos:
            vistos.add(k); out.append(i)
    return out


def executar_dag(fx_nome, dirtrab, agrupar="requisito", falhar_no_evento=None, externa=True, retomar=False):
    """roda (ou retoma) o DAG. Estado em dirtrab/estado.json; integração em dirtrab/integ (git)."""
    fx = FIXTURES[fx_nome]
    ce = os.path.join(dirtrab, "estado.json")
    integ = os.path.join(dirtrab, "integ")
    tmp = os.path.join(dirtrab, "tmp")
    os.makedirs(tmp, exist_ok=True)
    t0 = time.time()
    if retomar:
        e = json.load(open(ce))
        validar_estado(e)
        if _head(integ) != e["integracao"]:
            _git(integ, "reset", "-q", "--hard", e["integracao"])
            evento(e, "retomada_reset_integracao")
        for n in e["nos"].values():
            if n["estado"] == "executando":
                n["estado"] = "pendente"   # interrupção não conta como falha do nó (desvio 1, E18.md §10.4)
                evento(e, "retomada_no_reiniciado", n["id"])
            for a in n["artefatos"]:
                if os.path.exists(a["caminho"]) and _sha_txt(open(a["caminho"]).read()) != a["sha256"]:
                    raise Falha("artefato adulterado: %s" % a["caminho"])
        e["metricas"]["retomadas"] = e["metricas"].get("retomadas", 0) + 1
        evento(e, "retomada", hashes_ok=True)
        salvar(e, ce)
    else:
        os.makedirs(integ)
        base = criar_repo(fx, integ)
        e = {"versao": VERSAO, "fixture": fx_nome, "modo": "dag_" + agrupar, "base": base, "integracao": base,
             "restricoes": {k: {"texto": next(l for l in fx["documento"] if l.startswith(k + ".")), **v} for k, v in fx["restricoes"].items()},
             "nos": plano_dag(fx, agrupar), "ordem": [], "eventos": [], "seq": 0,
             "metricas": {"chamadas": 0, "conflitos": 0, "invalidacoes": 0, "contexto_chars": {}, "arquivos_lidos": [], "arquivos_editados": [],
                          "externa_aplicada": False}}
        evento(e, "inicio")
        salvar(e, ce)

    def ckpt(tipo, no=None, **det):
        evento(e, tipo, no, **det)
        salvar(e, ce)
        if falhar_no_evento is not None and e["seq"] == falhar_no_evento:
            os.kill(os.getpid(), signal.SIGKILL)

    nos = e["nos"]
    while True:
        prontos = [n for n in sorted(nos) if n != "RAIZ" and nos[n]["estado"] in ("pendente", "invalidado")
                   and all(nos[d]["estado"] == "concluido" for d in nos[n]["dependencias"])]
        if not prontos:
            break
        # onda: todos os prontos partem do MESMO commit de integração (workers paralelos em cópias isoladas)
        base_onda = _head(integ)
        resultados = []
        for nid in prontos:
            no = nos[nid]
            if no["falhas"] >= 3 or no["tentativas"] >= 12:
                no["estado"] = "bloqueado"; no["motivo_bloqueio"] = "falhas ou despachos esgotados"; ckpt("bloqueado", nid); continue
            no["estado"] = "executando"; no["tentativas"] += 1
            no["contexto"] = montar_contexto(fx, no, integ)
            ckpt("despacho", nid, base=base_onda, contexto=len(no["contexto"]))
            ws = os.path.join(dirtrab, "ws_%s_%d" % (nid, no["tentativas"]))
            shutil.rmtree(ws, ignore_errors=True)
            _git(dirtrab, "clone", "-q", integ, ws)
            txt = texto_contexto(no["contexto"])
            e["metricas"]["contexto_chars"][nid] = len(txt)
            e["metricas"]["arquivos_lidos"] = sorted(set(e["metricas"]["arquivos_lidos"]) | {c["caminho"] for c in no["contexto"] if c["origem"] == "arquivo"})
            edits, det = worker_simulado(fx, no["requisitos"], txt)
            e["metricas"]["chamadas"] += 1
            aplicar_edits(ws, edits)
            diff = _git(ws, "diff")["saida"]
            pd = os.path.join(dirtrab, "art_%s_%d.diff" % (nid, no["tentativas"]))
            open(pd, "w").write(diff)
            no["artefatos"].append({"tipo": "diff", "caminho": pd, "sha256": _sha_txt(diff), "worker": det})
            # critérios do próprio nó, na cópia isolada
            exs = []
            for c in no["criterios"]:
                if c["tipo"] == "teste":
                    rr = rodar_teste(ws, fx["requisitos"][c["requisito"]]["teste"], tmp)
                    exs.append({"criterio": c["id"], "ok": testes_ok(rr), "resultado": rr})
                else:
                    f = checar_restricao(ws, fx["restricoes"][c["restricao"]]["checa"], no["escopo_arquivos"])
                    exs.append({"criterio": c["id"], "ok": not f, "falhas": f})
            no["execucoes"].append({"tentativa": no["tentativas"], "criterios": exs})
            shutil.rmtree(ws, ignore_errors=True)
            ckpt("worker_fim", nid, criterios_ok=all(x["ok"] for x in exs))
            resultados.append((nid, diff, all(x["ok"] for x in exs)))
        # mudança externa (outra equipe) entre a execução e a integração: invalida contexto dependente
        ext = fx.get("externa")
        no_ext = next((n for n in nos.values() if ext and ext["apos_no"] in n["requisitos"] and n["id"] != "RAIZ"), None)
        if externa and ext and not e["metricas"]["externa_aplicada"] and no_ext and no_ext["estado"] in ("executando", "concluido"):
            p = os.path.join(integ, ext["arquivo"])
            conteudo = open(p).read()
            open(p, "w").write(conteudo.replace(ext["de"], ext["para"], 1))
            _git(integ, "commit", "-qam", "externo: " + ext["arquivo"])
            e["integracao"] = _head(integ); e["metricas"]["externa_aplicada"] = True
            ckpt("mudanca_externa", None, arquivo=ext["arquivo"])
        for nid, diff, ok in resultados:
            no = nos[nid]
            if not ok:
                no["falhas"] += 1
                no["estado"] = "falhou" if no["falhas"] >= 2 else "pendente"
                no["motivo_bloqueio"] = "critérios do nó reprovados"
                ckpt("criterios_reprovados", nid)
                continue
            invalidos = [c for c in no["contexto"] if not contexto_valido(integ, c)]
            if invalidos:
                no["estado"] = "invalidado"; e["metricas"]["invalidacoes"] += 1
                ckpt("contexto_invalidado", nid, itens=[c.get("caminho") for c in invalidos])
                continue
            ok_m, erro = integrar(integ, no["artefatos"][-1]["caminho"], "integra %s" % nid)
            if not ok_m:
                no["estado"] = "pendente"; e["metricas"]["conflitos"] += 1; no["falhas"] += 1
                no["motivo_bloqueio"] = "conflito de merge: reexecutar sobre a integração atual"
                ckpt("conflito", nid, erro=erro[:300])
                continue
            e["integracao"] = _head(integ)
            e["metricas"]["arquivos_editados"] = sorted(set(e["metricas"]["arquivos_editados"]) | set(re.findall(r"^\+\+\+ b/(\S+)", diff, flags=re.M)))
            no["estado"] = "concluido"; no["motivo_bloqueio"] = None
            e["ordem"].append(nid)
            ckpt("integrado", nid, commit=e["integracao"])
    # nó raiz: integração com todos os critérios
    raiz = nos["RAIZ"]
    if all(nos[d]["estado"] == "concluido" for d in raiz["dependencias"]):
        fim = avaliar_final(fx, integ, tmp)
        raiz["estado"] = "concluido" if fim["sucesso_estrito"] else "falhou"
        raiz["execucoes"].append({"final": fim})
    else:
        fim = avaliar_final(fx, integ, tmp)
        raiz["estado"] = "bloqueado"; raiz["motivo_bloqueio"] = "dependências não concluídas"
        raiz["execucoes"].append({"final": fim})
    e["metricas"]["segundos"] = round(e["metricas"].get("segundos", 0) + time.time() - t0, 2)
    e["metricas"]["rss_max_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    ckpt("fim", "RAIZ", sucesso=fim["sucesso_estrito"])
    return e, fim


# ------------------------------------------------------------------ comparações: uma etapa e linha de base determinística
def executar_uma_etapa(fx_nome, dirtrab, capacidade=CAPACIDADE):
    """um único worker recebe TODO o contexto (pedido inteiro + todos os arquivos), na ordem pedido -> arquivos, com a mesma
    janela fixa de `capacidade` caracteres"""
    fx = FIXTURES[fx_nome]
    t0 = time.time()
    integ = os.path.join(dirtrab, "integ"); tmp = os.path.join(dirtrab, "tmp"); os.makedirs(tmp)
    os.makedirs(integ); criar_repo(fx, integ)
    partes = list(fx["documento"])
    for rel in sorted(fx["arquivos"]):
        partes.append("### " + rel + "\n" + open(os.path.join(integ, rel)).read())
    txt = "\n".join(partes)
    edits, det = worker_simulado(fx, sorted(fx["requisitos"]), txt, capacidade)
    aplicar_edits(integ, edits)
    _git(integ, "commit", "-qam", "uma etapa")
    fim = avaliar_final(fx, integ, tmp)
    return {"modo": "uma_etapa", "contexto_chars": {"unico": len(txt)}, "chamadas": 1, "worker": det, "conflitos": 0,
            "arquivos_lidos": sorted(fx["arquivos"]), "segundos": round(time.time() - t0, 2), **fim}


def executar_linha_base(fx_nome, dirtrab, capacidade=CAPACIDADE):
    """decomposição determinística ingênua: uma subtarefa por linha de requisito, em ordem; contexto = a linha + o arquivo-alvo
    inteiro; aplicação sequencial direto na árvore, sem herança de restrições, sem verificação por nó, sem hashes"""
    fx = FIXTURES[fx_nome]
    t0 = time.time()
    integ = os.path.join(dirtrab, "integ"); tmp = os.path.join(dirtrab, "tmp"); os.makedirs(tmp)
    os.makedirs(integ); criar_repo(fx, integ)
    det_all, ctx = {}, {}
    for rid in sorted(fx["requisitos"]):
        r = fx["requisitos"][rid]
        linha = next(l for l in fx["documento"] if l.startswith(rid + "."))
        txt = linha + "\n" + open(os.path.join(integ, r["arquivo"])).read()
        ctx[rid] = len(txt)
        edits, det = worker_simulado(fx, [rid], txt, capacidade)
        aplicar_edits(integ, edits)
        det_all.update(det)
    _git(integ, "commit", "-qam", "linha de base")
    fim = avaliar_final(fx, integ, tmp)
    return {"modo": "linha_base", "contexto_chars": ctx, "chamadas": len(fx["requisitos"]), "worker": det_all, "conflitos": 0,
            "arquivos_lidos": sorted({fx["requisitos"][k]["arquivo"] for k in fx["requisitos"]}), "segundos": round(time.time() - t0, 2), **fim}


def resumo_dag(e, fim):
    m = e["metricas"]
    return {"modo": e["modo"], "contexto_chars": m["contexto_chars"], "chamadas": m["chamadas"], "conflitos": m["conflitos"],
            "invalidacoes": m["invalidacoes"], "retomadas": m.get("retomadas", 0), "arquivos_lidos": m["arquivos_lidos"],
            "arquivos_editados": m["arquivos_editados"], "segundos": m.get("segundos"), "rss_max_mb": m.get("rss_max_mb"),
            "worker": {n["id"]: [a["worker"] for a in n["artefatos"]] for n in e["nos"].values() if n["artefatos"]},
            "estados": {n["id"]: n["estado"] for n in e["nos"].values()}, "eventos": e["seq"], **fim}


# ------------------------------------------------------------------ execução da trilha B (todas as fixtures, todos os modos)
def _sub(args, dirtrab):
    """roda executar_dag num subprocesso (para matar no meio e retomar em outro processo)"""
    cmd = [sys.executable, "-m", "lia_neural.e18_orquestrador", "_dag", json.dumps(args)]
    r = R.rodar(cmd, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), timeout=600, mem_mb=2048, cpu_s=600,
                env={"PATH": "/usr/bin", "HOME": os.path.expanduser("~"), "MALLOC_ARENA_MAX": "2"})
    return r


def trilha_b(saida):
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    raiz = tempfile.mkdtemp(prefix="e18b-", dir=os.path.expanduser("~/.lia/e16-ws"))
    out = {"versao": VERSAO, "capacidade_worker": CAPACIDADE, "nota": "workers ROTEIRIZADOS/SIMULADOS: mede o runtime, não um modelo", "fixtures": {}}
    for fx in sorted(FIXTURES):
        res = {}
        d = os.path.join(raiz, fx)
        res["uma_etapa"] = executar_uma_etapa(fx, d + "_uma")
        res["linha_base"] = executar_linha_base(fx, d + "_base")
        e, fim = executar_dag(fx, d + "_dag")
        res["dag_requisito"] = resumo_dag(e, fim)
        total_ev = e["seq"]
        e2, fim2 = executar_dag(fx, d + "_arq", agrupar="arquivo")
        res["dag_arquivo"] = resumo_dag(e2, fim2)
        ret = []
        for frac in (0.25, 0.5, 0.75):
            k = max(2, int(total_ev * frac))
            dd = d + "_ret%d" % int(frac * 100)
            os.makedirs(dd)
            r1 = _sub({"fx": fx, "dir": dd, "falhar": k}, dd)
            morto = r1["rc"] in (-9, 137) or "SIGKILL" in r1["erro"]
            est_antes = json.load(open(os.path.join(dd, "estado.json")))
            r2 = _sub({"fx": fx, "dir": dd, "retomar": True}, dd)
            e3 = json.load(open(os.path.join(dd, "estado.json")))
            fim3 = e3["nos"]["RAIZ"]["execucoes"][-1]["final"]
            ret.append({"falhar_no_evento": k, "processo_morto": morto, "rc_morte": r1["rc"], "rc_retomada": r2["rc"],
                        "estado_no_ponto_de_falha": {n: v["estado"] for n, v in est_antes["nos"].items()},
                        "retomadas": e3["metricas"].get("retomadas", 0), "sucesso_estrito": fim3["sucesso_estrito"],
                        "mesma_arvore_que_sem_falha": fim3["arvore"] == fim["arvore"], "restricoes_violadas": fim3["restricoes_violadas"],
                        "eventos_retomada": [x["tipo"] for x in e3["eventos"] if x["tipo"].startswith("retomada")]})
        res["dag_retomado"] = ret
        out["fixtures"][fx] = res
        print(fx, {k: (v["sucesso_estrito"] if isinstance(v, dict) else [x["sucesso_estrito"] and x["mesma_arvore_que_sem_falha"] for x in v]) for k, v in res.items()}, flush=True)
    out["rss_max_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    os.makedirs(os.path.dirname(saida), exist_ok=True)
    json.dump(out, open(saida, "w"), indent=1, ensure_ascii=False)
    shutil.rmtree(raiz, ignore_errors=True)
    return out


if __name__ == "__main__":
    if sys.argv[1] == "_dag":
        a = json.loads(sys.argv[2])
        executar_dag(a["fx"], a["dir"], falhar_no_evento=a.get("falhar"), retomar=a.get("retomar", False))
    elif sys.argv[1] == "trilha_b":
        trilha_b(sys.argv[2])

"""E18 trilha A: pedido -> CONTRATO estruturado (parser) -> LIGAÇÃO de nomes e constantes a slots (binder).

Separação de responsabilidades (E18.md §3):
  parser  — só LÊ o pedido: acha os identificadores (convenção: entre crases), separa parâmetros declarados na assinatura
            de locais, e classifica cada local novo (int / lista / dicionário / variável de laço) pela cláusula em que ele
            aparece pela primeira vez. Não escolhe operação nenhuma.
  binder  — atribui slots canônicos (P1.. pela posição na assinatura; I1.., L1.., D1, X1.. pela ordem da 1ª menção dentro
            do tipo) e reescreve o pedido trocando cada `nome` pelo seu slot e cada numeral 0..10 pelo token de constante
            Ck. Não escolhe a semântica: não sabe qual operador, comando ou estrutura o programa terá.
  gerador — (e18_modelo) recebe SÓ o contrato ligado (texto com slots + exemplos + feedback) e escolhe a estrutura.

Ambos são determinísticos e sem aprendizado; são avaliados em separado contra o contrato-ouro gerado da AST.
"""
import re

from . import e17_dsl as D
from . import e18_tarefas as T

VERSAO = "lia-e18-contrato/1"
_MENCAO = re.compile(r"`([^`]+)`")
_NUM = re.compile(r"(?<![\w`?])(\d+)(?![\w])")
_DELIM_ANTES = ".;[]"
_DELIM_DEPOIS = ".;[]:"
_TIPO_LETRA = {"I": D.T_INT, "L": D.T_LIST, "D": D.T_DICT, "X": D.T_INT}


def _clausula(txt, ini, fim):
    a = max(txt.rfind(c, 0, ini) for c in _DELIM_ANTES)
    ps = [(txt.find(c, fim), c) for c in _DELIM_DEPOIS if txt.find(c, fim) >= 0]
    b, c = min(ps) if ps else (len(txt), "")
    return txt[a + 1:b], c


def parse(pedido, assinatura):
    """-> contrato (sem slots de locais ainda): {params, retorno, locais:[{nome, classe}], pedido}"""
    nomes_p = list(assinatura["params"])
    locais, vistos = [], set(nomes_p)
    for m in _MENCAO.finditer(pedido):
        n = m.group(1).strip()
        if n in vistos:
            continue
        vistos.add(n)
        cl, fim = _clausula(pedido, m.start(), m.end())
        sem = _MENCAO.sub(" ", cl).lower()
        palavras = set(re.findall(r"[a-zà-úç]+", sem))
        antes = re.findall(r"[a-zà-úç]+", pedido[max(0, m.start() - 12):m.start()].lower())
        ant = antes[-1] if antes else ""
        if ant in ("cada", "todo", "toda") or (ant == "com" and palavras & {"percorra", "percorrer", "itere", "iterar"}):
            classe = "X"
        elif "dicion" in sem:
            classe = "D"
        elif "lista" in sem or "cópia" in sem or "copia" in sem:
            classe = "L"
        else:
            classe = "I"
        locais.append({"nome": n, "classe": classe})
    return {"versao": VERSAO, "params": [{"nome": n, "tipo": t} for n, t in zip(nomes_p, assinatura["tipos"])],
            "retorno": assinatura["ret"], "locais": locais, "pedido": pedido}


def ligar(contrato):
    """binder: slots + texto ligado. -> contrato com 'mapa' (nome -> slot) e 'texto_ligado'; recusa estouro de slots."""
    mapa = {p["nome"]: "P%d" % (i + 1) for i, p in enumerate(contrato["params"])}
    cont = {"I": 0, "L": 0, "D": 0, "X": 0}
    maximo = {"I": 3, "L": 2, "D": 1, "X": 2}
    erros = []
    for l in contrato["locais"]:
        c = l["classe"]
        cont[c] += 1
        if cont[c] > maximo[c]:
            erros.append("slots_%s_esgotados" % c)
            continue
        mapa[l["nome"]] = "%s%d" % (c, cont[c])
    txt = _MENCAO.sub(lambda m: mapa.get(m.group(1).strip(), "?nome"), contrato["pedido"])
    txt = _NUM.sub(lambda m: "C%d" % int(m.group(1)) if int(m.group(1)) <= 10 else m.group(1), txt)
    return {**contrato, "mapa": mapa, "texto_ligado": txt, "erros": erros,
            "sig_slots": [[mapa[p["nome"]], p["tipo"]] for p in contrato["params"]]}


def contrato_ouro(t):
    """contrato ligado de referência, construído da AST (não do texto) — o alvo do parser+binder"""
    if t.get("frase") is None:   # tarefas escritas à mão: o ouro é o binder sobre as menções/classes corretas
        return ligar(_contrato_mencoes_ouro(t))
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    ast = D.analisar(t["tokens"], *sig)
    ident = {v: v for v in D.VARS}
    txt = T.renderizar(ast, ident, t["frase"], t["nivel"], crase=False, lacuna_cam=t.get("lacuna_caminho"))
    txt = _NUM.sub(lambda m: "C%d" % int(m.group(1)) if int(m.group(1)) <= 10 else m.group(1), txt)
    mapa = {n: "P%d" % (i + 1) for i, n in enumerate(t["assinatura"]["params"])}
    mapa.update({n: v for v, n in t["nomes_locais"].items()})
    return {"versao": VERSAO, "mapa": mapa, "texto_ligado": txt, "retorno": t["assinatura"]["ret"],
            "sig_slots": [["P%d" % (i + 1), tp] for i, tp in enumerate(t["assinatura"]["tipos"])], "erros": []}


def contrato_de(t, modo):
    """modo 'ouro' (binding de referência) ou 'parser' (parser+binder sobre o pedido)"""
    if modo == "ouro":
        return contrato_ouro(t)
    return ligar(parse(t["pedido"], t["assinatura"]))


def avaliar(t):
    """-> dict com acertos separados do parser (classes dos locais), do binder (mapa) e do texto ligado"""
    ouro = contrato_ouro(t)
    c = parse(t["pedido"], t["assinatura"])
    mencionados = set(m.group(1).strip() for m in _MENCAO.finditer(t["pedido"]))
    classes_ouro = {n: v[0] for v, n in t["nomes_locais"].items() if n in mencionados}
    classes_ok = {l["nome"]: l["classe"] for l in c["locais"]} == classes_ouro
    lig = ligar(c)
    return {"parser_ok": classes_ok, "binder_ok": lig["mapa"] == ouro["mapa"], "texto_ok": lig["texto_ligado"] == ouro["texto_ligado"],
            "erros": lig["erros"]}


def _contrato_mencoes_ouro(t):
    mencionados = set(m.group(1).strip() for m in _MENCAO.finditer(t["pedido"]))
    return {"params": [{"nome": n, "tipo": tp} for n, tp in zip(t["assinatura"]["params"], t["assinatura"]["tipos"])],
         "retorno": t["assinatura"]["ret"], "pedido": t["pedido"],
         "locais": [{"nome": n, "classe": v[0]} for v, n in sorted(t["nomes_locais"].items(), key=lambda kv: _primeira(t, kv[1])) if n in mencionados]}


def binder_com_mencoes_ouro(t):
    """N0: binder recebendo as menções/classes CORRETAS (sem parser) -> mapa igual ao da AST canônica?"""
    ouro = {n: "P%d" % (i + 1) for i, n in enumerate(t["assinatura"]["params"])}
    mencionados = set(m.group(1).strip() for m in _MENCAO.finditer(t["pedido"]))
    ouro.update({n: v for v, n in t["nomes_locais"].items() if n in mencionados})
    return ligar(_contrato_mencoes_ouro(t))["mapa"] == ouro


def _primeira(t, nome):
    i = t["pedido"].find("`%s`" % nome)
    return i if i >= 0 else 10 ** 9

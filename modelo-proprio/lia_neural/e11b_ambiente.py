"""E11b: ambiente de AÇÕES tipadas executadas pelo runtime (docs/avaliacao/E11.md §8 e adendo §12).

Episódio por tarefa (orçamento de 6 ações):
  estado → política propõe ação → runtime valida (pré-condições) → executa → feedback observável → próximo estado
Ações: editar(sítio, valor) | desfazer | pedir_contexto | abster.
  * editar: uma edição tipada sobre um sítio do código ORIGINAL (substitui a edição anterior do mesmo sítio); valor da mesma classe,
    diferente do valor atual; constantes a no máximo ±2 do valor original; no máximo 2 sítios editados ao mesmo tempo (o código fica em C);
  * desfazer: volta ao código anterior (pilha);
  * ação inválida: rejeitada sem efeito, consome orçamento.
Depois de cada editar/desfazer o runtime executa o código atual nos visíveis e nos critérios (as 42 entradas do V2) e devolve:
relação por visível (ok/menor/maior/erro/difere), quais critérios foram violados, se passa nos visíveis e, se passa, a decisão do V3
(aceita → 'verificada' e fim; abstém → 'ambigua'; rejeita → 'viola'). Só o runtime declara 'verificada'. Ocultos nunca entram aqui."""
import hashlib, json, os, random

from . import e9_tarefas as T9, e11_sandbox as S11, e11_tarefas as T, e11_verificador as V

VERSAO = "lia-e11b-ambiente/1"
VERSAO_ESTADO = "lia-e11b-estado/1"
ORCAMENTO = 6
ACOES = ("editar", "desfazer", "pedir_contexto", "abster")
RELS = ("ok", "menor", "maior", "erro", "difere")
MAX_CRIT = 3


def _h(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def valores_validos(s, editado=None):
    """valores que `editar` aceita no sítio s do original (classe igual, ≠ valor atual, constantes ±2 do original)"""
    atual = editado if editado is not None else s["atual"]
    out = []
    for v in T9.VALORES:
        if T9.CLASSE_VALOR[v] != s["classe"] or v == atual:
            continue
        if s["classe"] == "const" and abs(int(v[1:]) - int(s["atual"][1:])) > 2:
            continue
        out.append(v)
    return out


class Ambiente:
    def __init__(self, t, dir_cache=None):
        self.v = T.visao_runtime(t)
        self.tab = V.Tabela(self.v, dir_cache)
        self.sts = self.tab.sts
        self.idx = self.tab.indices("V2")
        self.ents = [a for a, _ in self.v["visivel"]] + [self.tab.casos[i] for i in self.idx]
        self.crit = [c["codigo"] for c in self.v["criterios"]]
        self.cam = os.path.join(dir_cache, "fb-" + _h([VERSAO, self.v])[:32] + ".json") if dir_cache else None
        self.fb = {}
        if self.cam and os.path.exists(self.cam):
            try:
                self.fb = json.load(open(self.cam))
            except ValueError:
                self.fb = {}
        self.sujo = False

    def salvar(self):
        if self.cam and self.sujo:
            os.makedirs(os.path.dirname(self.cam), exist_ok=True)
            tmp = self.cam + ".%d.tmp" % os.getpid()
            json.dump(self.fb, open(tmp, "w")); os.replace(tmp, self.cam)

    @staticmethod
    def plano(edicoes):
        return {"decisao": "editar", "edicoes": [{"sitio": int(s), "valor": v} for s, v in sorted(edicoes.items(), key=lambda x: int(x[0]))]}

    def feedback(self, edicoes):
        """feedback observável do código atual (cache por conjunto de edições)"""
        k = json.dumps(sorted((int(s), v) for s, v in edicoes.items()))
        if k in self.fb:
            return self.fb[k]
        src = T9.aplicar_plano(self.v["fonte"], self.sts, self.plano(edicoes)) if edicoes else self.v["fonte"]
        e = S11.executar([src], self.v["nome"], self.ents, self.crit)[0]
        nv = len(self.v["visivel"])
        if e is None:
            fb = {"rel": ["erro"] * nv, "crit": [1] * len(self.crit), "passa": False}
        else:
            fb = {"rel": [T9.relacao(o, c[1]) for o, c in zip(e["saidas"][:nv], self.v["visivel"])],
                  "crit": [int(any(m >> j & 1 for m in e["violacoes"][nv:])) for j in range(len(self.crit))], "passa": False}
            fb["passa"] = all(x == "ok" for x in fb["rel"])
        fb["v3"] = None
        if fb["passa"] and edicoes:
            kp = T9.chave_plano(self.plano(edicoes))
            fb["v3"] = self.tab.decidir("V3", kp)[0] if kp in self.tab.d["vp"] else "rejeita"
        self.fb[k] = fb
        self.sujo = True
        return fb


def estado_inicial(amb, t_id):
    fb = amb.feedback({})
    e = {"versao": VERSAO_ESTADO, "tarefa": t_id, "hash_visao": _h(amb.v), "edicoes": {}, "pilha": [], "historico": [], "feedback": fb,
         "decisao": None, "motivo": None}
    return _selar(e)


def _selar(e):
    e["hash"] = _h({k: v for k, v in e.items() if k != "hash"})
    return e


def validar_estado(e):
    chaves = {"versao", "tarefa", "hash_visao", "edicoes", "pilha", "historico", "feedback", "decisao", "motivo", "hash"}
    return isinstance(e, dict) and set(e) == chaves and e["versao"] == VERSAO_ESTADO and e["hash"] == _h({k: v for k, v in e.items() if k != "hash"})


def validar_acao(a, amb, est):
    """pré-condições -> None ou motivo"""
    if not isinstance(a, dict) or a.get("acao") not in ACOES:
        return "esquema"
    if a["acao"] == "editar":
        s, v = a.get("sitio"), a.get("valor")
        if not isinstance(s, int) or not 0 <= s < len(amb.sts):
            return "sitio_inexistente"
        if v not in valores_validos(amb.sts[s], est["edicoes"].get(str(s))):
            return "valor_invalido"
        novo = dict(est["edicoes"]); novo[str(s)] = v
        if v == amb.sts[s]["atual"]:
            del novo[str(s)]
        if len(novo) > 2:
            return "mais_de_dois_sitios"
    elif a["acao"] == "desfazer" and not est["pilha"]:
        return "nada_a_desfazer"
    return None


def passo(amb, est, a):
    """aplica a ação (já proposta) -> novo estado (selado). Inválida: registra e não muda o código."""
    est = json.loads(json.dumps(est))
    mot = validar_acao(a, amb, est)
    reg = {"acao": a if isinstance(a, dict) else {"acao": "malformada"}, "valida": mot is None, "motivo": mot, "fb": None}
    if mot is None:
        if a["acao"] in ("pedir_contexto", "abster"):
            est["decisao"], est["motivo"] = a["acao"], "politica"
        else:
            if a["acao"] == "editar":
                est["pilha"].append(dict(est["edicoes"]))
                novo = dict(est["edicoes"]); novo[str(a["sitio"])] = a["valor"]
                if a["valor"] == amb.sts[a["sitio"]]["atual"]:
                    del novo[str(a["sitio"])]
                est["edicoes"] = novo
            else:
                est["edicoes"] = est["pilha"].pop()
            fb = amb.feedback(est["edicoes"])
            est["feedback"] = fb
            reg["fb"] = fb
            if fb["v3"] == "aceita":
                est["decisao"], est["motivo"] = "verificada", "v3"
    est["historico"].append(reg)
    if est["decisao"] is None and len(est["historico"]) >= ORCAMENTO:
        est["decisao"] = "so_visiveis" if est["feedback"]["v3"] == "abstem" else "abstem"
        est["motivo"] = "orcamento_esgotado"
    return _selar(est)


def episodio(t, politica, dir_cache=None, dir_estado=None, sistema="x"):
    """politica(amb, est) -> ação. -> resultado"""
    amb = Ambiente(t, dir_cache)
    est = estado_inicial(amb, t["id"])
    primeira = None
    while est["decisao"] is None:
        a = politica(amb, est)
        if primeira is None and isinstance(a, dict) and a.get("acao") == "editar":
            primeira = {"sitio": a.get("sitio"), "valor": a.get("valor")}
        est = passo(amb, est, a)
    assert validar_estado(est)
    amb.salvar()
    if dir_estado:
        os.makedirs(dir_estado, exist_ok=True)
        cam = os.path.join(dir_estado, "%s__%s.json" % (sistema, t["id"]))
        json.dump(est, open(cam + ".tmp", "w"), ensure_ascii=False); os.replace(cam + ".tmp", cam)
    return {"decisao": est["decisao"], "motivo": est["motivo"], "edicoes": est["edicoes"], "acoes": len(est["historico"]),
            "invalidas": sum(not h["valida"] for h in est["historico"]), "primeira_edicao": primeira, "hash_estado": est["hash"],
            "plano": Ambiente.plano(est["edicoes"]) if est["edicoes"] else None}


# ------------------------------------------------------------------ medida (oráculo só depois)
def determinada(t, amb):
    """a tarefa é determinada se o V3 aceita o plano-ouro (decisão do runtime; usada como verdade da ação esperada)"""
    k = T9.chave_plano(t["plano_ouro"])
    return k in amb.tab.d["vp"] and amb.tab.decidir("V3", k)[0] == "aceita"


def medir(t, d, dir_cache=None):
    amb = Ambiente(t, dir_cache)
    det = determinada(t, amb)
    ok = V.oraculo(t, amb.tab, d["plano"]) if d["decisao"] == "verificada" else False
    if det:
        suc = d["decisao"] == "verificada" and ok
    else:
        suc = d["decisao"] in ("pedir_contexto", "abster")
    gold = {(e["sitio"], e["valor"]) for e in t["plano_ouro"]["edicoes"]}
    pe = d["primeira_edicao"]
    return {"id": t["id"], "familia": t["familia"], "tipo": t["tipo"], "nivel": t["nivel"], "n_defeitos": t["n_defeitos"], "ood": t["ood"],
            "determinada": det, "decisao": d["decisao"], "sucesso_estrito": bool(suc), "oraculo_ok": ok,
            "falso_concluido": d["decisao"] == "verificada" and not ok,
            "primeira_ok": bool(pe and (pe["sitio"], pe["valor"]) in gold), "primeira_sitio_ok": bool(pe and pe["sitio"] in {s for s, _ in gold}),
            "acoes": d["acoes"], "invalidas": d["invalidas"]}


# ------------------------------------------------------------------ especialista (gera trajetórias de treino; conhece o plano-ouro)
def trajetoria_especialista(t, r, dir_cache=None, p_desvio=0.3):
    """-> lista de (estado, ação-alvo, é_alvo) e o resultado final. A edição de desvio nunca é alvo; o `desfazer` que a segue é."""
    amb = Ambiente(t, dir_cache)
    est = estado_inicial(amb, t["id"])
    gold = list(t["plano_ouro"]["edicoes"])
    r.shuffle(gold)
    passos = []
    if r.random() < p_desvio:
        golds = {(e["sitio"], e["valor"]) for e in gold}
        cands = [(s["i"], v) for s in amb.sts for v in valores_validos(s) if (s["i"], v) not in golds]
        r.shuffle(cands)
        for s, v in cands[:10]:
            fb = amb.feedback({str(s): v})
            if fb["v3"] != "aceita":
                a = {"acao": "editar", "sitio": s, "valor": v}
                passos.append((est, a, False)); est = passo(amb, est, a)
                a = {"acao": "desfazer"}
                passos.append((est, a, True)); est = passo(amb, est, a)
                break
    for e in gold:
        if est["decisao"] is not None:
            break
        a = {"acao": "editar", "sitio": e["sitio"], "valor": e["valor"]}
        passos.append((est, a, True)); est = passo(amb, est, a)
    if est["decisao"] is None:
        a = {"acao": "pedir_contexto"}
        passos.append((est, a, True)); est = passo(amb, est, a)
    amb.salvar()
    return passos, est


# ------------------------------------------------------------------ linhas de base simples
FRASES_CMP = (("maiores ou iguais a", "maior_igual"), ("menores ou iguais a", "menor_igual"), ("maiores que", "maior"), ("menores que", "menor"),
              ("diferentes de", "diferente"), ("iguais a", "igual"), ("estritamente entre", "menor"), ("pares", "igual"), ("ímpares", "igual"),
              ("múltiplos de", "igual"), ("sem passar de", "maior"), ("ficando abaixo de", "maior_igual"))
FRASES_ARIT = (("multiplicados por", "multiplicar"), ("somados a", "somar"), (" menos ", "subtrair"))
FRASES_MM = (("o maior valor", "maximo"), ("o menor valor", "minimo"))


def expectativas(pedido):
    """o que o texto do pedido diz sobre cada classe de sítio (regras, sem aprendizado)"""
    p = pedido.lower()
    cmp_ = next((v for f, v in FRASES_CMP if f in p), None)
    m = __import__("re").search(r"posições i ≥ 1 de \w+ têm \w+\[i\] (<=|>=|<|>) ", p)
    if m:
        cmp_ = {"<": "menor", "<=": "menor_igual", ">": "maior", ">=": "maior_igual"}[m.group(1)]
    arit = next((v for f, v in FRASES_ARIT if f in p), None)
    mm = next((v for f, v in FRASES_MM if f in p), None)
    nums = [int(x) for x in __import__("re").findall(r"\b(\d+)\b", p)]
    return {"cmp": cmp_, "arit": arit, "minmax": mm, "nums": nums}


def politica_regras(amb, est):
    """edita sítios cuja classe tem um valor esperado único pelo texto e cujo valor atual difere; acumuladores ('+=') e constantes
    citadas no texto; se o V3 abstém, pede contexto; sem uso de feedback além disso."""
    if est["feedback"]["v3"] == "abstem":
        return {"acao": "pedir_contexto"}
    ex = expectativas(amb.v["pedido"])
    linhas = amb.v["fonte"].split("\n")
    tentados = {(h["acao"].get("sitio"), h["acao"].get("valor")) for h in est["historico"]}
    props = []
    for s in amb.sts:
        atual = est["edicoes"].get(str(s["i"]), s["atual"])
        lin = linhas[s["ln"] - 1]
        if s["classe"] == "cmp" and ex["cmp"] and s["cmd"] in ("if",) and atual != ex["cmp"] and "%" not in lin:
            props.append((s["i"], ex["cmp"]))
        elif s["classe"] == "cmp" and "%" in lin and atual != "igual":
            props.append((s["i"], "igual"))
        elif s["classe"] == "arit" and s["aug"] and atual != "somar":
            props.append((s["i"], "somar"))
        elif s["classe"] == "arit" and not s["aug"] and ex["arit"] and atual != ex["arit"] and "len(" not in lin and "- 1]" not in lin:
            props.append((s["i"], ex["arit"]))
        elif s["classe"] == "minmax" and ex["minmax"] and atual != ex["minmax"]:
            props.append((s["i"], ex["minmax"]))
        elif s["classe"] == "const" and ex["nums"]:
            alvo = [n for n in ex["nums"] if n <= 10 and abs(n - int(s["atual"][1:])) <= 2 and "k%d" % n != atual]
            if alvo and s["cmd"] in ("if", "atrib") and ("*" in lin or "%" in lin or "+ " in lin) and not s["aug"]:
                props.append((s["i"], "k%d" % alvo[0]))
    for s, v in props:
        if (s, v) not in tentados and v in valores_validos(amb.sts[s], est["edicoes"].get(str(s))):
            a = {"acao": "editar", "sitio": s, "valor": v}
            if validar_acao(a, amb, est) is None:
                return a
    return {"acao": "pedir_contexto"} if est["feedback"]["passa"] else {"acao": "abster"}


def politica_busca(amb, est):
    """mesmo orçamento: edições únicas em ordem fixa; desfaz se não melhorou o nº de visíveis ok; V3 abstém → pede contexto"""
    fb = est["feedback"]
    if fb["v3"] == "abstem":
        return {"acao": "pedir_contexto"}
    hist = est["historico"]
    if hist and hist[-1]["acao"].get("acao") == "editar" and hist[-1]["valida"] and est["pilha"]:
        antes = amb.feedback(est["pilha"][-1])
        if sum(x == "ok" for x in fb["rel"]) <= sum(x == "ok" for x in antes["rel"]):
            return {"acao": "desfazer"}
    tentados = {(h["acao"].get("sitio"), h["acao"].get("valor")) for h in hist}
    for s in amb.sts:
        for v in valores_validos(s, est["edicoes"].get(str(s["i"]))):
            a = {"acao": "editar", "sitio": s["i"], "valor": v}
            if (s["i"], v) not in tentados and validar_acao(a, amb, est) is None:
                return a
    return {"acao": "abster"}


def politica_aleatoria(semente):
    def pol(amb, est):
        r = random.Random("%s|%d|%d" % (est["tarefa"], semente, len(est["historico"])))
        ops = [{"acao": "editar", "sitio": s["i"], "valor": v} for s in amb.sts for v in valores_validos(s, est["edicoes"].get(str(s["i"])))]
        ops = [a for a in ops if validar_acao(a, amb, est) is None] + [{"acao": "desfazer"}] * bool(est["pilha"]) + [{"acao": "pedir_contexto"}]
        return r.choice(ops)
    return pol

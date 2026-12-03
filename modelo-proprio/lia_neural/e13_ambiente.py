"""E13: runtime híbrido (docs/avaliacao/E13.md §4–§6). O runtime enumera C(D), executa o candidato escolhido, revela testes e conclui
(verificada / pedir_contexto) com o verificador de espaço de versões; a política só ORDENA ações (executar candidato, revelar teste).

Rótulos por execução (§6): positivos = candidatos não executados consistentes com a evidência JÁ CONHECIDA (ou testes que separam os
consistentes, quando há candidato aprovado e o verificador respondeu "rivais separáveis"). Dependem só da evidência visível."""
import copy, hashlib, json, random

from . import e13_tarefas as T

VERSAO = "lia-e13-ambiente/1"
ORCAMENTO = 8


class Mundo:
    def __init__(self, t):
        assert set(t) == set(T.CAMPOS_RUNTIME), "o runtime só recebe a visão de runtime"
        self.t = t
        self.lang = t["linguagem"]
        self.t_esq, self.sts = T.esqueleto_tarefa(t)
        self.d = tuple(t["valores_d"])
        self.perms = [list(p) for p in t["permitidos"]]
        self.S = len(self.d)
        self.ex = [(tuple(xs), k, y) for xs, k, y in t["pedido"]["exemplos"]]
        self.tx = [(tuple(xs), k) for xs, k in t["testes"]]
        self.ne, self.nt = len(self.ex), len(self.tx)
        G = T.entradas(t["semente_g"], T.N_G)
        casos = T.casos_prop(t["semente_g"])
        Xc = [(xs, k) for xs, k, _ in self.ex] + self.tx
        self.tab = T.Tabela(self.t_esq, self.sts, self.lang, t["nomes"]["f"], self.d, self.perms, Xc, G, casos)
        self.props = t["pedido"]["propriedades"]
        n = len(self.tab.mems)
        self.pviol = [tuple(p for p in self.props if not self.tab.props[i][p]) for i in range(n)]
        self.ex_ok = [all(self.tab.out[i][j] == self.ex[j][2] for j in range(self.ne)) for i in range(n)]
        self._esp = list(t["esperados_testes"])
        self.iD = self.tab.idx[self.d]
        # candidatos (C(D) sem D) na ordem de enumeração do runtime: nº de edições, sítio, valor
        self.cands = [i for i in range(n) if i != self.iD]
        self.edicoes = {i: [(s, self.tab.mems[i][s]) for s in range(self.S) if self.tab.mems[i][s] != self.d[s]] for i in self.cands}
        self.cands.sort(key=lambda i: (len(self.edicoes[i]), [(s, str(v)) for s, v in self.edicoes[i]]))

    def saida(self, i, j):
        return self.tab.out[i][j]

    def passa_conhecido(self, i, rev):
        o = self.tab.out[i]
        return self.ex_ok[i] and not self.pviol[i] and all(o[self.ne + j] == self._esp[j] for j in rev)

    def consistentes(self, rev):
        return [i for i in range(len(self.tab.mems)) if self.passa_conhecido(i, rev)]

    def separa(self, j, idxs):
        return len({self.tab.out[i][self.ne + j] for i in idxs}) > 1

    def verificador(self, i, rev):
        """i passa em tudo o que é conhecido: aceita / pedir_contexto / separaveis"""
        V = self.consistentes(rev)
        cls = {self.tab.cls[x] for x in V}
        if len(cls) == 1:
            return "aceita"
        livres = [j for j in range(self.nt) if j not in rev]
        return "separaveis" if any(self.separa(j, V) for j in livres) else "pedir_contexto"

    def esperado(self, j):
        return self._esp[j]


# ------------------------------------------------------------------ estado
def _selar(est):
    est = dict(est); est.pop("hash", None)
    est["hash"] = hashlib.sha256(json.dumps(est, sort_keys=True).encode()).hexdigest()[:16]
    return est


def validar_estado(est):
    e = dict(est); h = e.pop("hash", None)
    return h == hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()[:16]


def estado_inicial(mu):
    return _selar({"versao": VERSAO, "tarefa": mu.t["id"], "executados": [], "revelados": [], "historico": [], "aprovado": None,
                   "verificador": None, "decisao": None})


def acoes_validas(mu, est):
    ex = set(est["executados"])
    return [("executar", i) for i in mu.cands if i not in ex] + [("revelar", j) for j in range(mu.nt) if j not in est["revelados"]]


def passo(mu, est, a):
    assert est["decisao"] is None
    est = copy.deepcopy(est); est.pop("hash", None)
    tipo, x = a
    if tipo == "executar":
        assert x in mu.cands and x not in est["executados"], "ação inválida"
        est["executados"].append(x)
        if mu.passa_conhecido(x, est["revelados"]):
            est["aprovado"] = x
    elif tipo == "revelar":
        assert 0 <= x < mu.nt and x not in est["revelados"], "ação inválida"
        est["revelados"].append(x)
        ap = [i for i in est["executados"] if mu.passa_conhecido(i, est["revelados"])]
        est["aprovado"] = ap[-1] if ap else None
    else:
        raise ValueError(a)
    est["historico"].append([tipo, x])
    est["verificador"] = None
    if est["aprovado"] is not None:
        v = mu.verificador(est["aprovado"], est["revelados"])
        est["verificador"] = v
        if v == "aceita":
            est["decisao"] = "verificada"
        elif v == "pedir_contexto":
            est["decisao"] = "pedir_contexto"
    if est["decisao"] is None and len(est["historico"]) >= ORCAMENTO:
        est["decisao"] = "orcamento"
    return _selar(est)


def episodio(mu, pol, est0=None):
    est = est0 if est0 is not None else estado_inicial(mu)
    while est["decisao"] is None:
        est = passo(mu, est, pol(mu, est))
    return est


# ------------------------------------------------------------------ rótulos por execução (§6)
def positivos(mu, est):
    """ações positivas no estado, calculadas executando candidatos nas linhas já conhecidas (não usa a verdade)"""
    rev = est["revelados"]
    ex = set(est["executados"])
    K = mu.consistentes(rev)
    livres = [j for j in range(mu.nt) if j not in rev]
    tst = [("revelar", j) for j in livres if mu.separa(j, K)]
    if est["aprovado"] is not None and est["verificador"] == "separaveis":
        return tst
    cs = [("executar", i) for i in K if i in mu.edicoes and i not in ex]
    return cs if cs else tst


def especialista(mu, est):
    """gera estados: menor positivo (candidato com menos edições primeiro; teste que mais separa)"""
    ps = positivos(mu, est)
    if not ps:
        return acoes_validas(mu, est)[0]
    tst = [p for p in ps if p[0] == "revelar"]
    if tst:
        K = mu.consistentes(est["revelados"])
        return max(tst, key=lambda p: (len({mu.tab.out[i][mu.ne + p[1]] for i in K}), -p[1]))
    ordem = {i: n for n, i in enumerate(mu.cands)}
    return min(ps, key=lambda p: ordem[p[1]])


# ------------------------------------------------------------------ linhas de base
def _teste_padrao(mu, est):
    for j in range(mu.nt):
        if j not in est["revelados"]:
            return ("revelar", j)
    return None


def _pol_ordem_candidatos(chave):
    def pol(mu, est):
        if est["verificador"] == "separaveis":
            t = _teste_padrao(mu, est)
            if t:
                return t
        ex = set(est["executados"])
        rest = [i for i in mu.cands if i not in ex]
        if not rest:
            return _teste_padrao(mu, est)
        return ("executar", min(rest, key=lambda i: chave(mu, i)))
    return pol


politica_ordem = _pol_ordem_candidatos(lambda mu, i: mu.cands.index(i))


def descritor(mu, s, v):
    """descritor de uma edição: classe, papel e relação do valor (para frequência e para a rede)"""
    st = mu.sts[s]
    vd = mu.d[s]
    if st["classe"] == "const":
        rel = "%+d" % (v - vd)
    else:
        rel = "%s>%s" % (vd, v)
    return "%s|%s|%s" % (st["classe"], st["papel"], rel)


def politica_frequencia(tabela):
    """tabela: descritor -> frequência nos candidatos que passam na suíte completa (mundos de treino)"""
    def chave(mu, i):
        es = mu.edicoes[i]
        sc = 1.0
        for s, v in es:
            sc *= tabela.get(descritor(mu, s, v), 0.5) / max(1.0, sum(tabela.values()))
        return (-sc, len(es), mu.cands.index(i))
    return _pol_ordem_candidatos(chave)


_TOGGLE = {">": ">=", ">=": ">", "<": "<=", "<=": "<"}


def _sinal(mu):
    for j in range(mu.ne):
        o, y = mu.saida(mu.iD, j), mu.ex[j][2]
        if o != y:
            return 0 if o == "erro" else (1 if o > y else -1)
    return 0


def _rank_template(mu, s, v):
    cl = mu.sts[s]["classe"]
    vd = mu.d[s]
    p1 = 1 if _sinal(mu) <= 0 else -1
    if cl == "cmp" and _TOGGLE.get(vd) == v:
        return 0
    if cl == "const" and v - vd == p1:
        return 1
    if cl == "const" and v - vd == -p1:
        return 2
    if cl in ("arit", "minmax", "resto"):
        return 3
    if cl == "const":
        return 4
    return 5


def politica_busca_verificada(mu, est):
    if est["verificador"] == "separaveis":
        ap = [i for i in est["executados"] if mu.passa_conhecido(i, est["revelados"])]
        for j in range(mu.nt):
            if j not in est["revelados"] and len(ap) > 1 and mu.separa(j, ap):
                return ("revelar", j)
        t = _teste_padrao(mu, est)
        if t:
            return t
    ex = set(est["executados"])
    rest = [i for i in mu.cands if i not in ex]
    if not rest:
        return _teste_padrao(mu, est)
    return ("executar", min(rest, key=lambda i: (len(mu.edicoes[i]), sum(_rank_template(mu, s, v) for s, v in mu.edicoes[i]), mu.cands.index(i))))


def politica_aleatoria(semente):
    def pol(mu, est):
        r = random.Random("%s|%s|%d" % (semente, est["tarefa"], len(est["historico"])))
        vs = acoes_validas(mu, est)
        tipos = sorted({a[0] for a in vs})
        tp = r.choice(tipos)
        return r.choice([a for a in vs if a[0] == tp])
    return pol


def politica_exaustiva(mu, est):
    """teto de custo desigual: conhece o resultado de TODO C(D) nas linhas conhecidas (executa tudo)"""
    return especialista(mu, est)


# ------------------------------------------------------------------ visão da política (só o observável)
def visao(mu, est):
    rev = est["revelados"]
    exs = est["executados"]
    linhas = []
    for j, (xs, k, y) in enumerate(mu.ex):
        linhas.append({"tipo": "exemplo", "xs": list(xs), "k": k, "esperado": y, "obs_d": mu.saida(mu.iD, j)})
    for j, (xs, k) in enumerate(mu.tx):
        r = j in rev
        linhas.append({"tipo": "revelado" if r else "nao_revelado", "xs": list(xs), "k": k, "esperado": mu.esperado(j) if r else None,
                       "obs_d": mu.saida(mu.iD, mu.ne + j)})
    cands = []
    for i in mu.cands:
        c = {"edicoes": [[s, v] for s, v in mu.edicoes[i]], "executado": i in exs}
        if c["executado"]:
            o = mu.tab.out[i]
            c["saidas"] = [o[j] for j in range(mu.ne + mu.nt)]
            c["passa"] = [o[j] == mu.ex[j][2] for j in range(mu.ne)] + [(o[mu.ne + j] == mu.esperado(j)) if j in rev else None for j in range(mu.nt)]
            c["props_violadas"] = list(mu.pviol[i])
        cands.append(c)
    toks, pos = T.tokens_codigo(mu.t_esq, mu.sts, mu.d, mu.lang, mu.t["nomes"])
    return {"linguagem": mu.lang, "tokens": toks, "pos_sitios": pos,
            "sitios": [{"classe": s["classe"], "papel": s["papel"], "valor_d": mu.d[i], "permitidos": mu.perms[i]} for i, s in enumerate(mu.sts)],
            "props": list(mu.props), "linhas": linhas, "candidatos": cands, "ordem_executados": [mu.cands.index(i) for i in exs],
            "revelados": list(rev), "verificador": est["verificador"], "passo": len(est["historico"])}


def acao_para_indice(mu, a):
    """ação -> índice na lista (candidatos na ordem do runtime, depois testes)"""
    return mu.cands.index(a[1]) if a[0] == "executar" else len(mu.cands) + a[1]


def indice_para_acao(mu, k):
    return ("executar", mu.cands[k]) if k < len(mu.cands) else ("revelar", k - len(mu.cands))


# ------------------------------------------------------------------ medição (avaliador usa ocultos/validação; nunca o runtime)
def avaliador_ok(t, mu, i):
    if i is None:
        return False
    src = T.render(mu.t_esq, mu.sts, mu.tab.mems[i], mu.lang)
    X = [(tuple(xs), k) for xs, k, _ in t["ocultos"]] + [(tuple(xs), k) for xs, k, _ in t["validacao"]]
    ys = [y for _, _, y in t["ocultos"]] + [y for _, _, y in t["validacao"]]
    return T.executar([src], t["nomes"]["f"], mu.lang, X)[0] == ys


def medir(t, mu, est, avaliar=True):
    dec = est["decisao"]
    det = t["classe"] != "insuficiente"
    ok = avaliador_ok(t, mu, est["aprovado"]) if (avaliar and dec == "verificada") else False
    estrito = (dec == "verificada" and ok) if det else dec == "pedir_contexto"
    return {"tarefa": t["id"], "grupo": t["grupo"], "familia": t["familia"], "classe": t["classe"], "linguagem": t["linguagem"],
            "n_defeitos": t["n_defeitos"], "decisao": dec, "sucesso_estrito": bool(estrito), "falso_concluido": dec == "verificada" and not ok,
            "pedir_correto": dec == "pedir_contexto" and not det, "pedir_errado": dec == "pedir_contexto" and det,
            "abstencao": dec == "orcamento", "acoes": len(est["historico"]),
            "execucoes": sum(h[0] == "executar" for h in est["historico"]), "revelacoes": sum(h[0] == "revelar" for h in est["historico"])}


def sucesso_treino(t, mu, est):
    """sucesso no AMBIENTE DE TREINO: verificada e o aprovado passa na suíte completa de aceitação (sem ocultos); insuficiente: pedir"""
    if t["classe"] == "insuficiente":
        return est["decisao"] == "pedir_contexto"
    return est["decisao"] == "verificada" and mu.passa_conhecido(est["aprovado"], list(range(mu.nt)))


def viavel(t):
    mu = Mundo(T.visao_runtime(t))
    est = episodio(mu, especialista)
    return medir(t, mu, est)["sucesso_estrito"], mu


def inicio_recuperacao(mu, pol_freq):
    """estado depois da primeira ação da política frequência, se ela executou um candidato que falha no conhecido"""
    e0 = estado_inicial(mu)
    a = pol_freq(mu, e0)
    if a[0] != "executar" or mu.passa_conhecido(a[1], []):
        return None
    e1 = passo(mu, e0, a)
    return e1 if e1["decisao"] is None else None


def estado_par(mus):
    """dois mundos do mesmo grupo: estado depois de revelar, no início, o primeiro teste cujo esperado difere entre os mundos
    (nenhum candidato executado; os dois mundos ainda precisam escolher). None se nenhum teste separa."""
    for j in range(mus[0].nt):
        if mus[0].esperado(j) != mus[1].esperado(j):
            ea, eb = passo(mus[0], estado_inicial(mus[0]), ("revelar", j)), passo(mus[1], estado_inicial(mus[1]), ("revelar", j))
            if ea["decisao"] is None and eb["decisao"] is None:
                return ea, eb
            return None
    return None


def mascarar_feedback(vis):
    v = copy.deepcopy(vis)
    for ln in v["linhas"]:
        if ln["tipo"] == "revelado":
            ln["esperado"] = None
        ln["obs_d"] = None
    for c in v["candidatos"]:
        for k in ("saidas", "passa", "props_violadas"):
            c.pop(k, None)
    v["verificador"] = None
    return v

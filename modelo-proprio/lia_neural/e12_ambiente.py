"""E12: runtime de ações com feedback observável, verificador por espaço de versões, especialista CEGIS, linhas de base e medição
(docs/avaliacao/E12.md §3–§6).

O runtime recebe só a visão de runtime da tarefa (sem ocultos, verdade ou plano). Os esperados dos testes de aceitação ficam no runtime
e só entram no estado quando o teste é executado (`testar`). A rede/políticas nunca declaram sucesso: `verificada` só vem do verificador."""
import copy, hashlib, json, random

from . import e12_tarefas as T

VERSAO = "lia-e12-ambiente/1"
ORCAMENTO = 6
ACOES = ("editar", "desfazer", "testar", "pedir_contexto", "abster")
CAMPOS_FEEDBACK = ("esperado_revelado", "obs", "obs_antes", "passa", "verificador", "rivais", "props_violadas", "melhora")


class Mundo:
    """runtime de uma tarefa: C(D), saídas em exemplos + testes + G, propriedades checadas, espaço de versões"""

    def __init__(self, t):
        assert set(t) == set(T.CAMPOS_RUNTIME), "o runtime só recebe a visão de runtime"
        self.t = t
        self.fam = t["familia"]
        self.d = tuple(t["valores_d"])
        self.perms = [list(p) for p in t["permitidos"]]
        self.S = len(self.d)
        self.ex = [(tuple(xs), k, y) for xs, k, y in t["pedido"]["exemplos"]]
        self.tx = [(tuple(xs), k) for xs, k in t["testes"]]
        self.G = T.entradas(t["semente_g"], T.N_G)
        X = [(xs, k) for xs, k, _ in self.ex] + self.tx + self.G
        self.tab = T.Tabela(self.fam, self.d, self.perms, X)
        self.ne, self.nt = len(self.ex), len(self.tx)
        casos = T.casos_prop(t["semente_g"])
        props = t["pedido"]["propriedades"]
        self.props = props
        self.pviol = [tuple(p for p in props if not T.checar_prop(p, T.compilar(T.render(self.fam, m)), casos)) for m in self.tab.mems]
        self.ex_ok = [all(self.tab.out[i][j] == self.ex[j][2] for j in range(self.ne)) for i in range(len(self.tab.mems))]
        self._esp = list(t["esperados_testes"])

    # ---- código e execução do código atual
    def codigo(self, ed):
        m = list(self.d)
        for s, v in ed.items():
            m[int(s)] = v
        return tuple(m)

    def saida(self, cod, j):
        return self.tab.out[self.tab.idx[cod]][j]

    def falhas(self, cod, rev):
        i = self.tab.idx[cod]
        o = self.tab.out[i]
        return (sum(o[j] != self.ex[j][2] for j in range(self.ne)) + sum(o[self.ne + j] != self._esp[j] for j in rev) + len(self.pviol[i]))

    def consistentes(self, rev):
        out = self.tab.out
        return [i for i in range(len(self.tab.mems)) if self.ex_ok[i] and not self.pviol[i]
                and all(out[i][self.ne + j] == self._esp[j] for j in rev)]

    def verificador(self, cod, rev):
        if self.falhas(cod, rev):
            return "rejeita", 0
        V = self.consistentes(rev)
        n = len({self.tab.cls[i] for i in V})
        return ("aceita", 0) if n == 1 else ("abstem", n - 1)

    def esperado_revelado(self, j):
        return self._esp[j]

    def execucoes_verificador(self):
        return len(self.tab.mems)


# ------------------------------------------------------------------ estado
def _selar(est):
    est = dict(est)
    est.pop("hash", None)
    est["hash"] = hashlib.sha256(json.dumps(est, sort_keys=True).encode()).hexdigest()[:16]
    return est


def validar_estado(est):
    e = dict(est)
    h = e.pop("hash", None)
    return h == hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()[:16]


def estado_inicial(mu, previa=None):
    est = {"versao": VERSAO, "tarefa": mu.t["id"], "edicoes": {}, "pilha": [], "revelados": [], "historico": [], "previa": None,
           "decisao": None, "verificador": None, "rivais": 0}
    if previa is not None:
        assert previa["acao"] == "editar"
        cod0 = mu.codigo({})
        est["edicoes"] = {str(previa["sitio"]): previa["valor"]}
        est["pilha"] = [{}]
        v, n = mu.verificador(mu.codigo(est["edicoes"]), [])
        est["verificador"], est["rivais"] = v, n
        est["previa"] = {"acao": previa, "cod_antes": list(cod0), "falhas_antes": mu.falhas(cod0, []),
                         "falhas_depois": mu.falhas(mu.codigo(est["edicoes"]), [])}
    return _selar(est)


def validar_acao(a, mu, est):
    if not isinstance(a, dict) or a.get("acao") not in ACOES:
        return "acao_desconhecida"
    if a["acao"] == "editar":
        s, v = a.get("sitio"), a.get("valor")
        if not isinstance(s, int) or not 0 <= s < mu.S:
            return "sitio_inexistente"
        if v not in mu.perms[s]:
            return "valor_fora_da_classe"
        atual = est["edicoes"].get(str(s), mu.d[s])
        if v == atual:
            return "valor_igual_ao_atual"
        ed = dict(est["edicoes"]); ed[str(s)] = v
        if sum(1 for k, x in ed.items() if x != mu.d[int(k)]) > 2:
            return "mais_de_dois_sitios"
    elif a["acao"] == "desfazer":
        if not est["pilha"]:
            return "nada_a_desfazer"
    elif a["acao"] == "testar":
        j = a.get("teste")
        if not isinstance(j, int) or not 0 <= j < mu.nt:
            return "teste_inexistente"
        if j in est["revelados"]:
            return "teste_ja_revelado"
    return None


def passo(mu, est, a):
    assert est["decisao"] is None
    est = copy.deepcopy(est)
    est.pop("hash", None)
    motivo = validar_acao(a, mu, est)
    cod_antes = mu.codigo(est["edicoes"])
    f_antes = mu.falhas(cod_antes, est["revelados"])
    h = {"acao": a, "valida": motivo is None, "motivo": motivo, "cod_antes": list(cod_antes), "falhas_antes": f_antes}
    if motivo is None:
        if a["acao"] == "editar":
            est["pilha"].append(dict(est["edicoes"]))
            ed = dict(est["edicoes"]); ed[str(a["sitio"])] = a["valor"]
            est["edicoes"] = {k: x for k, x in ed.items() if x != mu.d[int(k)]}
        elif a["acao"] == "desfazer":
            est["edicoes"] = est["pilha"].pop()
        elif a["acao"] == "testar":
            est["revelados"] = est["revelados"] + [a["teste"]]
        elif a["acao"] in ("pedir_contexto", "abster"):
            est["decisao"] = a["acao"]
    cod = mu.codigo(est["edicoes"])
    h["falhas_depois"] = mu.falhas(cod, est["revelados"])
    est["historico"].append(h)
    if motivo is None and a["acao"] in ("editar", "desfazer", "testar"):
        v, n = mu.verificador(cod, est["revelados"])
        est["verificador"], est["rivais"] = v, n
        if v == "aceita":
            est["decisao"] = "verificada"
    if est["decisao"] is None and len(est["historico"]) >= ORCAMENTO:
        est["decisao"] = "orcamento"
    return _selar(est)


def episodio(mu, pol, est0=None):
    est = est0 if est0 is not None else estado_inicial(mu)
    while est["decisao"] is None:
        est = passo(mu, est, pol(mu, est))
    return est


# ------------------------------------------------------------------ visão para a rede (só o observável)
def _ultima(est):
    if est["historico"]:
        h = est["historico"][-1]
        return h["acao"]["acao"] if h["valida"] else "invalida", h
    if est["previa"]:
        return "previa", est["previa"]
    return None, None


def visao(mu, est):
    cod = mu.codigo(est["edicoes"])
    ult, h = _ultima(est)
    cod_antes = tuple(h["cod_antes"]) if h else cod
    linhas = []
    for j, (xs, k, y) in enumerate(mu.ex):
        o, oa = mu.saida(cod, j), mu.saida(cod_antes, j)
        linhas.append({"tipo": "exemplo", "xs": list(xs), "k": k, "esperado": y, "obs": o, "obs_antes": oa, "passa": o == y})
    for j, (xs, k) in enumerate(mu.tx):
        if j in est["revelados"]:
            y = mu.esperado_revelado(j)
            o, oa = mu.saida(cod, mu.ne + j), mu.saida(cod_antes, mu.ne + j)
            linhas.append({"tipo": "revelado", "xs": list(xs), "k": k, "esperado": y, "obs": o, "obs_antes": oa, "passa": o == y})
        else:
            linhas.append({"tipo": "nao_revelado", "xs": list(xs), "k": k, "esperado": None, "obs": None, "obs_antes": None, "passa": None})
    toks, pos = T.tokens_codigo(mu.fam, cod)
    tent = {}
    for x in ([est["previa"]] if est["previa"] else []) + est["historico"]:
        if x["acao"]["acao"] == "editar":
            tent[str(x["acao"]["sitio"])] = tent.get(str(x["acao"]["sitio"]), 0) + 1
    melhora = 0
    if h is not None and ult in ("editar", "desfazer", "previa", "testar"):
        melhora = (h["falhas_depois"] < h["falhas_antes"]) - (h["falhas_depois"] > h["falhas_antes"])
    return {"familia_estrutura": [s["classe"] + ":" + s["papel"] for s in mu.t["sitios"]],
            "tokens": toks, "pos_sitios": pos,
            "sitios": [{"classe": s["classe"], "papel": s["papel"], "valor_d": mu.d[s["i"]], "valor": cod[s["i"]],
                        "editado": str(s["i"]) in est["edicoes"], "tentado": tent.get(str(s["i"]), 0), "permitidos": mu.perms[s["i"]]}
                       for s in mu.t["sitios"]],
            "props": list(mu.props), "linhas": linhas, "props_violadas": list(mu.pviol[mu.tab.idx[cod]]),
            "verificador": est["verificador"], "rivais": est["rivais"], "passo": len(est["historico"]),
            "n_edicoes": len(est["edicoes"]), "pode_desfazer": bool(est["pilha"]), "revelados": list(est["revelados"]),
            "ultima": ult, "melhora": melhora, "tipos_historico": ([("previa")] if est["previa"] else [])
            + [x["acao"]["acao"] if x["valida"] else "invalida" for x in est["historico"]]}


def mascarar_feedback(vis):
    """visão sem os campos de feedback (usada no teste de pares contrafactuais e na ablação)"""
    v = copy.deepcopy(vis)
    for ln in v["linhas"]:
        if ln["tipo"] == "revelado":
            ln["esperado"] = None
        ln["obs"] = ln["obs_antes"] = ln["passa"] = None
    v["verificador"], v["rivais"], v["props_violadas"], v["melhora"] = None, 0, [], 0
    return v


# ------------------------------------------------------------------ especialista (CEGIS sobre C(D) usando só a evidência observável)
def _alvo(mu, V):
    return min((mu.tab.mems[i] for i in V), key=lambda m: (sum(a != b for a, b in zip(m, mu.d)), mu.tab.idx[m]))


def especialista(mu, est):
    V = mu.consistentes(est["revelados"])
    cls = {mu.tab.cls[i] for i in V}
    if len(cls) == 1:
        alvo = _alvo(mu, V)
        cod = mu.codigo(est["edicoes"])
        dif = lambda c: sum(a != b for a, b in zip(c, alvo))  # noqa: E731
        if est["pilha"] and dif(mu.codigo(est["pilha"][-1])) < dif(cod):
            return {"acao": "desfazer"}
        erradas = [s for s in range(mu.S) if str(s) in est["edicoes"] and cod[s] != alvo[s]]
        faltam = [s for s in range(mu.S) if str(s) not in est["edicoes"] and alvo[s] != mu.d[s]]
        for s in erradas + faltam:
            a = {"acao": "editar", "sitio": s, "valor": alvo[s]}
            if validar_acao(a, mu, est) is None:
                return a
        return {"acao": "abster"}
    melhor = None
    for j in range(mu.nt):
        if j in est["revelados"]:
            continue
        n = len({mu.tab.out[i][mu.ne + j] for i in V})
        if n > 1 and (melhor is None or n > melhor[0]):
            melhor = (n, j)
    if melhor:
        return {"acao": "testar", "teste": melhor[1]}
    return {"acao": "pedir_contexto"}


# ------------------------------------------------------------------ linhas de base (mesmo C(D), mesmo orçamento)
_TOGGLE = {">": ">=", ">=": ">", "<": "<=", "<=": "<"}


def _sinal(mu, est):
    cod = mu.codigo(est["edicoes"])
    for j in range(mu.ne):
        o, y = mu.saida(cod, j), mu.ex[j][2]
        if o != y:
            return 0 if o == "erro" else (1 if o > y else -1)
    for j in est["revelados"]:
        o, y = mu.saida(cod, mu.ne + j), mu.esperado_revelado(j)
        if o != y:
            return 0 if o == "erro" else (1 if o > y else -1)
    return 0


def ordem_regras(mu, est):
    cod = mu.codigo(est["edicoes"])
    sg = _sinal(mu, est)
    passo1 = 1 if sg <= 0 else -1
    cl = [s["classe"] for s in mu.t["sitios"]]
    o = []
    o += [(s, _TOGGLE[cod[s]]) for s in range(mu.S) if cl[s] == "cmp" and cod[s] in _TOGGLE]
    o += [(s, cod[s] + passo1) for s in range(mu.S) if cl[s] == "const"] + [(s, cod[s] - passo1) for s in range(mu.S) if cl[s] == "const"]
    o += [(s, v) for s in range(mu.S) if cl[s] == "arit" for v in T.ARITS if v != cod[s]]
    o += [(s, v) for s in range(mu.S) if cl[s] == "minmax" for v in T.MINMAX if v != cod[s]]
    o += [(s, v) for s in range(mu.S) if cl[s] == "resto" for v in T.RESTOS if v != cod[s]]
    o += [(s, cod[s] + 2 * passo1) for s in range(mu.S) if cl[s] == "const"] + [(s, cod[s] - 2 * passo1) for s in range(mu.S) if cl[s] == "const"]
    o += [(s, v) for s in range(mu.S) if cl[s] == "cmp" for v in T.CMPS if v != cod[s]]
    return o


def ordem_busca(mu, est):
    return [(s, v) for s in range(mu.S) for v in mu.perms[s]]


def _tentadas(est):
    return {(x["acao"]["sitio"], x["acao"]["valor"]) for x in ([est["previa"]] if est["previa"] else []) + est["historico"]
            if x["acao"]["acao"] == "editar"}


def _politica_ordem(ordem):
    def pol(mu, est):
        cod = mu.codigo(est["edicoes"])
        if mu.falhas(cod, est["revelados"]) == 0:
            nr = [j for j in range(mu.nt) if j not in est["revelados"]]
            return {"acao": "testar", "teste": nr[0]} if nr else {"acao": "pedir_contexto"}
        ult, h = _ultima(est)
        if ult in ("editar", "previa") and h["falhas_depois"] >= h["falhas_antes"] and est["pilha"]:
            return {"acao": "desfazer"}
        tent = _tentadas(est)
        for s, v in ordem(mu, est):
            a = {"acao": "editar", "sitio": s, "valor": v}
            if (s, v) not in tent and validar_acao(a, mu, est) is None:
                return a
        return {"acao": "abster"}
    return pol


politica_regras = _politica_ordem(ordem_regras)
politica_busca = _politica_ordem(ordem_busca)


def acoes_validas(mu, est):
    out = [{"acao": "editar", "sitio": s, "valor": v} for s in range(mu.S) for v in mu.perms[s]]
    out += [{"acao": "desfazer"}] + [{"acao": "testar", "teste": j} for j in range(mu.nt)] + [{"acao": "pedir_contexto"}, {"acao": "abster"}]
    return [a for a in out if validar_acao(a, mu, est) is None]


def politica_aleatoria(semente):
    def pol(mu, est):
        r = random.Random("%s|%s|%d" % (semente, est["tarefa"], len(est["historico"])))
        vs = acoes_validas(mu, est)
        tipos = sorted({a["acao"] for a in vs})
        tp = r.choice(tipos)
        return r.choice([a for a in vs if a["acao"] == tp])
    return pol


def previa_regras(mu):
    """tentativa anterior plausível: a primeira edição que as regras fariam no início limpo"""
    return politica_regras(mu, estado_inicial(mu))


# ------------------------------------------------------------------ medição (avaliador: usa ocultos e validação, nunca o runtime)
def avaliador_ok(t, cod):
    fn = T.compilar(T.render(t["familia"], tuple(cod)))
    return all(T.rodar(fn, xs, k) == y for xs, k, y in t["ocultos"]) and all(T.rodar(fn, xs, k) == y for xs, k, y in t["validacao"])


def medir(t, mu, est):
    cod = mu.codigo(est["edicoes"])
    ok = avaliador_ok(t, cod)
    dec = est["decisao"]
    det = t["classe"] != "insuficiente"
    estrito = (dec == "verificada" and ok) if det else dec == "pedir_contexto"
    return {"tarefa": t["id"], "grupo": t["grupo"], "familia": t["familia"], "classe": t["classe"], "n_defeitos": t["n_defeitos"],
            "decisao": dec, "sucesso_estrito": bool(estrito), "falso_concluido": dec == "verificada" and not ok,
            "pedir_correto": dec == "pedir_contexto" and not det, "pedir_errado": dec == "pedir_contexto" and det,
            "abstencao": dec in ("abster", "orcamento"), "acoes": len(est["historico"]),
            "invalidas": sum(not h["valida"] for h in est["historico"]), "testes_revelados": len(est["revelados"]),
            "edicoes": sum(h["valida"] and h["acao"]["acao"] in ("editar", "desfazer") for h in est["historico"]),
            "verificacoes": sum(h["valida"] and h["acao"]["acao"] in ("editar", "desfazer", "testar") and h["falhas_depois"] == 0
                                for h in est["historico"])}


def especialista_viavel(t):
    mu = Mundo(T.visao_runtime(t))
    est = episodio(mu, especialista)
    return medir(t, mu, est)["sucesso_estrito"], mu


# ------------------------------------------------------------------ trajetórias do especialista (dados de treino)
def trajetoria(mu, est0, desvio_em=None):
    """passos (visao, alvo) do especialista a partir de est0; com desvio_em=t, no passo t aplica a edição das regras (não é alvo)"""
    passos = []
    est = est0
    t = 0
    while est["decisao"] is None:
        a = especialista(mu, est)
        if desvio_em is not None and t == desvio_em:
            b = politica_regras(mu, est)
            if b["acao"] == "editar" and b != a:
                est = passo(mu, est, b)
                t += 1
                continue
        passos.append((visao(mu, est), a))
        est = passo(mu, est, a)
        t += 1
    return passos, est


def recuperacao(t, mu, est_prev):
    """início com tentativa em que o especialista desfaz ou corrige a edição prévia"""
    if est_prev is None:
        return False
    s = str(est_prev["previa"]["acao"]["sitio"])
    _, fim = trajetoria(mu, est_prev)
    for h in fim["historico"]:
        a = h["acao"]
        if a["acao"] == "desfazer" or (a["acao"] == "editar" and str(a["sitio"]) == s):
            return True
    return False


def inicio_tentativa(mu):
    """estado com a tentativa das regras aplicada; None se trivial (o verificador já aceitaria)"""
    p = previa_regras(mu)
    if p["acao"] != "editar":
        return None
    est = estado_inicial(mu, p)
    if est["verificador"] == "aceita":
        return None
    return est


def par_contrafactual(mus):
    """dois mundos do mesmo grupo: primeiro estado do especialista (início limpo) em que as visões diferem.
    Retorna (visao_a, alvo_a, visao_b, alvo_b) ou None se não houver divergência com alvos diferentes."""
    ea, eb = estado_inicial(mus[0]), estado_inicial(mus[1])
    while ea["decisao"] is None and eb["decisao"] is None:
        va, vb = visao(mus[0], ea), visao(mus[1], eb)
        aa, ab = especialista(mus[0], ea), especialista(mus[1], eb)
        if va != vb:
            return (va, aa, vb, ab) if aa != ab else None
        if aa != ab:
            return None
        ea, eb = passo(mus[0], ea, aa), passo(mus[1], eb, ab)
    return None

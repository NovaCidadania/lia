"""E14 §4–§5: runtime de edição. Estado = conjunto S de edições sobre D (S ∈ N(D)); movimentos aplicar/substituir/remover; cada
programa novo custa 1 execução do contrato; o runtime conclui `verificada` quando o programa atual passa em todo o contrato.

A tabela do contrato sobre N(D) é calculada no início (cache de execução real); a política só vê o resultado dos programas que já
executou. Rótulos de treino (distância até um conjunto que passa no contrato) usam só o contrato das tarefas de treino."""
import collections, copy, json, random, time

from . import e14_familias as F, e14_ir as IR, e14_pedido as PD, e14_tarefas as T

VERSAO = "lia-e14-ambiente/1"
ORC_EXEC, ORC_MOV = 12, 24


class Mundo:
    def __init__(self, t, contrato=None, tabela=None):
        assert set(t) == set(T.CAMPOS_RUNTIME), "o runtime só recebe a visão de runtime"
        self.t = t
        self.L = t["linguagem"]
        self.fn_d = t["fn_d"]
        self.params = t["params"]
        self.contrato = contrato if contrato is not None else t["contrato"]
        self.ex = [(list(a), y) for a, y in self.contrato["exemplos"]]
        self.props = list(self.contrato["props"])
        self.ne = len(self.ex)
        self.casos, self.XS = T.sondas(t["semente_sondas"], self.params, t["estrutura"])
        self.eds, self.S = T.vizinhanca(self.fn_d)
        self.E = len(self.eds)
        self.idx = {s: k for k, s in enumerate(self.S)}
        self.cam = [tuple(e["caminho"]) for e in self.eds]
        if tabela is None:
            fns = [IR.aplicar(self.fn_d, [self.eds[i] for i in s]) for s in self.S]
            X = [a for a, _ in self.ex] + self.XS
            out = IR.executar(fns, self.L, X)
            tabela = []
            for o in out:
                pr = T.checar_props(o[self.ne:], self.XS, self.casos, self.props, self.params) if self.props else {}
                tabela.append([o[:self.ne], [bool(pr[p]) for p in self.props]])
        self.tab = tabela
        self.nchecks = self.ne + len(self.props)
        self.ok_ex = [[o == y for o, (_, y) in zip(r[0], self.ex)] for r in self.tab]
        self.checks = [sum(oe) + sum(r[1]) for oe, r in zip(self.ok_ex, self.tab)]
        self.passa = [c == self.nchecks for c in self.checks]
        self.passam = [k for k in range(len(self.S)) if self.passa[k]]

    # ---------------- movimentos: índice a < E → aplicar/substituir edição a; a ≥ E → remover edição a−E
    def mover(self, S, a):
        S = set(S)
        if a < self.E:
            if a in S:
                return None
            c = self.cam[a]
            mesmo = [s for s in S if self.cam[s] == c]
            if any(IR.sobrepoe(self.cam[s], c) and self.cam[s] != c for s in S):
                return None
            for s in mesmo:
                S.discard(s)
            S.add(a)
        else:
            s = a - self.E
            if s not in S:
                return None
            S.discard(s)
        S = tuple(sorted(S))
        return S if S in self.idx else None

    def validos(self, S):
        return [a for a in range(2 * self.E) if self.mover(S, a) is not None]

    # ---------------- distância (rótulos por execução; só contrato)
    def _dist_par(self, S, T_):
        a, b = set(S) - set(T_), set(T_) - set(S)
        troca = 0
        usados = set()
        for s in a:
            for t in b:
                if t not in usados and self.cam[s] == self.cam[t]:
                    troca += 1; usados.add(t); break
        return len(a) + len(b) - troca

    def dist(self, S):
        if not self.passam:
            return 99
        return min(self._dist_par(S, self.S[k]) for k in self.passam)


# ------------------------------------------------------------------ estado
def estado_inicial(mu, S=(), exec_extra=()):
    ex = [0] + [mu.idx[tuple(sorted(s))] for s in exec_extra]
    k = mu.idx[tuple(S)]
    est = {"S": list(S), "exec": sorted(set(ex + [k])), "execucoes": 0, "movimentos": 0, "historico": [], "tentados": {}, "base": None,
           "decisao": None, "melhor": max(mu.checks[x] for x in set(ex + [k]))}
    if mu.passa[k]:
        est["decisao"] = "verificada"
    return est


def passo(mu, est, a):
    assert est["decisao"] is None
    S2 = mu.mover(tuple(est["S"]), a)
    assert S2 is not None, "movimento inválido"
    est = copy.deepcopy(est)
    k = mu.idx[S2]
    if k not in est["exec"]:
        est["exec"].append(k); est["execucoes"] += 1
    est["historico"].append([a, k])
    est["movimentos"] += 1
    est["S"] = list(S2)
    est["melhor"] = max(est["melhor"], mu.checks[k])
    if mu.passa[k]:
        est["decisao"] = "verificada"
    elif est["execucoes"] >= ORC_EXEC or est["movimentos"] >= ORC_MOV:
        est["decisao"] = "orcamento"
    return est


def episodio(mu, pol, est0=None):
    est = est0 if est0 is not None else estado_inicial(mu)
    while est["decisao"] is None:
        a = pol(mu, est)
        if a is None:
            est = dict(est); est["decisao"] = "orcamento"; break
        est = passo(mu, est, a)
    return est


# ------------------------------------------------------------------ controlador de subida (hill)
def hill(ordenar):
    """política hill: a partir da base, tenta o próximo movimento não tentado na ordem; mantém se melhora (ou empata sendo remoção);
    senão volta para a base (sem custo de execução)."""
    def pol(mu, est):
        base = est.get("base")
        S = tuple(est["S"])
        if base is not None and tuple(base) != S:
            kb, k = mu.idx[tuple(base)], mu.idx[S]
            ult = est["historico"][-1][0]
            melhora = mu.checks[k] > mu.checks[kb] or (mu.checks[k] == mu.checks[kb] and ult >= mu.E)
            if not melhora:
                # volta à base
                for a in mu.validos(S):
                    if mu.mover(S, a) == tuple(base):
                        est["base"] = None
                        return a
        est["base"] = list(S)
        tent = est["tentados"].setdefault(json.dumps(list(S)), [])
        vs = [a for a in mu.validos(S) if a not in tent]
        if not vs:
            return None
        a = ordenar(mu, est, vs)[0]
        tent.append(a)
        est["base"] = list(S)
        return a
    return pol


def _ordem_padrao(mu, est, vs):
    return sorted(vs, key=lambda a: (0 if a >= mu.E else 1, a))


politica_ordem = hill(_ordem_padrao)


def tipo_edicao(e):
    return "%s|%s" % (e["classe"], e["rotulo"] if e["classe"] in ("cmp", "arit", "const", "pm1", "log") else "-")


def politica_frequencia(freq):
    def ordenar(mu, est, vs):
        def ch(a):
            if a >= mu.E:
                return (0, 0, a)
            return (1, -freq.get(tipo_edicao(mu.eds[a]), 0), a)
        return sorted(vs, key=ch)
    return hill(ordenar)


_TOGGLE = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}


def _sinal_erro(mu, est):
    k = mu.idx[tuple(est["S"])]
    for (o, (_, y)) in zip(mu.tab[k][0], mu.ex):
        if o != y and isinstance(o, int) and isinstance(y, int) and not isinstance(o, bool):
            return 1 if o < y else -1
    return 0


def _rank_regra(mu, est, a):
    if a >= mu.E:
        return 0
    e = mu.eds[a]
    orig = IR.obter(mu.fn_d, e["caminho"])
    cl = e["classe"]
    if cl == "cmp" and _TOGGLE.get(orig[1]) == e["novo"][1]:
        return 1
    if cl == "const":
        s = _sinal_erro(mu, est)
        return 2 if (s == 0 or e["rotulo"] == ("%+d" % s)) else 4
    if cl == "pm1":
        return 3
    if cl == "nao":
        return 5
    if cl in ("arit", "minmax", "log", "bool"):
        return 6
    if cl == "var":
        return 7
    if cl == "cmp":
        return 8
    return 9


politica_regras = hill(lambda mu, est, vs: sorted(vs, key=lambda a: (_rank_regra(mu, est, a), a)))


def politica_aleatoria(semente):
    def pol(mu, est):
        r = random.Random("%s|%s|%d" % (semente, mu.t["id"], est["movimentos"]))
        vs = mu.validos(tuple(est["S"]))
        return r.choice(vs) if vs else None
    return pol


def custo_exaustivo(mu, S0=()):
    """teto: executa N(D) em ordem (simples, depois pares) até o primeiro que passa; devolve (sucesso, execuções, k)"""
    for n, k in enumerate(range(1, len(mu.S))):
        if mu.passa[k]:
            return True, n + 1, k
    return False, len(mu.S) - 1, None


# ------------------------------------------------------------------ rótulos por execução e especialista
def positivos(mu, est):
    S = tuple(est["S"])
    d0 = mu.dist(S)
    out = []
    for a in mu.validos(S):
        if mu.dist(mu.mover(S, a)) == d0 - 1:
            out.append(a)
    return out


def especialista(mu, est):
    ps = positivos(mu, est)
    if not ps:
        vs = mu.validos(tuple(est["S"]))
        return vs[0] if vs else None
    rem = [a for a in ps if a >= mu.E]
    return min(rem) if rem else min(ps)


# ------------------------------------------------------------------ inícios de recuperação
def inicio_recuperacao(mu, freq_pol):
    e0 = estado_inicial(mu)
    if e0["decisao"]:
        return None
    a = freq_pol(mu, copy.deepcopy(e0))
    if a is None or a >= mu.E:
        return None
    S1 = mu.mover((), a)
    k = mu.idx[S1]
    if mu.passa[k] or mu.checks[k] > mu.checks[0]:
        return None
    return estado_inicial(mu, S=S1)


# ------------------------------------------------------------------ medição (avaliador; ocultos e validação nunca entram no runtime)
def programa_final(mu, est):
    return IR.aplicar(mu.fn_d, [mu.eds[i] for i in est["S"]])


def avaliador_ok(t, mu, est):
    fn = programa_final(mu, est)
    X = [a for a, _ in t["ocultos"]] + [a for a, _ in t["validacao"]]
    ys = [y for _, y in t["ocultos"]] + [y for _, y in t["validacao"]]
    return IR.executar([fn], mu.L, X)[0] == ys


def medir(t, mu, est, avaliar=True):
    dec = est["decisao"]
    ok = avaliador_ok(t, mu, est) if (avaliar and dec == "verificada") else False
    return {"tarefa": t["id"], "particao": t["particao"], "estrutura": t["estrutura"], "subfamilia": t["subfamilia"], "linguagem": t["linguagem"],
            "n_defeitos": t["n_defeitos"], "decisao": dec, "sucesso_estrito": dec == "verificada" and ok, "falso_concluido": dec == "verificada" and not ok,
            "execucoes": est["execucoes"], "movimentos": est["movimentos"], "S_final": list(est["S"])}


def sucesso_treino(mu, est):
    return est["decisao"] == "verificada"

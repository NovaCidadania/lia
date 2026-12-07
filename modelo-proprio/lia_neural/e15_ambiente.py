"""E15 §5: runtime de reparo (o mesmo para todos os sistemas) e linhas de base.

Cada passo: o sistema escolhe um candidato ainda não tentado; o runtime "executa" (consulta a tabela visível; 1 execução) e conclui
"verificada" só se todos os testes visíveis passam. Orçamento de 10 execuções. Sem ação de abstenção."""
import random

from .e15_lexer import CLASSES

ORCAMENTO = 10
_PROIBIDOS = ("correcao", "oculto", "original", "mutacao", "original_sha")


class Mundo:
    def __init__(self, tv):
        for k in _PROIBIDOS:
            assert k not in tv, "o runtime não recebe rótulos do avaliador (%s)" % k
        self.t = tv
        self.cands = tv["candidatos"]
        self.chaves = [c["chave"] for c in self.cands]
        self.tab = tv["tabela"]
        self.n_vis = len(tv["d_res"]["vis"])
        self.falhas_d = sum(not v for v in tv["d_res"]["vis"])

    def resultado(self, k):
        return self.tab[k]


def estado_inicial(mu):
    return {"tentados": [], "hist": [], "execucoes": 0, "decisao": None, "final": None}


def passo(mu, est, k):
    assert est["decisao"] is None and k not in est["tentados"] and k in mu.tab
    r = mu.resultado(k)
    est = {"tentados": est["tentados"] + [k], "hist": est["hist"] + [(k, r)], "execucoes": est["execucoes"] + 1, "decisao": None, "final": None}
    if r["compila"] and all(r["vis"]):
        est["decisao"] = "verificada"; est["final"] = k
    elif est["execucoes"] >= ORCAMENTO or len(est["tentados"]) == len(mu.chaves):
        est["decisao"] = "orcamento"
    return est


def livres(mu, est):
    return [k for k in mu.chaves if k not in est["tentados"]]


def episodio(mu, politica, est=None):
    est = est or estado_inicial(mu)
    if mu.n_vis == 0:  # contrato vazio: o runtime não conclui (§4.4)
        return dict(est, decisao="sem_contrato")
    while est["decisao"] is None:
        est = passo(mu, est, politica(mu, est))
    return est


def inicio_recuperacao(mu):
    """tentativa errada fixa, igual para todos os sistemas: o 1º candidato da busca textual que não conclui (já executado)"""
    for c in sorted(mu.cands, key=lambda c: (c["pos"], c["novo"])):
        r = mu.resultado(c["chave"])
        if not (r["compila"] and all(r["vis"])):
            return passo(mu, estado_inicial(mu), c["chave"])
    return None


# ------------------------------------------------------------------ linhas de base
def politica_aleatoria(semente):
    r = random.Random(semente)
    return lambda mu, est: r.choice(livres(mu, est))


def _ordem(chave_fn):
    def pol(mu, est):
        lv = set(livres(mu, est))
        return min((c for c in mu.cands if c["chave"] in lv), key=chave_fn)["chave"]
    return pol


ORDEM_REGRAS = ("rel", "num", "eq", "log", "arit", "bool", "minmax")
politica_regras = _ordem(lambda c: (ORDEM_REGRAS.index(c["classe"]), c["pos"], c["novo"]))
politica_busca = _ordem(lambda c: (c["pos"], c["novo"]))


def politica_frequencia(freq):
    ordem = sorted(CLASSES, key=lambda k: -freq.get(k, 0))
    return _ordem(lambda c: (ordem.index(c["classe"]), c["pos"], c["novo"]))


def custo_exaustivo(mu):
    """execuções da busca textual sem orçamento até concluir (teto com custo desigual)"""
    for i, c in enumerate(sorted(mu.cands, key=lambda c: (c["pos"], c["novo"]))):
        r = mu.resultado(c["chave"])
        if r["compila"] and all(r["vis"]):
            return i + 1, c["chave"]
    return len(mu.cands), None


# ------------------------------------------------------------------ avaliação (usa rótulos do avaliador)
def medir(t, est, inicio="limpo"):
    conc = est["decisao"] == "verificada"
    ok_oc = conc and t["oculto"].get(est["final"]) is True
    passo_conc = est["execucoes"] if conc else None
    return {"tarefa": t["id"], "fonte": t["fonte"], "cluster": t["cluster"], "particao": t["particao"], "linguagem": t["linguagem"],
            "inicio": inicio, "decisao": est["decisao"], "execucoes": est["execucoes"], "passo_conclusao": passo_conc,
            "sucesso_estrito": bool(ok_oc and est["final"] == t["correcao"]), "sucesso_plausivel": bool(ok_oc),
            "falso_concluido": bool(conc and not ok_oc), "final": est["final"], "n_candidatos": len(t["candidatos"]),
            "abstencao": est["decisao"] == "sem_contrato"}

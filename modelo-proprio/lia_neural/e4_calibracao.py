"""E4: limiar de abstenção ajustado SÓ na calibração (cal) e aplicado sem mudança em teste / teste_novo / cego.
Entrada: o JSON do `e4-avaliar` (resultados por tarefa). Uma tarefa "concluída" pelo runtime só é ACEITA se o escore ≥ τ.
Escore = (confiança do grupo, log-prob médio) em ordem lexicográfica. Critério de E2: maior cobertura cujo limite inferior de Wilson
da precisão dos aceitos é ≥ 95% com ≥ 20 aceitos; se nenhum τ atinge, a política é ABSTER SEMPRE (τ = +inf). Não force o resultado."""
import math

from .e4_avaliacao import _wilson

ALVO, MIN_ACEITOS = 95.0, 20


def escore(r):
    return (r.get("confianca", 0.0), r.get("lp", -math.inf)) if r["decisao"] == "concluido" else None


def aceitos(rs, tau):
    return [r for r in rs if escore(r) is not None and tau is not None and escore(r) >= tau]


def calibrar(rs):
    """-> (τ ou None = abster sempre, tabela da curva risco-cobertura na cal)"""
    cands = sorted({escore(r) for r in rs if escore(r) is not None}, reverse=True)
    curva, melhor = [], None
    for tau in cands:
        a = aceitos(rs, tau); k = sum(r["resolvido"] for r in a)
        lb = _wilson(k, len(a))[0]
        curva.append({"tau": list(tau), "aceitos": len(a), "corretos": k, "cobertura": round(len(a) / len(rs), 4), "wilson_inf": lb})
        if len(a) >= MIN_ACEITOS and lb >= ALVO:
            melhor = tau          # cands em ordem decrescente: o último que passa é o de maior cobertura
    return melhor, curva


def aplicar(rs, tau):
    a = aceitos(rs, tau); k = sum(r["resolvido"] for r in a)
    ns = [r for r in rs if r["tipo"] == "nao_sei"]
    return {"n": len(rs), "aceitos": len(a), "corretos_aceitos": k, "falsos_concluido_aceitos": len(a) - k,
            "cobertura": round(len(a) / max(1, len(rs)), 4), "precisao": round(k / len(a), 4) if a else None, "wilson95": _wilson(k, len(a)),
            "abstencao_correta_fora_do_escopo": "%d/%d" % (sum(1 for r in ns if r not in a), len(ns))}


def relatorio(rel, cal="cal", alvos=("teste", "teste_novo", "cego")):
    out = {}
    for nome, s in rel["sistemas"].items():
        ps = s["particoes"]
        if cal not in ps:
            continue
        tau, curva = calibrar(ps[cal]["resultados"])
        out[nome] = {"tau": list(tau) if tau else None, "politica": "aceita se escore ≥ τ" if tau else "abster sempre (nenhum τ atinge Wilson ≥ 95% com ≥ 20 aceitos na cal)",
                     "curva_cal": curva, "cal": aplicar(ps[cal]["resultados"], tau),
                     **{p: aplicar(ps[p]["resultados"], tau) for p in alvos if p in ps}}
    return out

"""E20: busca composicional sobre esboços — fluxo de candidatos SEM consultar a referência.

  * contrato: SEMPRE o do parser+binder sobre o pedido (o "ouro" do E18 é renderizado a partir da AST da referência e
    seria vazamento formal; nas partições geradas do E18 os dois coincidiram em 100 %).
  * fluxo comum (para todos os ordenadores): cada um dos 24 esboços é preenchido pelo gerador E18 congelado com o esboço
    IMPOSTO (tokens estruturais forçados; nos buracos o modelo escolhe a expressão, restrito pelo autômato de tipos);
    k preenchimentos por esboço (1 guloso + k-1 amostrados). A referência nunca é lida.
  * C0 (sem modelo): esboços em ordem de tamanho × buracos enumerados por aprofundamento iterativo do total de tokens nos
    buracos, folhas restritas ao contrato (parâmetros, locais em escopo, X1, constantes citadas no texto ligado, C0 e C1).
  * busca: executa os candidatos nos exemplos VISÍVEIS na ordem do ordenador, aceita o 1º aprovado; sucesso = aceito E
    equivalente à referência em 300 entradas novas com semente própria da avaliação (verificação que nenhum sistema vê).
"""
import copy, hashlib, random, re, time

import torch

from . import e17_dsl as D
from . import e17_modelo as M17
from . import e18_contrato as K
from . import e18_modelo as M
from . import e18_tarefas as T
from . import e20_tarefas as E

VERSAO = "lia-e20-busca/1"
_ESTRUT = set(D.STMTS) | {"{", "}", "ELSE", "IN_"}


def sig_de(t):
    return (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])


def _semente(*xs):
    return int(hashlib.sha256("|".join(map(str, xs)).encode()).hexdigest()[:12], 16)


# ------------------------------------------------------------------ preenchimento com esboço imposto (gerador E18)
@torch.no_grad()
def preencher(modelo, t, ids, sk, k=6, temperatura=1.0, gerador=None):
    sig = sig_de(t)
    auts = [D.Automato(*sig) for _ in range(k)]
    seqs = [[] for _ in range(k)]
    est = [{"j": 0, "need": 0, "ok": True} for _ in range(k)]
    kv1, lg1 = M._prefixo(modelo, ids)
    kvs = [(a.expand(k, -1, -1, -1).contiguous(), b.expand(k, -1, -1, -1).contiguous()) for a, b in kv1]
    lg = lg1.expand(k, -1)
    pos = len(ids)
    while True:
        prox = []
        for b, a in enumerate(auts):
            e = est[b]
            if not e["ok"] or a.terminado:
                prox.append(M.dsl("}")); continue
            perm = a.permitidos()
            if e["need"] == 0 and e["j"] < len(sk) and not sk[e["j"]].startswith("<"):
                tok = sk[e["j"]]
                if tok not in perm:
                    e["ok"] = False; prox.append(M.dsl("}")); continue
                e["j"] += 1
            else:
                if e["need"] == 0:
                    if e["j"] >= len(sk):
                        e["ok"] = False; prox.append(M.dsl("}")); continue
                    e["need"] = 1
                cand = [p for p in perm if p not in _ESTRUT]
                if not cand:
                    e["ok"] = False; prox.append(M.dsl("}")); continue
                idx = torch.tensor([D.IDX[p] for p in cand])
                l = torch.log_softmax(lg[b, idx], -1)
                if b == 0 or temperatura <= 0:
                    jj = int(l.argmax())
                else:
                    jj = int(torch.multinomial(torch.softmax(l / temperatura, -1), 1, generator=gerador))
                tok = cand[jj]
                e["need"] += (len(D.OPS[tok][1]) - 1) if tok in D.OPS else -1
                if e["need"] == 0:
                    e["j"] += 1
            a.consumir(tok); seqs[b].append(tok); prox.append(M.dsl(tok))
            if len(ids) + len(seqs[b]) >= M.CTX - 1 and not a.terminado:
                e["ok"] = False
        if all((not e["ok"]) or a.terminado for e, a in zip(est, auts)):
            break
        lg, kvs = M._passo(modelo, kvs, torch.tensor(prox), pos)
        pos += 1
    return [s for s, e, a in zip(seqs, est, auts) if e["ok"] and a.terminado and e["j"] == len(sk)]


def fluxo(modelo, t, k=6):
    """-> lista de candidatos {"tokens", "esboco"} (sem duplicatas), na ordem dos esboços; a referência NÃO é consultada"""
    c = K.contrato_de(t, "parser")
    ids = M.codificar(c, t, None)
    out, vistos = [], set()
    for chave, sk in E.ESBOCOS.items():
        g = torch.Generator().manual_seed(_semente("fluxo", t["id"], chave))
        for s in preencher(modelo, t, ids, sk, k, 1.0, g):
            if tuple(s) not in vistos:
                vistos.add(tuple(s)); out.append({"tokens": s, "esboco": [chave[0], list(chave[1])]})
    return out


def posicoes_buracos(sk, toks):
    """índices dos tokens que estão dentro de buracos do esboço"""
    pos, i = [], 0
    for s in sk:
        if s.startswith("<"):
            need = 1
            while need:
                t = toks[i]; pos.append(i); i += 1
                need += (len(D.OPS[t][1]) - 1) if t in D.OPS else -1
        else:
            i += 1
    return pos


@torch.no_grad()
def logprobs_tokens(modelo, t, cands, sem_exemplos=False, sem_pedido=False):
    """logprob restrita por token (teacher forcing, mesma distribuição da decodificação) -> [[lp_por_token]]"""
    c = K.contrato_de(t, "parser")
    ids = M.codificar(c, t, None, sem_pedido, sem_exemplos)
    sig = sig_de(t)
    P = len(ids)
    out = []
    for ini in range(0, len(cands), 48):
        bloco = cands[ini:ini + 48]
        x, y, peso, pf, pad = M17.lote([(ids, cc["tokens"]) for cc in bloco])
        lg = modelo(x, pf, pad)
        for b, cand in enumerate(bloco):
            a = D.Automato(*sig)
            lps = []
            for j, tok in enumerate(cand["tokens"]):
                perm = a.permitidos()
                idx = torch.tensor([D.IDX[p] for p in perm])
                l = torch.log_softmax(lg[b, P - 1 + j, idx], -1)
                lps.append(float(l[perm.index(tok)]))
                a.consumir(tok)
            out.append(lps)
    return out


# ------------------------------------------------------------------ C0: enumeração sem modelo
def folhas_contrato(t):
    c = K.contrato_de(t, "parser")
    consts = set(re.findall(r"\bC(\d+)\b", c["texto_ligado"])) | {"0", "1"}
    return {"C" + x for x in consts}


def enumerar_c0(t, limite=2000, tempo=60.0, max_extra=8):
    """gerador de programas completos e válidos (sem a referência): esboços por tamanho; dentro de cada orçamento de tokens
    nos buracos (aprofundamento iterativo), DFS com folhas antes de operadores. Folhas: as permitidas pelo autômato que sejam
    variáveis (parâmetros/locais/X1) ou constantes citadas no contrato (+C0, C1), EMPTYL/EMPTYD, TRUE/FALSE."""
    sig = sig_de(t)
    consts = folhas_contrato(t)
    t0 = time.time()
    esb = sorted(E.ESBOCOS.items(), key=lambda kv: (len(kv[1]), kv[0]))
    n = 0
    vistos = set()

    def ok_folha(p):
        return p in D.VARS or p in consts or p in ("EMPTYL", "EMPTYD", "TRUE", "FALSE")

    for extra in range(0, max_extra + 1):
        for chave, sk in esb:
            nb = sum(1 for s in sk if s.startswith("<"))
            orc = nb + extra

            def dfs(a, j, need, usados, seq):
                nonlocal n
                if time.time() - t0 > tempo or n >= limite:
                    return
                if need == 0 and j == len(sk):
                    if a.terminado and usados == orc:
                        if tuple(seq) not in vistos:
                            vistos.add(tuple(seq)); n += 1
                            yield list(seq), chave
                    return
                if need == 0 and not sk[j].startswith("<"):
                    tok = sk[j]
                    if tok not in a.permitidos():
                        return
                    a2 = copy.deepcopy(a); a2.consumir(tok)
                    yield from dfs(a2, j + 1, 0, usados, seq + [tok])
                    return
                nd = need if need else 1
                restante = orc - usados
                if restante < nd:
                    return
                perm = [p for p in a.permitidos() if p not in _ESTRUT]
                folhas = [p for p in perm if p not in D.OPS and ok_folha(p)]
                ops = [p for p in perm if p in D.OPS]
                for tok in folhas + ops:
                    n2 = nd + ((len(D.OPS[tok][1]) - 1) if tok in D.OPS else -1)
                    if usados + 1 + n2 > orc + (0 if n2 == 0 else 0) and n2 > orc - usados - 1:
                        continue
                    a2 = copy.deepcopy(a); a2.consumir(tok)
                    yield from dfs(a2, j + (1 if n2 == 0 else 0), n2, usados + 1, seq + [tok])
            yield from dfs(D.Automato(*sig), 0, 0, 0, [])
            if time.time() - t0 > tempo or n >= limite:
                return


# ------------------------------------------------------------------ verificação
def passa_visiveis(t, toks):
    return bool(M17.executar_fb(toks, t)["ok"])


def correto(t, toks):
    """verificação independente: equivalência em 300 entradas novas com semente exclusiva da avaliação do E20"""
    return T.equivalente(toks, t["tokens"], sig_de(t), random.Random("e20-aval|" + t["id"]))


def busca(scores, cands, t, orcamento=10, semente=0, cache=None):
    """executa nos visíveis na ordem do ordenador (empates em ordem aleatória fixa) até o 1º aprovado.
    -> dict(execucoes, aceitou, sucesso, posto_aceito)"""
    r = random.Random(semente)
    ordem = sorted(range(len(cands)), key=lambda i: (-scores[i], r.random()))
    cache = {} if cache is None else cache
    for n, i in enumerate(ordem[:orcamento], 1):
        k = tuple(cands[i]["tokens"])
        if k not in cache:
            cache[k] = passa_visiveis(t, cands[i]["tokens"])
        if cache[k]:
            return {"execucoes": n, "aceitou": True, "sucesso": correto(t, cands[i]["tokens"]), "posto_aceito": n}
    return {"execucoes": min(orcamento, len(cands)), "aceitou": False, "sucesso": False, "posto_aceito": None}

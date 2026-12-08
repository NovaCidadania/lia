"""E19 etapa 1: o prior E18 CONGELADO serve para ORDENAR candidatos de uma busca composicional?

Sem treino. Para cada tarefa, um POOL de programas completos, válidos por tipo, com a mesma assinatura e os mesmos slots, é gerado
por operadores de edição de AST que NÃO dependem de nenhum pontuador (E19.md §3):
  E1 mutantes de um ponto do E18 (troca de operador/constante, remover chamada, remover `if` ficando com um ramo, remover laço);
  E2 rotação de árvore binária e troca de argumentos (erros de precedência/aninhamento: o que o N1 do E18 errava);
  E3 mover um comando para dentro/fora de um laço ou `if` e reordenar comandos (guarda <-> pos_if, pre_var fora de lugar: o que
     o OOD do E18 errava);
  E4 apagar um comando que não seja o RET final;
  E5 transplantar uma subexpressão do mesmo tipo de outro ponto do mesmo programa;
  + composições de duas edições.
Rótulo de cada candidato por EXECUÇÃO: correto = mesmas saídas que a referência nos 4 visíveis + 12 ocultos E equivalente em 300
entradas novas (e18_tarefas.equivalente). Todos os pontuadores recebem exatamente o mesmo pool.

Pontuadores: prior E18 (s1, s2; logprob da sequência sob o autômato, renormalizada sobre os tokens permitidos — a mesma
distribuição usada na geração), com ablações sem pedido / sem exemplos; pesos aleatórios (mesma arquitetura); uniforme;
enumeração (menor primeiro); templates (frequência do esqueleto no treino); cópia (similaridade com os programas dos textos de
treino mais parecidos); frequência (bigramas da DSL no treino) e frequência condicionada ao texto (bigrama + modelo-1 de
co-ocorrência palavra->token).
"""
import hashlib, json, math, random, time
from collections import Counter, defaultdict

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T

VERSAO = "lia-e19-ranking/1"
N_POOL = 64          # referência + até 63 negativos
N_UMA = 47           # até 47 vizinhos de uma edição, o resto de duas
_INT_BIN = {"ADD", "SUB", "MUL", "FDIV", "MOD", "MIN", "MAX"}


def sig_de(t):
    return (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])


# ------------------------------------------------------------------ operadores de edição (independentes de pontuador)
def _subexprs(e, cam=()):
    """[(caminho, expr)] dentro de uma expressão"""
    out = [(cam, e)]
    if not isinstance(e, str):
        for i in range(1, len(e)):
            out += _subexprs(e[i], cam + (i,))
    return out


def _set(e, cam, novo):
    if not cam:
        return novo
    e = list(e)
    e[cam[0]] = _set(e[cam[0]], cam[1:], novo)
    return e


def _rot_expr(e):
    """rotações e trocas de argumento em todos os nós binários inteiros"""
    out = []
    for cam, x in _subexprs(e):
        if isinstance(x, str) or x[0] not in _INT_BIN:
            continue
        op, a, b = x
        out.append(_set(e, cam, [op, b, a]))
        if not isinstance(a, str) and a[0] in _INT_BIN:          # (a1 op2 a2) op b  ->  a1 op2 (a2 op b)
            out.append(_set(e, cam, [a[0], a[1], [op, a[2], b]]))
            out.append(_set(e, cam, [op, a[1], [a[0], a[2], b]]))
        if not isinstance(b, str) and b[0] in _INT_BIN:          # a op (b1 op2 b2)  ->  (a op b1) op2 b2
            out.append(_set(e, cam, [b[0], [op, a, b[1]], b[2]]))
            out.append(_set(e, cam, [op, [b[0], a, b[1]], b[2]]))
    return out


_POS_EXPR = {"RET": [1], "SET_I": [2], "SET_L": [2], "SET_D": [2], "APPEND": [2], "IF": [1], "FOR": [2], "DSET": [2, 3]}


def _blocos(ast, cam=()):
    """[(caminho_do_bloco, lista_de_comandos)]: caminho () = topo; (i, 2|3) = ramos de IF; (i, 3) = corpo de FOR"""
    out = [(cam, ast)]
    for i, s in enumerate(ast):
        if s[0] == "IF":
            out += _blocos(s[2], cam + (i, 2)) + _blocos(s[3], cam + (i, 3))
        elif s[0] == "FOR":
            out += _blocos(s[3], cam + (i, 3))
    return out


def _get(ast, cam):
    x = ast
    for i in cam:
        x = x[i]
    return x


def _troca_bloco(ast, cam, novo):
    if not cam:
        return novo
    ast = [list(s) for s in ast]
    i = cam[0]
    if len(cam) == 2:
        ast[i][cam[1]] = novo
        return ast
    ast[i][cam[1]] = _troca_bloco(ast[i][cam[1]], cam[2:], novo)
    return ast


def _edicoes_stmt(ast):
    """E3 (mover/reordenar), E4 (apagar), E2/E5 dentro de cada expressão"""
    out = []
    blocos = _blocos(ast)
    for cam, bl in blocos:
        for i, s in enumerate(bl):
            for p in _POS_EXPR[s[0]]:                                   # E2: rotações nas expressões
                for e2 in _rot_expr(s[p]):
                    s2 = list(s); s2[p] = e2
                    out.append(("rotacao", _troca_bloco(ast, cam, bl[:i] + [s2] + bl[i + 1:])))
            if not (cam == () and i == len(bl) - 1):                    # E4: apagar (menos o RET final)
                out.append(("apagar", _troca_bloco(ast, cam, bl[:i] + bl[i + 1:])))
            for j in range(len(bl)):                                    # E3: reordenar dentro do bloco
                if j != i and not (cam == () and (i == len(bl) - 1 or j == len(bl) - 1)):
                    nb = bl[:i] + bl[i + 1:]; nb.insert(j, s)
                    out.append(("reordenar", _troca_bloco(ast, cam, nb)))
    # E3: mover um comando de um bloco para outro (para dentro/fora de laço/if), nas extremidades do bloco de destino
    for cam_o, bl_o in blocos:
        for i, s in enumerate(bl_o):
            if cam_o == () and i == len(bl_o) - 1:
                continue
            for cam_d, bl_d in blocos:
                if cam_d == cam_o or cam_d[:len(cam_o) + 1] == cam_o + (i,):
                    continue
                for pos in (0, len(bl_d)):
                    if cam_d == () and pos == len(bl_d):
                        pos = len(bl_d) - 1
                    sem = _troca_bloco(ast, cam_o, bl_o[:i] + bl_o[i + 1:])
                    # o bloco destino pode ter mudado de índice se estiver no mesmo nível depois de i
                    cd = list(cam_d)
                    if len(cd) > len(cam_o) and tuple(cd[:len(cam_o)]) == cam_o and cd[len(cam_o)] > i:
                        cd[len(cam_o)] -= 1
                    cd = tuple(cd)
                    try:
                        bd = _get(sem, cd)
                    except (IndexError, TypeError):
                        continue
                    nb = list(bd); nb.insert(min(pos, len(nb)), s)
                    out.append(("mover", _troca_bloco(sem, cd, nb)))
    # E5: transplante de subexpressão do mesmo tipo aproximado (mesma "forma": folha int <-> expr int) dentro do programa
    subs = []
    for cam, bl in blocos:
        for i, s in enumerate(bl):
            for p in _POS_EXPR[s[0]]:
                for c2, x in _subexprs(s[p]):
                    subs.append((cam, i, p, c2, x))
    for (cam, i, p, c2, x) in subs:
        for (_, _, _, _, y) in subs:
            if y != x and json.dumps(y) != json.dumps(x):
                bl = _get(ast, cam) if cam else ast
                s2 = list(bl[i]); s2[p] = _set(s2[p], c2, y)
                out.append(("transplante", _troca_bloco(ast, cam, bl[:i] + [s2] + bl[i + 1:])))
    return out


def vizinhos(ast):
    return [(k, a) for k, a in T.mutantes(ast)] + _edicoes_stmt(ast)


def _valido(ast, sig):
    try:
        toks = T.canon(T17.serializar(ast))
    except Exception:
        return None
    if len(toks) > D.LIM.max_tokens or not D.valido(toks, *sig):
        return None
    return toks


def _rotulo(t, sig, ents, esp, nv, toks):
    a = D.analisar(toks, *sig)
    s = [T.saida(a, x) for x in ents]
    vis, todos = s[:nv] == esp[:nv], s == esp
    corr = todos and T.equivalente(toks, t["tokens"], sig, random.Random("eq|" + t["id"]))
    return vis, todos, corr


def gerar_pool(t, n=N_POOL, n_uma=N_UMA):
    """-> (pool, info). pool = referência + até n-1 NEGATIVOS verificados (não equivalentes), embaralhado com semente da tarefa.
    Seleção: vizinhos de uma edição em rodízio entre as classes de edição (para que transplantes, que são muitos, não dominem),
    até n_uma; depois vizinhos de duas edições; candidatos equivalentes à referência são descartados e contados."""
    sig = sig_de(t)
    ref = list(t["tokens"])
    ast = D.analisar(ref, *sig)
    r = random.Random(int(hashlib.sha256(("pool|" + t["id"]).encode()).hexdigest()[:12], 16))
    ents = [e[0] for e in t["exemplos"]] + t["ocultos"]
    nv = len(t["exemplos"])
    esp = [T.saida(ast, a) for a in ents]
    info = Counter()
    vistos = {tuple(ref)}
    por_classe = defaultdict(list)
    for k, a in vizinhos(ast):
        toks = _valido(a, sig)
        if toks and tuple(toks) not in vistos:
            vistos.add(tuple(toks)); por_classe[k].append(toks)
    classes = sorted(por_classe)
    for k in classes:
        r.shuffle(por_classe[k])
    negs, ordem = [], []
    while any(por_classe[k] for k in classes):            # rodízio entre classes
        for k in classes:
            if por_classe[k]:
                ordem.append((k, por_classe[k].pop()))
    uma_rest = []
    for k, toks in ordem:
        if len(negs) >= n_uma:
            uma_rest.append((k, toks)); continue
        vis, todos, corr = _rotulo(t, sig, ents, esp, nv, toks)
        if corr:
            info["equivalentes_descartados"] += 1; continue
        negs.append({"tokens": toks, "origem": k, "vis_ok": vis, "todos_ok": todos, "correto": False})
    base = [x["tokens"] for x in negs]
    tent = 0
    while len(negs) < n - 1 and base and tent < 600:
        tent += 1
        b = base[r.randrange(len(base))]
        vs = vizinhos(D.analisar(b, *sig))
        if not vs:
            continue
        cl = defaultdict(list)                             # segunda edição também em classe uniforme
        for k2, a2 in vs:
            cl[k2].append(a2)
        k2 = sorted(cl)[r.randrange(len(cl))]
        a2 = cl[k2][r.randrange(len(cl[k2]))]
        toks = _valido(a2, sig)
        if not toks or tuple(toks) in vistos:
            continue
        vistos.add(tuple(toks))
        vis, todos, corr = _rotulo(t, sig, ents, esp, nv, toks)
        if corr:
            info["equivalentes_descartados"] += 1; continue
        negs.append({"tokens": toks, "origem": "duas:" + k2, "vis_ok": vis, "todos_ok": todos, "correto": False})
    for k, toks in uma_rest:                               # completa se ainda faltar
        if len(negs) >= n - 1:
            break
        vis, todos, corr = _rotulo(t, sig, ents, esp, nv, toks)
        if corr:
            info["equivalentes_descartados"] += 1; continue
        negs.append({"tokens": toks, "origem": k, "vis_ok": vis, "todos_ok": todos, "correto": False})
    pool = [{"tokens": ref, "origem": "ref", "vis_ok": True, "todos_ok": True, "correto": True}] + negs
    r.shuffle(pool)
    info["falsos_aceites_16"] = sum(1 for x in negs if x["todos_ok"])
    info["negativos_vis_ok"] = sum(1 for x in negs if x["vis_ok"])
    return pool, dict(info)


# ------------------------------------------------------------------ pontuadores
def _modelo(caminho_ou_aleatorio, semente=1):
    import torch
    from . import e18_modelo as M
    if caminho_ou_aleatorio == "aleatorio":
        torch.manual_seed(semente); m = M.Prior(); m.eval(); return m
    return M.carregar(caminho_ou_aleatorio)


def pontuar_prior(modelo, t, pool, sem_pedido=False, sem_exemplos=False, contrato="ouro"):
    """logprob de cada candidato: soma sobre as posições de log softmax dos logits RESTRITOS aos tokens permitidos pelo autômato
    (a mesma distribuição da decodificação restrita do E18). Devolve [(soma, n_tokens)]."""
    import torch
    from . import e18_contrato as K, e18_modelo as M, e17_modelo as M17
    c = K.contrato_de(t, contrato)
    ids = M.codificar(c, t, None, sem_pedido, sem_exemplos)
    sig = sig_de(t)
    itens = [(ids, x["tokens"]) for x in pool]
    with torch.no_grad():
        x, y, peso, pf, pad = M17.lote(itens)
        lg = modelo(x, pf, pad)
    P = len(ids)
    out = []
    for b, cand in enumerate(pool):
        a = D.Automato(*sig)
        s = 0.0
        for j, tok in enumerate(cand["tokens"]):
            perm = a.permitidos()
            idx = torch.tensor([D.IDX[p] for p in perm])
            l = torch.log_softmax(lg[b, P - 1 + j, idx], -1)
            s += float(l[perm.index(tok)])
            a.consumir(tok)
        out.append((s, len(cand["tokens"])))
    return out


class Frequencia:
    """bigramas da DSL no treino (add-0.5) e modelo-1 de co-ocorrência palavra do texto ligado -> token do programa"""

    def __init__(self, treino):
        from . import e18_contrato as K, e18_modelo as M
        self.big, self.uni = Counter(), Counter()
        self.co, self.npal = defaultdict(Counter), Counter()
        self.V = len(D.TOKENS)
        for x in treino:
            toks = ["<s>"] + x["tokens"]
            for a, b in zip(toks, toks[1:]):
                self.big[(a, b)] += 1; self.uni[a] += 1
            ws = set(M.tokens_texto(K.contrato_ouro(x)["texto_ligado"]))
            ts = Counter(x["tokens"])
            for w in ws:
                self.npal[w] += 1
                for tk, n in ts.items():
                    self.co[w][tk] += 1
        self.tot_w = {w: sum(c.values()) for w, c in self.co.items()}

    def bigrama(self, toks):
        toks = ["<s>"] + toks
        return sum(math.log((self.big[(a, b)] + 0.5) / (self.uni[a] + 0.5 * self.V)) for a, b in zip(toks, toks[1:]))

    def condicionado(self, t, toks):
        from . import e18_contrato as K, e18_modelo as M
        ws = [w for w in set(M.tokens_texto(K.contrato_ouro(t)["texto_ligado"])) if w in self.co]
        if not ws:
            return self.bigrama(toks)
        s = 0.0
        tb = ["<s>"] + toks
        for a, b in zip(tb, tb[1:]):
            pb = (self.big[(a, b)] + 0.5) / (self.uni[a] + 0.5 * self.V)
            pc = sum((self.co[w][b] + 0.1) / (self.tot_w[w] + 0.1 * self.V) for w in ws) / len(ws)
            s += math.log(0.5 * pb + 0.5 * pc)
        return s


class Copia:
    """similaridade (Jaccard de multiconjuntos de tokens) com os programas dos 5 textos de treino mais parecidos (mesma assinatura)"""

    def __init__(self, treino, k=5):
        from . import e18_contrato as K, e18_modelo as M
        self.k = k
        self.por_sig = defaultdict(list)
        for x in treino:
            self.por_sig[sig_de(x)].append((set(M.tokens_texto(K.contrato_ouro(x)["texto_ligado"])), Counter(x["tokens"])))

    def vizinhos(self, t):
        from . import e18_contrato as K, e18_modelo as M
        q = set(M.tokens_texto(K.contrato_ouro(t)["texto_ligado"]))
        cs = self.por_sig.get(sig_de(t), [])
        return [c[1] for c in sorted(cs, key=lambda c: -len(q & c[0]) / max(1, len(q | c[0])))[:self.k]]

    @staticmethod
    def sim(a, b):
        inter = sum((a & b).values()); uni = sum((a | b).values())
        return inter / max(1, uni)


class Templates:
    def __init__(self, treino):
        self.c = defaultdict(Counter)
        for x in treino:
            self.c[sig_de(x)][D.esqueleto(x["tokens"])] += 1

    def __call__(self, t, toks):
        return math.log(self.c[sig_de(t)][D.esqueleto(toks)] + 1)


def enumeracao(toks):
    """ordem de enumeração: menor primeiro; empate pela ordem lexicográfica dos índices de token (determinística)"""
    return -len(toks) - 1e-6 * (sum(D.IDX[x] * (0.9 ** i) for i, x in enumerate(toks)) / 100.0)


# ------------------------------------------------------------------ métricas
def posto(scores, rotulos):
    """posto esperado (1 = melhor) do MELHOR candidato correto com desempate aleatório uniforme"""
    corr = [s for s, r in zip(scores, rotulos) if r]
    if not corr:
        return None
    melhor = max(corr)
    # o posto do melhor correto: 1 + negativos acima + metade dos empatados (negativos e outros corretos no mesmo valor contam ½)
    acima = sum(1 for s, r in zip(scores, rotulos) if not r and s > melhor)
    emp_neg = sum(1 for s, r in zip(scores, rotulos) if not r and s == melhor)
    emp_cor = sum(1 for s, r in zip(scores, rotulos) if r and s == melhor)
    # entre emp_cor corretos e emp_neg negativos empatados, o 1º correto aparece em média após emp_neg/(emp_cor+1) negativos
    return 1 + acima + emp_neg / (emp_cor + 1)


def auc(scores, rotulos, comp=None):
    """P(correto > incorreto), empates ½; comp: lista de comprimentos -> só pares de MESMO comprimento"""
    c = [(s, l) for s, r, l in zip(scores, rotulos, comp or [0] * len(scores)) if r]
    n = [(s, l) for s, r, l in zip(scores, rotulos, comp or [0] * len(scores)) if not r]
    tot, ok = 0, 0.0
    for sc, lc in c:
        for sn, ln in n:
            if comp is not None and lc != ln:
                continue
            tot += 1; ok += 1.0 if sc > sn else 0.5 if sc == sn else 0.0
    return ok / tot if tot else None


def busca_simulada(scores, pool, orcamento=10, semente=0):
    """executa no visível na ordem do pontuador (empates em ordem aleatória fixa) até o 1º aprovado; aceita-o.
    -> (execuções, aceitou, aceito_correto)"""
    r = random.Random(semente)
    ordem = sorted(range(len(pool)), key=lambda i: (-scores[i], r.random()))
    for n, i in enumerate(ordem[:orcamento], 1):
        if pool[i]["vis_ok"]:
            return n, True, bool(pool[i]["correto"])
    return min(orcamento, len(pool)), False, False

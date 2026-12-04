"""E14 §3: gerador de tarefas de reparo com contrato executável e determinação auditada em N(D) (≤ 2 edições).

Campos de RUNTIME (o que sistemas e runtime veem): CAMPOS_RUNTIME. Rótulos do avaliador (verdade, plano, ocultos, validação) ficam
fora; o contrato rotulado fica fora da visão do parser (o parser só recebe o texto)."""
import hashlib, itertools, json, random

from . import e14_familias as F, e14_ir as IR, e14_pedido as PD

VERSAO = "lia-e14-tarefas/1"
N_POOL, N_OCULTOS, N_VAL, N_SONDAS, MAX_EX, MAX_N = 60, 30, 120, 20, 6, 5000
PARTICOES = ("treino", "validacao", "dev_ind", "dev_ood", "teste_ind", "teste_ood")
CONJ_TEXTO = {"treino": None, "validacao": None, "dev_ind": None, "dev_ood": "dev", "teste_ind": None, "teste_ood": "teste"}
CAMPOS_RUNTIME = ("id", "particao", "estrutura", "subfamilia", "linguagem", "fn_d", "params", "contrato", "pedido_texto", "semente_sondas")


def _sem(*p):
    return "|".join(str(x) for x in p)


def tipo_saida(saidas):
    for v in saidas:
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, list):
            return "lista"
        if isinstance(v, int):
            return "int"
    return "int"


# ------------------------------------------------------------------ propriedades executáveis (sondas visíveis ao runtime)
def sondas(semente, params, estrutura):
    """casos-base de sonda e as 4 entradas derivadas de cada (base, primeira lista vazia, invertida, com elemento a mais)"""
    r = random.Random(semente)
    casos, X = [], []
    for _ in range(N_SONDAS):
        a = F.entrada(r, params, estrutura)
        y = r.randint(0, 6) if params[0][1] == "lista_pos" else r.randint(-4, 9)
        vazia = [[]] + [list(x) if isinstance(x, list) else x for x in a[1:]]
        inv = [list(reversed(a[0]))] + a[1:]
        mais = [list(a[0]) + [y]] + a[1:]
        if params[0][1] == "lista_ord":
            inv, mais = a, a
        casos.append(len(X)); X += [a, vazia, inv, mais]
    return casos, X


def checar_props(saidas, X, casos, props, params):
    """dict prop -> bool, a partir das saídas nas entradas de sonda"""
    res = {}
    for p in props:
        ok = True
        for b in casos:
            o, ov, oi, om = saidas[b: b + 4]
            n0 = len(X[b][0])
            if "erro" in (o, ov, oi, om):
                ok = False
            elif p == "nunca_negativo":
                ok = isinstance(o, int) and not isinstance(o, bool) and o >= 0
            elif p == "vazia_zero":
                ok = ov == 0 and not isinstance(ov, bool)
            elif p == "ate_tamanho":
                ok = isinstance(o, int) and not isinstance(o, bool) and o <= n0
            elif p == "invariante_ordem":
                ok = oi == o
            elif p == "acrescentar_nao_diminui":
                ok = isinstance(o, int) and isinstance(om, int) and not isinstance(o, bool) and om >= o
            elif p == "tamanho_ate_entrada":
                ok = isinstance(o, list) and len(o) <= n0
            elif p == "vazia_vazia":
                ok = ov == []
            elif p == "mesmo_tamanho":
                ok = isinstance(o, list) and len(o) == n0
            elif p == "vazia_verdadeiro":
                ok = ov is True
            elif p == "vazia_falso":
                ok = ov is False
            if not ok:
                break
        res[p] = ok
    return res


# ------------------------------------------------------------------ vizinhança N(D)
def vizinhanca(fn_d):
    """edições de D e conjuntos S (vazio, simples, pares sem sobreposição), na ordem de enumeração do runtime"""
    eds = IR.edicoes(fn_d)
    S = [()] + [(i,) for i in range(len(eds))]
    for i, j in itertools.combinations(range(len(eds)), 2):
        if not IR.sobrepoe(eds[i]["caminho"], eds[j]["caminho"]):
            S.append((i, j))
    return eds, S


class TabelaN:
    """saídas de todos os programas de N(D) nas entradas X (contrato: exemplos/pool + sondas)"""

    def __init__(self, fn_d, L, X):
        self.eds, self.S = vizinhanca(fn_d)
        self.idx = {s: k for k, s in enumerate(self.S)}
        self.fns = [IR.aplicar(fn_d, [self.eds[i] for i in s]) for s in self.S]
        self.out = IR.executar(self.fns, L, X)


# ------------------------------------------------------------------ geração
def gerar(r, part, estrutura, gid):
    L = r.choice(("py", "js"))
    verdade, variante = F.ESTRUTURAS[estrutura](r)
    IR.validar(verdade)
    params = verdade["params"]
    pn = [n for n, _ in params]
    pool = F.entradas(_sem("e14", "pool", gid), params, estrutura, N_POOL)
    ocultos = F.entradas(_sem("e14", "oculto", gid), params, estrutura, N_OCULTOS)
    valx = F.entradas(_sem("e14", "val", gid), params, estrutura, N_VAL)
    ov = IR.executar([verdade], L, pool + ocultos + valx)[0]
    if "erro" in ov or "limite" in ov:
        return None, "verdade_com_erro"
    tsai = tipo_saida(ov)
    # D = verdade + 1 ou 2 mutações sem sobreposição
    eds_v = IR.edicoes(verdade)
    nd = r.choice((1, 2))
    esc = []
    for i in r.sample(range(len(eds_v)), len(eds_v)):
        if all(not IR.sobrepoe(eds_v[i]["caminho"], eds_v[j]["caminho"]) for j in esc):
            esc.append(i)
        if len(esc) == nd:
            break
    if len(esc) < nd:
        return None, "sem_mutacoes"
    fn_d = IR.aplicar(verdade, [eds_v[i] for i in esc])
    fn_d["nome"] = verdade["nome"]
    if "limite" in IR.executar([fn_d], L, pool + ocultos + valx)[0]:
        return None, "d_sem_terminar"  # D precisa terminar sem combustível (o código limpo é executado na auditoria)
    from .e14_cli import executar_independente
    od_limpo = executar_independente(L, [(IR.render(fn_d, L), fn_d["nome"], pool + ocultos + valx)])[0]
    if "tempo" in od_limpo:
        return None, "d_limpo_sem_terminar"
    if od_limpo != IR.executar([fn_d], L, pool + ocultos + valx)[0]:
        return None, "d_limpo_difere_instrumentado"  # ex.: JS devolve undefined em índice fora da lista; D tem de falhar igual nos dois
    eds, S = vizinhanca(fn_d)
    if len(S) > MAX_N:
        return None, "vizinhanca_grande"
    rv = IR.render(verdade, L)
    plano = None
    for s in S:
        if len(s) == nd and IR.render(IR.aplicar(fn_d, [eds[i] for i in s]), L) == rv:
            plano = s; break
    if plano is None:
        return None, "inversa_fora_de_N"
    semente_sondas = _sem("e14", "sondas", gid)
    casos, XS = sondas(semente_sondas, params, estrutura)
    tab = TabelaN(fn_d, L, pool + XS)
    np_ = len(pool)
    iv = tab.idx[plano]
    o_v = tab.out[iv]
    o_d = tab.out[0]
    if o_v[:np_] != ov[:np_]:
        return None, "tabela_inconsistente"
    if not any(o_d[x] != o_v[x] for x in range(np_)):
        return None, "defeito_invisivel_no_pool"
    if any(o_d[x] == "erro" and False for x in range(np_)):
        return None, "d"
    # propriedades verdadeiras para a verdade nas sondas do runtime e em sondas de validação adversarial
    aplic = PD.PROPS_POR_TIPO[tsai]
    pv = checar_props(o_v[np_:], XS, casos, aplic, params)
    casos2, XS2 = sondas(_sem("e14", "sondas_val", gid), params, estrutura)
    pv2 = checar_props(IR.executar([verdade], L, XS2)[0], XS2, casos2, aplic, params)
    valem = [p for p in aplic if pv[p] and pv2[p]]
    props = sorted(r.sample(valem, min(len(valem), r.choice((0, 1, 1, 2)))))
    pok = [all(checar_props(o[np_:], XS, casos, props, params).values()) for o in tab.out] if props else [True] * len(tab.S)
    certo_pool = [o[:np_] == o_v[:np_] for o in tab.out]
    # exemplos: 1–2 sorteados onde D erra; depois gulosos para eliminar rivais (no pool)
    erra_d = [x for x in range(np_) if o_d[x] != o_v[x]]
    ex = r.sample(erra_d, min(len(erra_d), r.choice((1, 2))))

    def passam(exs):
        return [k for k in range(len(tab.S)) if pok[k] and all(tab.out[k][x] == o_v[x] for x in exs)]

    while True:
        P = passam(ex)
        rivais = [k for k in P if not certo_pool[k]]
        if not rivais:
            break
        if len(ex) >= MAX_EX:
            return None, "nao_determinada_pool"
        cand = [(sum(tab.out[k][x] != o_v[x] for k in rivais), r.random(), x) for x in range(np_) if x not in ex]
        cand.sort(reverse=True)
        if not cand or cand[0][0] == 0:
            return None, "nao_determinada_pool"
        ex.append(cand[0][2])
    # determinação auditada nos ocultos e na validação (só para quem passa no contrato)
    P = passam(ex)
    outs = IR.executar([tab.fns[k] for k in P], L, ocultos + valx)
    for k, o in zip(P, outs):
        if o != ov[np_:]:
            return None, "nao_determinada_ocultos"
    exemplos = [(pool[x], o_v[x]) for x in ex]
    r.shuffle(exemplos)
    contrato = {"props": props, "exemplos": exemplos}
    texto, rot_frases = PD.gerar_texto(r, verdade["nome"], pn, exemplos, props, CONJ_TEXTO[part])
    t = {"id": gid, "particao": part, "estrutura": estrutura, "subfamilia": "%s|%s" % (estrutura, variante), "linguagem": L, "fn_d": fn_d,
         "params": params, "contrato": contrato, "pedido_texto": texto, "semente_sondas": semente_sondas,
         # rótulos do avaliador
         "fn_verdade": verdade, "plano": list(plano), "n_defeitos": nd, "tipo_saida": tsai, "frases": rot_frases,
         "ocultos": [(a, y) for a, y in zip(ocultos, ov[np_:np_ + N_OCULTOS])], "validacao": [(a, y) for a, y in zip(valx, ov[np_ + N_OCULTOS:])],
         "fonte_d": IR.render(fn_d, L), "fonte_verdade": rv, "tam_N": len(S), "n_edicoes": len(eds), "n_passam_contrato": len(P)}
    return t, None


def visao_runtime(t):
    return {k: t[k] for k in CAMPOS_RUNTIME}


def visao_sem_contrato(t):
    """para a medição de interpretação: o contrato rotulado não entra"""
    v = visao_runtime(t)
    v["contrato"] = None
    return v


def hash_lista(ts):
    h = hashlib.sha256()
    for t in ts:
        h.update(json.dumps(t, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()

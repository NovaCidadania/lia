"""E2: dados fora do escopo e partições de calibração/teste cego.
FORA DO ESCOPO = defeito que nenhuma troca atômica conserta (duas trocas ao mesmo tempo, ou variável errada): a resposta correta do sistema
é ABSTER-SE. O gerador verifica contra o oráculo (suítes visível+oculta) que nenhuma candidata resolve. Tudo sintético e nosso."""
import hashlib, io, json, keyword, random, tokenize

from . import repair_dados as RD
from .familias5 import CAL, CEGO

VERSAO = "lia-repair-e2/1"
FAC = {f["id"]: f for f in CAL + CEGO}
IGNORA = set(keyword.kwlist) | {"range", "len", "abs", "sum", "min", "max", "int", "str", "list"}


def _dupla(bom, r):
    """duas trocas atômicas em posições distintas: nenhuma troca única reverte as duas"""
    c1 = RD.candidatos(bom)
    if len(c1) < 2:
        return None
    a = r.choice(c1)
    meio = RD.aplicar(bom, a)
    c2 = [c for c in RD.candidatos(meio) if abs(c["c0"] - a["c0"]) > 2]
    return RD.aplicar(meio, r.choice(c2)) if c2 else None


def _variavel(bom, r):
    """troca UMA ocorrência de um nome local por outro nome local (erro de variável: não é troca de operador/constante)"""
    toks = [t for t in tokenize.generate_tokens(io.StringIO(bom).readline) if t.type == tokenize.NAME and t.string not in IGNORA]
    nome_f = bom.split("(")[0].split()[-1]
    nomes = sorted({t.string for t in toks if t.string != nome_f})
    if len(nomes) < 2:
        return None
    t = r.choice([t for t in toks if t.string != nome_f])
    novo = r.choice([n for n in nomes if n != t.string])
    linhas = bom.split("\n"); (l, c), (_, c2) = t.start, t.end
    linhas[l - 1] = linhas[l - 1][:c] + novo + linhas[l - 1][c2:]
    return "\n".join(linhas)


def _misto(bom, r):
    return (_dupla if r.random() < 0.5 else _variavel)(bom, r)


def gerar_particao(nome, n, semente, familias, frac_oos):
    """n exemplos; ~frac_oos deles fora do escopo (alvo = -1). Determinístico em (nome, semente)."""
    r = random.Random("%s|%s|%s" % (VERSAO, nome, semente))
    pool = list(familias)
    out, tent = [], 0
    while len(out) < n:
        tent += 1
        if tent > n * 300:
            raise RuntimeError("não consegui gerar %d exemplos de %s" % (n, nome))
        oos = r.random() < frac_oos
        e = RD._exemplo(r, r.choice(pool), pool, "%s-%05d" % (nome, len(out)), mutar=_misto if oos else None)
        if e:
            e["fora_do_escopo"] = oos
            out.append(e)
    return out


def gerar(semente=1, n_cal=600, n_cego=1000, frac_oos=0.3, dir_base=None):
    """cal/cego: famílias NOVAS (familias5). 'treino_oos'/'dev_oos': exemplos fora do escopo das famílias de treino/dev do E1 (só o E2b usa)."""
    fam = RD.familias_particionadas()
    por = RD._por_id()
    ds = {"cal": gerar_particao("cal", n_cal, semente, CAL, frac_oos), "cego": gerar_particao("cego", n_cego, semente, CEGO, frac_oos),
          "treino_oos": gerar_particao("treino_oos", 3000, semente, [por[i] for i in fam["treino"]], 1.0),
          "dev_oos": gerar_particao("dev_oos", 150, semente, [por[i] for i in fam["dev"]], 1.0)}
    man = {"formato": "lia-repair-e2-dataset/1", "gerador": VERSAO, "semente": semente, "frac_oos": frac_oos,
           "familias": {"cal": [f["id"] for f in CAL], "cego": [f["id"] for f in CEGO]},
           "licenca": "próprio (sintético)", "particoes": {k: {"n": len(v), "hash": RD.hash_exemplos(v), "familias": sorted({e["familia"] for e in v}),
                                                               "fora_do_escopo": sum(e["fora_do_escopo"] for e in v)} for k, v in ds.items()}}
    man["hash_conjunto"] = hashlib.sha256(json.dumps({k: v["hash"] for k, v in man["particoes"].items()}, sort_keys=True).encode()).hexdigest()
    return ds, man


def sem_vazamento_e2(ds_e1, ds_e2):
    """cal/cego não podem ter família nem (pedido, código) em comum entre si nem com treino/dev/teste do E1"""
    erros = []
    fa = {k: {e["familia"] for e in v} for k, v in {**ds_e1, **ds_e2}.items()}
    pa = {k: {(e["pedido"], e["codigo"]) for e in v} for k, v in {**ds_e1, **ds_e2}.items()}
    for a in ("cal", "cego"):
        for b in fa:
            if b != a and fa[a] & fa[b]:
                erros.append("famílias repetidas entre %s e %s" % (a, b))
            if b != a and pa[a] & pa[b]:
                erros.append("exemplos repetidos entre %s e %s" % (a, b))
    return erros


def equivalentes(novas, antigas, n_entradas=30, semente=5):
    """pares (nova, antiga) de famílias de MESMO tipo de entrada cujo código correto se comporta igual em todas as entradas sorteadas:
    equivalência semântica = vazamento. Devolve a lista de pares suspeitos (deve ser vazia)."""
    from . import dados as D
    r = random.Random(semente); achados = []
    for a in novas:
        for b in antigas:
            if a["entrada"] != b["entrada"]:
                continue
            ents = [D._entrada(a["entrada"], r) for _ in range(n_entradas)]
            if all(RD._ex(a["src"].replace("{f}", "f"), "f", e) == RD._ex(b["src"].replace("{f}", "f"), "f", e) for e in ents):
                achados.append((a["id"], b["id"]))
    return achados

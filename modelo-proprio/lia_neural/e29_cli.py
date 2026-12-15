"""E29 (docs/avaliacao/E29.md): perda de ranking (Rank-trio) contra CE (CE-trio) no mesmo currículo de trios.

BASE = gerador SFT27-s{1,2,3} do E27, congelado (sem continuação). CE29 = continuação do BASE com CE no currículo cur29
(trios de acum/conta + pares de mapa) e replay; RK29 = a mesma continuação (mesmos exemplos, mesma ordem de lotes, mesmos
passos) + λ·perda de ranking por buraco (e29_rotulos, e29_treino). Busca fixa: SH4 (300 execuções, 60 s).
Holdout: 3 das 4 células-trio de mapa (nunca geradas em época alguma); a 4ª vai para o dev.

  python -m lia_neural.e29_cli dados_cur                       # cur29, cur_val29 (+ piloto de viabilidade descartado)
  python -m lia_neural.e29_cli c0                              # G0 (antes de qualquer rótulo ou treino)
  python -m lia_neural.e29_cli rotulos --semente S [--parte i --partes n] [--limite k]
  python -m lia_neural.e29_cli treinar --braco CE29|RK29 --semente S
  python -m lia_neural.e29_cli diag_cur [--limite k]           # diagnóstico de posição em 20 tarefas cur_val29 (não é gate)
  python -m lia_neural.e29_cli dados_dev                       # depois dos 6 treinos
  python -m lia_neural.e29_cli avaliar --particao P [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e29_cli analisar --fase dev|teste
  python -m lia_neural.e29_cli congelar                        # exige G2–G4
  python -m lia_neural.e29_cli dados_teste                     # holdout, só depois do congelamento
"""
import argparse, glob, json, os, random, resource, time

from . import e24_cli as C24
from . import e26_cli as C26
from . import e27_cli as C27

HOME = C24.HOME
BASE = os.environ.get("LIA_E29_BASE") or os.path.join(HOME, "e29")
DADOS = os.path.join(BASE, "dados")
E27 = os.path.join(HOME, "e27")
DADOS18 = C24.DADOS18
CKPT18 = C24.CKPT18
SEMENTES = (1, 2, 3)
A = C26.A
GEN_BASE = {s: os.path.join(E27, "SFT27-s%d" % s, "modelo.pt") for s in SEMENTES}     # BASE do E29 = SFT27 do E27
BRACOS = ("CE29", "RK29")
GERADORES = ("BASE",) + BRACOS
LAMBDA_H, M_H, R_H = C24.LAMBDA_H, C24.M_H, C24.R_H

SEM_CUR, SEM_DEV, SEM_TESTE, SEM_PILOTO = 29000, 29001, 29003, 29999
N_TRIO_VAR = {3: 50, 4: 40}            # tarefas por variante numa célula-trio de treino (≥ 150 por célula)
N_PAR_VAR = {1: 40, 3: 15}             # pares de mapa: 40 (só "simples") ou 15 por variante (3 variantes)
N_VAL = 2                              # cur_val29 por grupo
N_DEV_TRIO_VAR, N_DEV_TT = 14, {3: 8, 4: 6}
N_DEV_PAR, N_DEV_IN = 3, 6
N_TESTE_TRIO_VAR, N_TESTE_IN = 14, 6
N_PILOTO = 14
N_EX_CUR29, N_EX_CUR27 = 3465, 3465    # exemplos de currículo por treino (soma = 6 930, como E26/E27)
PASSOS = 2000
N_DIAG = 20
C0_MIN_ABS, C0_MIN_ABS_VAR = 5, 2
G2_GANHO = 5.0
G3_MARGEM = -5.0
G4_MARGEM = 5.0
G5_BASE, G5_CE, G5_IN = 10.0, 5.0, -5.0

REPO = C24.REPO
CODIGO = ["lia_neural/e29_cli.py", "lia_neural/e29_rotulos.py", "lia_neural/e29_treino.py", "lia_neural/e29_limite.py",
          "lia_neural/e28_busca.py", "lia_neural/e27_cli.py", "lia_neural/e27_tarefas.py", "lia_neural/e26_tarefas.py",
          "lia_neural/e26_cli.py", "lia_neural/e25_fluxo.py", "lia_neural/e25_rft.py", "lia_neural/e24_fluxo.py",
          "lia_neural/e24_cli.py", "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py", "lia_neural/e17_modelo.py",
          "../testes/modelo_proprio/teste_e29.py", "../docs/avaliacao/E29_resource_budget.md"]

ler, _sha, wilson = C24.ler, C24._sha, C24.wilson
_boot = C26._e23()._boot_itens


# ------------------------------------------------------------------ células
def _F():
    from . import e26_tarefas as F
    return F


def trio_treino():
    from . import e27_tarefas as G
    return list(G.RESERVA)                                         # acum|cmp|c|1, conta|dget|c|1 (consumidas no E27/E28)


def par_mapa():
    return [c for c in _F().CEL_DEV if c[0] == "mapa"]


def trio_mapa():
    return [c for c in _F().CEL_TESTE if c[0] == "mapa"]


def trio_dev():
    """sorteio registrado (semente "e29-dev-cel") de 1 das 4 células-trio de mapa para o dev; as outras 3 são o holdout"""
    F = _F()
    return random.Random("e29-dev-cel").choice(sorted(trio_mapa(), key=F.nome))


def trio_holdout():
    d = trio_dev()
    return [c for c in trio_mapa() if c != d]


def variantes(cel):
    from . import e27_tarefas as G
    return G.variantes(cel)


# ------------------------------------------------------------------ util
def ger_path(braco, s):
    if braco == "BASE":
        return GEN_BASE[s]
    return os.path.join(BASE, "%s-s%d" % (braco, s), "modelo.pt")


def _json(nome):
    p = os.path.join(BASE, nome)
    return json.load(open(p)) if os.path.exists(p) else None


def _gravar(nome, ts):
    os.makedirs(DADOS, exist_ok=True)
    p = os.path.join(DADOS, nome + ".jsonl")
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    with open(p, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    os.chmod(p, 0o444)
    return {"tarefas": len(ts), "sha256": _sha(p)}


def _gravar_json(nome, x):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


def _anteriores():
    """todo dado de épocas anteriores (treino e avaliação, E18–E28)"""
    ps = C27._anteriores() + sorted(glob.glob(os.path.join(E27, "dados", "*.jsonl"))) + \
        sorted(glob.glob(os.path.join(HOME, "e28", "dados", "*.jsonl")))
    return sorted(set(ps))


def _vistos():
    ps = _anteriores() + sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))
    return {" ".join(t["tokens"]) for p in ps for t in ler(p)}


def _treino_ant():
    """dado de TREINO já visto pelo BASE (SFT27): E18, E24, E25 pool, E26 curriculo, E27 curriculo e cur_ctl"""
    return C27._treino_ant() + [os.path.join(E27, "dados", "curriculo.jsonl"), os.path.join(E27, "dados", "cur_ctl.jsonl")]


def _treino():
    return _treino_ant() + [os.path.join(DADOS, x + ".jsonl") for x in ("cur29", "cur_val29")]


def _chave(cel, var):
    return "%s|%s" % (_F().nome(cel), var)


def _gerar(r, cel, var, n, vistos, nome, grupo):
    ts, info = C27._gerar(r, cel, var, n, vistos, nome)
    for t in ts:
        t["grupo"] = grupo
        t["familia_alvo"] = grupo
    return ts, info


def _gerar_in(r, f, n, vistos, nome):
    ts, info = C27._gerar_in(r, f, n, vistos, nome)
    for t in ts:
        t["grupo"] = "in"
    return ts, info


# ------------------------------------------------------------------ dados de treino
def cmd_dados_cur(a):
    F = _F()
    r = random.Random(SEM_CUR)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}, "trio_dev": F.nome(trio_dev()), "trio_holdout": [F.nome(c) for c in trio_holdout()]}
    cur, val = [], []

    def grupo(cel, var, n, g):
        x, info = _gerar(r, cel, var, n + N_VAL, vistos, "cur29", g)
        for t in x[n:]:
            t["particao"] = "cur_val29"
        cur.extend(x[:n]); val.extend(x[n:])
        info["abstratas_curriculo"] = len({F.abstrata(t["tokens"]) for t in x[:n]})
        man["grupos"][_chave(cel, var)] = info
    for cel in trio_treino():
        vs = variantes(cel)
        for var in vs:
            grupo(cel, var, N_TRIO_VAR[len(vs)], "trio_treino")
    for cel in par_mapa():
        vs = variantes(cel)
        for var in vs:
            grupo(cel, var, N_PAR_VAR[len(vs)], "par_mapa")
    man["abstratas_por_celula_trio"] = {F.nome(c): len({F.abstrata(t["tokens"]) for t in cur if t["celula_e26"] == F.nome(c)})
                                        for c in trio_treino()}
    man["particoes"]["cur29"] = _gravar("cur29", cur)
    man["particoes"]["cur_val29"] = _gravar("cur_val29", val)
    # piloto de viabilidade das células-trio de mapa (semente própria; as tarefas NÃO são gravadas nem lidas)
    rp = random.Random(SEM_PILOTO)
    vp = set(vistos)
    pil = {}
    for cel in trio_mapa():
        for var in variantes(cel):
            try:
                _x, info = C27._gerar(rp, cel, var, N_PILOTO, vp, "piloto")
                pil[_chave(cel, var)] = {"ok": True, "tentativas": info["tentativas"]}
            except SystemExit as e:
                pil[_chave(cel, var)] = {"ok": False, "erro": str(e)}
    man["piloto_trio_mapa"] = pil
    json.dump(man, open(os.path.join(DADOS, "manifesto_cur.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "abstratas_por_celula_trio", "trio_dev", "trio_holdout", "piloto_trio_mapa")},
                     indent=1))


def cmd_c0(a):
    """G0: (a) cada célula-trio de treino com ≥ 150 tarefas, ≥ 5 subestruturas e ≥ 2 por variante; (b) nenhuma tarefa de
    célula-trio de mapa em NENHUM arquivo (treino ou avaliação, E18–E28, nem no cur29); (c) piloto: cada célula-trio de mapa
    × variante gera N_PILOTO tarefas; (d) dev ≠ holdout"""
    F = _F()
    man = json.load(open(os.path.join(DADOS, "manifesto_cur.json")))
    cur = ler(os.path.join(DADOS, "cur29.jsonl"))
    abs_var = {k: v["abstratas_curriculo"] for k, v in man["grupos"].items()}
    n_cel = {F.nome(c): sum(1 for t in cur if t["celula_e26"] == F.nome(c)) for c in trio_treino()}
    a_ok = all(v >= 150 for v in n_cel.values()) and all(v >= C0_MIN_ABS for v in man["abstratas_por_celula_trio"].values()) and \
        all(abs_var[_chave(c, v)] >= C0_MIN_ABS_VAR for c in trio_treino() for v in variantes(c))
    arqs = _anteriores() + [os.path.join(DADOS, x + ".jsonl") for x in ("cur29", "cur_val29")]
    cont = C27.contar_celulas(arqs)
    tm = {F.nome(c) for c in trio_mapa()}
    vaz = {p: {k: v for k, v in c.items() if k in tm} for p, c in cont.items()}
    vaz = {p: v for p, v in vaz.items() if v}
    b_ok = not vaz
    c_ok = all(v["ok"] for v in man["piloto_trio_mapa"].values())
    d_ok = trio_dev() not in trio_holdout() and len(trio_holdout()) == 3
    out = {"tarefas_por_celula_trio": n_cel, "abstratas_por_celula_trio": man["abstratas_por_celula_trio"], "abstratas_por_grupo": abs_var,
           "a_passa": a_ok, "trio_mapa_em_arquivos": vaz, "b_passa": b_ok, "piloto_trio_mapa": man["piloto_trio_mapa"], "c_passa": c_ok,
           "trio_dev": F.nome(trio_dev()), "trio_holdout": [F.nome(c) for c in trio_holdout()], "d_passa": d_ok,
           "celulas_por_arquivo": cont}
    out["passa"] = a_ok and b_ok and c_ok and d_ok
    _gravar_json("c0.json", out)
    print(json.dumps({k: out[k] for k in ("tarefas_por_celula_trio", "abstratas_por_celula_trio", "a_passa", "trio_mapa_em_arquivos",
                                          "b_passa", "c_passa", "trio_dev", "trio_holdout", "d_passa", "passa")}, indent=1, ensure_ascii=False))


def _exige_c0():
    c0 = _json("c0.json")
    if not c0 or not c0["passa"]:
        raise SystemExit("recusado: G0 (dados) não passou ou não calculado")


# ------------------------------------------------------------------ rótulos de ranking (só cur29)
def rot_path(s, parte=None, partes=None):
    d = os.path.join(BASE, "rotulos")
    return os.path.join(d, "s%d.parte%d-%d.json" % (s, parte, partes)) if parte is not None else d


def cmd_rotulos(a):
    import torch
    from . import e16_runtime as R, e19_ranking as Rk, e29_rotulos as L
    R.instalar_sigterm()
    _exige_c0()
    torch.set_num_threads(a.threads)
    dst = rot_path(a.semente, a.parte, a.partes)
    if a.limite:
        dst = dst.replace(".json", ".smoke%d.json" % a.limite)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    g = Rk._modelo(GEN_BASE[a.semente])
    ts = ler(os.path.join(DADOS, "cur29.jsonl"))[a.parte::a.partes][:a.limite or None]
    out, t0 = [], time.time()
    for i, t in enumerate(ts):
        t1 = time.time()
        x = L.rotular(t, g)
        x["seg"] = round(time.time() - t1, 2)
        out.append(x)
        if (i + 1) % 10 == 0 or i + 1 == len(ts):
            print("%d/%d %.0fs rss %d MB" % (i + 1, len(ts), time.time() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024),
                  flush=True)
    json.dump({"semente": a.semente, "parte": a.parte, "partes": a.partes, "gerador": GEN_BASE[a.semente], "sha_gerador": _sha(GEN_BASE[a.semente]),
               "versao": L.VERSAO, "n": len(out), "segundos": round(time.time() - t0, 1),
               "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "rotulos": out}, open(dst, "w"))
    os.chmod(dst, 0o444)


def ler_rotulos(s):
    fs = sorted(f for f in glob.glob(os.path.join(rot_path(s), "s%d.parte*.json" % s)) if ".smoke" not in f)
    rs = [x for f in fs for x in json.load(open(f))["rotulos"]]
    n = len(ler(os.path.join(DADOS, "cur29.jsonl")))
    if len(rs) != n or len({x["id"] for x in rs}) != n:
        raise SystemExit("rótulos incompletos s%d: %d/%d" % (s, len(rs), n))
    return rs


def resumo_rotulos(rs):
    from . import e29_rotulos as L
    bs = [b for r in rs if "buracos" in r for b in r["buracos"]]
    cl = {}
    for b in bs:
        for k, v in b["classes"].items():
            cl[k] = cl.get(k, 0) + v
    return {"tarefas": len(rs), "puladas": sum("buracos" not in r for r in rs), "buracos": len(bs),
            "com_negativa": sum(bool(b["neg"]) for b in bs), "dificeis": sum(L.dificil(b) and bool(b["neg"]) for b in bs),
            "ref_fora_da_lista": sum(b["pos_ref"] is None for b in bs), "classes_lim": cl,
            "descartadas_ambiguas": cl.get("desc", 0), "negativas_que_passam_visiveis": cl.get("amb", 0)}


# ------------------------------------------------------------------ treino
def cmd_treinar(a):
    from . import e17_modelo as M17, e18_modelo as M, e18_contrato as K, e25_rft as RF, e29_rotulos as L, e29_treino as Tr
    _exige_c0()
    saida = os.path.dirname(ger_path(a.braco, a.semente))
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    cur29 = ler(os.path.join(DADOS, "cur29.jsonl"))
    cur27 = ler(os.path.join(E27, "dados", "curriculo.jsonl"))
    pares = C27.pares_curriculo(cur29, 29100 + a.semente, N_EX_CUR29) + C27.pares_curriculo(cur27, 29200 + a.semente, N_EX_CUR27)
    base = ler(os.path.join(DADOS18, "treino.jsonl")) + ler(os.path.join(HOME, "e24", "dados", "treino_novo.jsonl"))
    pool = ler(os.path.join(HOME, "e25", "dados", "pool.jsonl"))
    ex_tr = M.exemplos_treino(base, a.semente) + RF.exemplos([(t, t["tokens"]) for t in pool], 1000 + a.semente) + \
        RF.exemplos(pares, a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS18, "val_id.jsonl"))],
            "cur_val29_ref": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "cur_val29.jsonl"))]}
    rank = rank_val = None
    info_rank = {}
    rs = ler_rotulos(a.semente)                      # os dois braços exigem os rótulos (mesmo ponto de partida do protocolo)
    if a.braco == "RK29":
        rank, cort = L.itens_rank(rs, M17.CTX)
        info_rank = {"itens_rank": len(rank), "dificeis": sum(x[4] for x in rank), "cortes": cort}
        rv = random.Random("e29-rank-val|%d" % a.semente)
        rank_val = rv.sample(rank, min(200, len(rank)))
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def Lg(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    Lg(json.dumps({"braco": a.braco, "semente": a.semente, "pid": os.getpid(), "inicial": GEN_BASE[a.semente],
                   "exemplos_replay": len(ex_tr) - len(pares), "exemplos_curriculo": len(pares),
                   "tarefas_cur29": len({t["id"] for t, _ in pares[:N_EX_CUR29]}), **info_rank}))
    meta = Tr.continuar(saida, GEN_BASE[a.semente], ex_tr, vals, semente=29000 + a.semente, passos=a.passos, threads=a.threads,
                        log=Lg, rank=rank, rank_val=rank_val)
    Lg(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


def bracos_treinados():
    return [b for b in BRACOS if all(os.path.exists(ger_path(b, s)) for s in SEMENTES)]


# ------------------------------------------------------------------ diagnóstico de posição (não é gate)
def cmd_diag_cur(a):
    """posição da 1ª equivalente na lista F4 do esboço da referência (e25_fluxo.cobertura_pos: lista e contexto guloso da
    inferência, equivalência com a referência nos outros buracos — diagnóstico oracle) em N_DIAG tarefas de cur_val29,
    para BASE, CE29 e RK29 de cada semente"""
    import torch
    from . import e19_ranking as Rk, e25_fluxo as F
    torch.set_num_threads(a.threads)
    if bracos_treinados() != list(BRACOS):
        raise SystemExit("recusado: braços não treinados")
    ts = random.Random("e29-diag").sample(ler(os.path.join(DADOS, "cur_val29.jsonl")), N_DIAG)[:a.limite or None]
    out = {}
    for g in GERADORES:
        for s in SEMENTES:
            m = Rk._modelo(ger_path(g, s))
            out["%s-s%d" % (g, s)] = [dict(F.cobertura_pos(F.Fluxo(m, t), "f4"), id=t["id"], celula=t["celula_e26"]) for t in ts]
            print(g, s, flush=True)
    res = {k: resumo_pos(v) for k, v in out.items()}
    _gravar_json("diag_cur.json", {"resumo": res, "registros": out})
    print(json.dumps(res, indent=1))


def resumo_pos(cobs):
    """posições por buraco (None = nenhuma equivalente na lista): mediana da pior posição por tarefa, top-1/top-4 por buraco"""
    pos = [p for c in cobs for p in c.get("pos", [])]
    pior = sorted((max(p if p is not None else 10 ** 4 for p in c["pos"]) if c.get("pos") else 10 ** 4) for c in cobs)
    n = len(pos)
    return {"tarefas": len(cobs), "buracos": n, "fora_da_lista": sum(p is None for p in pos),
            "top1": sum(p == 0 for p in pos), "top4": sum(p is not None and p < 4 for p in pos),
            "top20": sum(p is not None and p < 20 for p in pos),
            "mediana_pior_posicao": pior[len(pior) // 2] if pior else None, "cob_eq": sum(c["cob_eq"] for c in cobs)}


# ------------------------------------------------------------------ dev / holdout
def _dup_treino(ts):
    tr = {" ".join(t["tokens"]) for p in _treino() for t in ler(p)}
    return sum(" ".join(t["tokens"]) in tr for t in ts)


def cmd_dados_dev(a):
    F = _F()
    _exige_c0()
    if bracos_treinados() != list(BRACOS):
        raise SystemExit("recusado: braços não treinados")
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}}
    ts = []
    cel = trio_dev()
    for var in variantes(cel):
        x, info = _gerar(r, cel, var, N_DEV_TRIO_VAR, vistos, "dev_alvo", "trio_novo"); ts += x
        man["grupos"]["dev_alvo|trio_novo|" + _chave(cel, var)] = info
    for cel in trio_treino():
        vs = variantes(cel)
        for var in vs:
            x, info = _gerar(r, cel, var, N_DEV_TT[len(vs)], vistos, "dev_alvo", "trio_treino"); ts += x
            man["grupos"]["dev_alvo|trio_treino|" + _chave(cel, var)] = info
    for cel in par_mapa():
        x, info = _gerar(r, cel, "simples", N_DEV_PAR, vistos, "dev_alvo", "par_mapa"); ts += x
        man["grupos"]["dev_alvo|par_mapa|" + _chave(cel, "simples")] = info
    cur_abs = {F.abstrata(t["tokens"]) for t in ler(os.path.join(DADOS, "cur29.jsonl"))}
    for t in ts:
        t["abstrata_nova"] = F.abstrata(t["tokens"]) not in cur_abs
    dev = {"dev_alvo": ts}
    ts = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, N_DEV_IN, vistos, "retencao")
        man["grupos"]["retencao|" + x[0]["celula_e26"]] = info; ts += x
    dev["retencao"] = ts
    man["duplicatas_com_treino"] = {k: _dup_treino(v) for k, v in dev.items()}
    if any(man["duplicatas_com_treino"].values()):
        raise SystemExit("recusado: duplicata entre dev e treino %s" % man["duplicatas_com_treino"])
    for k, v in dev.items():
        man["particoes"][k] = _gravar(k, v)
    man["abstrata_nova_dev_alvo"] = sum(t["abstrata_nova"] for t in dev["dev_alvo"])
    json.dump(man, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "duplicatas_com_treino", "abstrata_nova_dev_alvo")}, indent=1))


def _congelamento_ok():
    c = _json("congelado.json")
    if not c:
        return "falta congelamento"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    F = _F()
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}}
    ts = []
    for cel in trio_holdout():
        for var in variantes(cel):
            x, info = _gerar(r, cel, var, N_TESTE_TRIO_VAR, vistos, "teste_alvo", "trio_holdout"); ts += x
            man["grupos"]["teste_alvo|" + _chave(cel, var)] = info
    te = {"teste_alvo": ts}
    ts = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, N_TESTE_IN, vistos, "teste_in")
        man["grupos"]["teste_in|" + x[0]["celula_e26"]] = info; ts += x
    te["teste_in"] = ts
    man["duplicatas_com_treino"] = {k: _dup_treino(v) for k, v in te.items()}
    for k, v in te.items():
        man["particoes"][k] = _gravar(k, v)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "duplicatas_com_treino")}, indent=1))


# ------------------------------------------------------------------ avaliação
def _carregar():
    mods = C27._carregar([])
    from . import e19_ranking as Rk
    mods["G"] = {g: {s: Rk._modelo(ger_path(g, s)) for s in SEMENTES} for g in GERADORES}
    return mods


def avaliar_tarefa(t, mods, cob=True):
    """Por semente s: A0-s (histórico); SH4-G-s para G em BASE, CE29, RK29 (lista F4 e pontuação do próprio gerador; executor
    PRÓPRIO por sistema: execuções reais contadas sem cache entre sistemas); uma vez: centro, N0 (lista do BASE-s1), C0.
    Posição da equivalente na F4 (cobertura_pos, oracle) só como diagnóstico, em dev_alvo/teste_alvo."""
    from . import e20_busca as S20, e22_busca as B, e22_fluxo as F22, e25_fluxo as F, e28_busca as Z
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["celula_e26"], "grupo": t.get("grupo"), "variante": t.get("variante"),
           "abstrata_nova": t.get("abstrata_nova"), "sistemas": {}, "aceitos": {}, "execucoes_reais": {}}
    fl = F22.Fluxo(mods["e18"][1], t)
    listas = {"%s-s%d" % (g, s): F.Fluxo(mods["G"][g][s], t) for g in GERADORES for s in SEMENTES}
    t1 = time.time()
    if cob:
        for k, v in listas.items():
            reg["cob4_" + k] = F.cobertura_pos(v, "f4")
    reg["seg_cob"] = round(time.time() - t1, 2)
    rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
    ords = {k: B.ordem_esbocos(t, ("pecas", mods["divp"][k]), rr) for k in (1, 2)}
    on, bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    t1 = time.time()
    for k, v in listas.items():
        prep = []
        for o in [ords[1][0], ords[2][0], on]:
            for ch in B._esbocos(v, o, B.S_ESBOCOS, None):
                if ch not in prep:
                    v.de4(ch); prep.append(ch)
    reg["seg_f4_prep"] = round(time.time() - t1, 2)
    vis = {k: F.Vista(v, "f4") for k, v in listas.items()}
    pts = {k: B.Pontuadores(v) for k, v in vis.items()}

    def rodar(nome, fn_):
        t2 = time.time()
        x = fn_()
        x["seg"] = round(time.time() - t2, 2)
        reg["sistemas"][nome] = x

    ex0 = B.Executor(t)
    for s in SEMENTES:
        o1, b1 = ords[A[s]]
        g18 = mods["e18"][A[s]]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex0, B.Pontuadores(fl), o1, b1, "gen", g18, semente="A0-s%d" % s))
        for g in GERADORES:
            k = "%s-s%d" % (g, s)
            ex = B.Executor(t)
            t2 = time.time()
            x, aceitos, _seq = Z.sh4(vis[k], ex, pts[k], o1, b1, ("gen", mods["G"][g][s]), LAMBDA_H, M_H, R_H, semente="SH4-" + k)
            x["seg"] = round(time.time() - t2, 2)
            ok = [bool(B.correto(t, toks)) for _n, toks in aceitos]
            x["aceitos"] = [[n, o] for (n, _toks), o in zip(aceitos, ok)]
            x["proposto_correto"] = {"b%d" % o: any(o_ for (n, o_) in x["aceitos"] if n <= o) for o in B.ORCAMENTOS}
            reg["sistemas"]["SH4-" + k] = x
            reg["execucoes_reais"]["SH4-" + k] = len(ex.cache)
    o1, b1 = ords[1]
    exc = B.Executor(t)
    rodar("centro", lambda: B.estatica(vis["BASE-s1"], exc, pts["BASE-s1"], o1, b1, "centro", None, semente="centro"))
    exn = B.Executor(t)
    rodar("N0", lambda: B.estatica(vis["BASE-s1"], exn, pts["BASE-s1"], on, bn, "cont", mods["cont"], semente="N0"))
    t2 = time.time(); n = 0; ac = None
    for toks, _ch in S20.enumerar_c0(t, 500, 20.0):
        n += 1
        if S20.passa_visiveis(t, toks):
            ac = (n, toks)
            break
    ok = bool(ac) and B.correto(t, ac[1])
    reg["sistemas"]["C0"] = {"b%d" % o: {"aceitou": bool(ac and ac[0] <= o), "sucesso": bool(ac and ac[0] <= o and ok),
                                         "execucoes": ac[0] if ac and ac[0] <= o else min(n, o)} for o in B.ORCAMENTOS}
    reg["sistemas"]["C0"]["seg"] = round(time.time() - t2, 2)
    reg["seg_total"] = round(time.time() - t0, 2)
    return reg


def cmd_avaliar(a):
    import torch
    from . import e16_runtime as R
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    suf = "" if a.partes == 1 else ".parte%d" % a.parte
    dst = os.path.join(BASE, "aval", a.particao + suf + (".smoke%d" % a.limite if a.limite else "") + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    if a.particao.startswith("teste"):
        if not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
            raise SystemExit("recusado: holdout não gerado")
        m = _congelamento_ok()
        if m:
            raise SystemExit("recusado: " + m)
    if a.arquivo is None and not os.path.exists(os.path.join(DADOS, a.particao + ".jsonl")):
        raise SystemExit("recusado: partição %s não gerada" % a.particao)
    if bracos_treinados() != list(BRACOS):
        raise SystemExit("recusado: braços não treinados")
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar()
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        t = dict(t)
        t.setdefault("celula_e26", t.get("celula"))
        if a.arquivo:
            t["particao"] = a.particao
        regs.append(avaliar_tarefa(t, mods, cob=a.particao in ("dev_alvo", "teste_alvo")))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise
def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def suc(r, s, nivel="b300"):
    return float(r["sistemas"][s][nivel]["sucesso"])


def fa(r, s):
    x = r["sistemas"][s]["b300"]
    return float(x["aceitou"] and not x["sucesso"])


def nm(g):
    return (lambda s: "A0-s%d" % s) if g == "A0" else (lambda s: "SH4-%s-s%d" % (g, s))


def pool(regs, f):
    """média por tarefa nas 3 sementes de f(r, s), bootstrap pareado por tarefa, estratificado por célula"""
    return _boot([(r["celula"], sum(f(r, s) for s in SEMENTES) / len(SEMENTES)) for r in regs])


def comparar(regs, a, b):
    return _boot([(r["celula"], suc(r, a) - suc(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]])


def comparar_fa(regs, a, b):
    return _boot([(r["celula"], fa(r, a) - fa(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]])


def fa_entre(regs, f):
    ac = sum(r["sistemas"][f(s)]["b300"]["aceitou"] for r in regs for s in SEMENTES)
    fs = int(sum(fa(r, f(s)) for r in regs for s in SEMENTES))
    return {"falsos": fs, "aceitos": ac, "frac": round(fs / ac, 4) if ac else None, "ic95": wilson(fs, ac) if ac else None}


def dif(regs, ga, gb):
    """ga − gb: agregado (média das 3 sementes por tarefa) e por semente"""
    a_, b_ = nm(ga), nm(gb)
    return {"agregado": pool(regs, lambda r, s: suc(r, a_(s)) - suc(r, b_(s))),
            "por_semente": {s: comparar(regs, a_(s), b_(s)) for s in SEMENTES}}


def tabela(regs):
    out = {}
    for s in sorted({s for r in regs for s in r["sistemas"]}):
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"sucesso@%d" % o: int(sum(r["sistemas"][s]["b%d" % o]["sucesso"] for r in rs)) for o in (10, 50, 100, 300)}
        x["n"] = len(rs)
        ac = sum(r["sistemas"][s]["b300"]["aceitou"] for r in rs)
        f = int(sum(fa(r, s) for r in rs))
        x.update({"aceitos": ac, "falsos_aceites": f, "fa_por_tarefa": {"frac": round(f / max(1, len(rs)), 3), "ic95": wilson(f, len(rs))},
                  "fa_entre_aceitos": {"frac": round(f / ac, 3) if ac else None, "ic95": wilson(f, ac) if ac else None},
                  "seg_medio": round(sum(r["sistemas"][s]["seg"] for r in rs) / max(1, len(rs)), 2)})
        if s.startswith("SH4-"):
            x["execucoes_reais_media"] = round(sum(r["execucoes_reais"][s] for r in rs) / max(1, len(rs)), 1)
            x["proposto_correto@300"] = int(sum(r["sistemas"][s]["proposto_correto"]["b300"] for r in rs))
        x["por_celula@300"] = {c: "%d/%d" % (sum(suc(r, s) for r in rs if r["celula"] == c), sum(1 for r in rs if r["celula"] == c))
                               for c in sorted({r["celula"] for r in rs})}
        x["por_variante@300"] = {v: "%d/%d" % (sum(suc(r, s) for r in rs if r.get("variante") == v), sum(1 for r in rs if r.get("variante") == v))
                                 for v in sorted({r.get("variante") for r in rs if r.get("variante")})}
        out[s] = x
    return out


def diag_pos(regs):
    out = {}
    for k in sorted({x[5:] for r in regs for x in r if x.startswith("cob4_")}):
        out[k] = resumo_pos([r["cob4_" + k] for r in regs if "cob4_" + k in r])
    return out


def gates_dev(ra, rr):
    G = {}
    G["G2"] = {"RK29_menos_CE29": dif(ra, "RK29", "CE29")}
    d = G["G2"]["RK29_menos_CE29"]["agregado"]
    G["G2"]["passa"] = d["dif_pp"] >= G2_GANHO and d["ic95"][0] > 0
    g3 = {}
    for c in sorted({r["celula"] for r in rr}):
        rs = [r for r in rr if r["celula"] == c]
        g3[c] = pool(rs, lambda r, s: suc(r, nm("RK29")(s)) - suc(r, nm("BASE")(s)))
    G["G3"] = {"por_familia": g3, "passa": all(v["ic95"][0] >= G3_MARGEM for v in g3.values())}
    todos = ra + rr
    d4 = {s: comparar_fa(todos, nm("RK29")(s), nm("BASE")(s)) for s in SEMENTES}
    ek, eb = fa_entre(todos, nm("RK29")), fa_entre(todos, nm("BASE"))
    G["G4"] = {"fa_por_tarefa_menos_BASE": d4, "fa_entre_aceitos": {"RK29": ek, "BASE": eb, "CE29": fa_entre(todos, nm("CE29"))},
               "passa_i": all(v["ic95"][1] <= G4_MARGEM for v in d4.values()),
               "passa_ii": ek["frac"] is not None and eb["frac"] is not None and ek["frac"] <= eb["frac"]}
    G["G4"]["passa"] = G["G4"]["passa_i"] and G["G4"]["passa_ii"]
    G["primeiro_reprovado"] = next((g for g in ("G2", "G3", "G4") if not G[g]["passa"]), None)
    return G


def comparacoes(regs):
    out = {}
    for a_, b_ in (("RK29", "CE29"), ("RK29", "BASE"), ("CE29", "BASE"), ("RK29", "A0"), ("CE29", "A0"), ("BASE", "A0")):
        out["%s−%s" % (a_, b_)] = dif(regs, a_, b_)
    for g in GERADORES:
        for c in ("centro", "N0", "C0"):
            out["%s−%s" % (g, c)] = pool(regs, lambda r, s, g=g, c=c: suc(r, nm(g)(s)) - suc(r, c))
    return out


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        ra, rr = _ler_aval("dev_alvo"), _ler_aval("retencao")
        if not ra or not rr:
            raise SystemExit("faltam avaliações de dev")
        R["gates"] = gates_dev(ra, rr)
        R["tabelas"] = {"dev_alvo": tabela(ra), "retencao": tabela(rr)}
        R["por_grupo"] = {g: tabela([r for r in ra if r["grupo"] == g]) for g in ("trio_novo", "trio_treino", "par_mapa")}
        R["por_grupo_dif"] = {g: {k: dif([r for r in ra if r["grupo"] == g], *k.split("−")) for k in ("RK29−CE29", "RK29−BASE", "CE29−BASE")}
                              for g in ("trio_novo", "trio_treino", "par_mapa")}
        R["comparacoes"] = {"dev_alvo": comparacoes(ra), "retencao": comparacoes(rr)}
        R["diag_posicao_oracle"] = diag_pos(ra)
        _gravar_json("analise_dev.json", R["gates"])
        nome = "analise_dev_completa.json"
    else:
        rc, ri = _ler_aval("teste_alvo"), _ler_aval("teste_in")
        if not rc or not ri:
            raise SystemExit("faltam avaliações do holdout")
        R["tabelas"] = {"teste_alvo": tabela(rc), "teste_in": tabela(ri)}
        b, c = dif(rc, "RK29", "BASE"), dif(rc, "RK29", "CE29")
        ii = {cel: pool([r for r in ri if r["celula"] == cel], lambda r, s: suc(r, nm("RK29")(s)) - suc(r, nm("BASE")(s)))
              for cel in sorted({r["celula"] for r in ri})}
        R["G5"] = {"RK29_menos_BASE": b, "RK29_menos_CE29": c, "teste_in_RK29_menos_BASE_por_familia": ii,
                   "passa_base": b["agregado"]["dif_pp"] >= G5_BASE and b["agregado"]["ic95"][0] > 0,
                   "passa_ce": c["agregado"]["dif_pp"] >= G5_CE and c["agregado"]["ic95"][0] > 0,
                   "passa_in": all(v["ic95"][0] >= G5_IN for v in ii.values())}
        R["G5"]["passa"] = R["G5"]["passa_base"] and R["G5"]["passa_ce"] and R["G5"]["passa_in"]
        R["por_celula_dif"] = {cel: {k: dif([r for r in rc if r["celula"] == cel], *k.split("−")) for k in ("RK29−CE29", "RK29−BASE", "CE29−BASE")}
                               for cel in sorted({r["celula"] for r in rc})}
        R["comparacoes"] = {"teste_alvo": comparacoes(rc), "teste_in": comparacoes(ri)}
        R["fa"] = {p: {"por_tarefa_RK29_menos_BASE": {s: comparar_fa(rg, nm("RK29")(s), nm("BASE")(s)) for s in SEMENTES},
                       "entre_aceitos": {g: fa_entre(rg, nm(g)) for g in GERADORES}} for p, rg in (("teste_alvo", rc), ("teste_in", ri))}
        R["diag_posicao_oracle"] = diag_pos(rc)
        nome = "analise_teste.json"
    _gravar_json(nome, R)
    print(json.dumps({k: R[k] for k in R if k in ("gates", "G5")}, indent=1, ensure_ascii=False)[:20000])


def cmd_congelar(a):
    av = _json("analise_dev.json")
    if av is None or av.get("primeiro_reprovado") is not None:
        raise SystemExit("recusado: G2–G4 não passaram; o holdout não é gerado")
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2]] + [GEN_BASE[s] for s in SEMENTES] + \
        [ger_path(b, s) for b in BRACOS for s in SEMENTES] + \
        [os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt") for k in (1, 2)] + [os.path.join(C24.E21, "cont.json")] + \
        [os.path.join(DADOS, p + ".jsonl") for p in ("cur29", "cur_val29", "dev_alvo", "retencao")] + \
        [os.path.join(BASE, x) for x in ("c0.json", "analise_dev.json")] + \
        sorted(f for f in glob.glob(os.path.join(rot_path(1), "s*.parte*.json")) if ".smoke" not in f)
    _gravar_json("congelado.json", {"hashes": {p: _sha(p) for p in arqs}})
    print("congelado: %d arquivos" % len(arqs))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_cur", "c0", "dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("rotulos"); p.add_argument("--semente", type=int, choices=SEMENTES, required=True)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1)
    p.add_argument("--limite", type=int, default=0); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("treinar"); p.add_argument("--braco", choices=BRACOS, required=True)
    p.add_argument("--semente", type=int, choices=SEMENTES, required=True)
    p.add_argument("--passos", type=int, default=PASSOS); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("diag_cur"); p.add_argument("--limite", type=int, default=0); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()

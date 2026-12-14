"""E28 (docs/avaliacao/E28.md): busca sobre programas completos com o mesmo orçamento, sem retreino.

Modelos congelados do E27: gerador SFT27-s{1,2,3} (sistema) e BASE = E26 S-s{1,2,3} (baseline principal). Nada é treinado.

  python -m lia_neural.e28_cli calibrar --parte P --partes N [--limite k]   # C1, só dados consumidos do E27
  python -m lia_neural.e28_cli c1                                            # escolha da busca X (ou parada)
  python -m lia_neural.e28_cli dados_dev                                     # dev_alvo + retencao (sementes novas)
  python -m lia_neural.e28_cli c0
  python -m lia_neural.e28_cli avaliar --particao P [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e28_cli analisar --fase dev|teste
  python -m lia_neural.e28_cli congelar
  python -m lia_neural.e28_cli dados_teste                                   # holdout, só depois do congelamento
"""
import argparse, glob, json, os, random, resource, time

from . import e24_cli as C24
from . import e26_cli as C26
from . import e27_cli as C27

HOME = C24.HOME
BASE = os.environ.get("LIA_E28_BASE") or os.path.join(HOME, "e28")
DADOS = os.path.join(BASE, "dados")
E27 = os.path.join(HOME, "e27")
SEMENTES = (1, 2, 3)
A = C26.A
GERADORES = ("BASE", "SFT27")
GER_PATH = {"BASE": C27.GEN_BASE, "SFT27": {s: os.path.join(E27, "SFT27-s%d" % s, "modelo.pt") for s in SEMENTES}}
LAMBDA_H, M_H, R_H = C24.LAMBDA_H, C24.M_H, C24.R_H

SEM_DEV, SEM_TESTE = 28001, 28003
N_DEV_TRIO, N_DEV_RET, N_DEV_PAR, N_DEV_IN = 10, 10, 6, 6
N_TESTE_TRIO, N_TESTE_RET, N_TESTE_PAR, N_TESTE_IN = 12, 12, 4, 6

BUSCAS = ("SH4", "SH4m8", "SH4m16", "BFex", "BFdens", "S4", "RND")
CANDIDATAS = ("SH4m8", "SH4m16", "BFex", "BFdens")
COM_SEQ = ("BFex", "BFdens", "RND")
C1_MIN = 3.0                                    # escolhida − SH4 (pp, agregado) no C1 para seguir
G1_GANHO = 5.0
G2_MARGEM = -5.0
G3_MARGEM = 5.0
G4_GANHO, G4_MARGEM = 10.0, -5.0

REPO = C24.REPO
CODIGO = ["lia_neural/e28_cli.py", "lia_neural/e28_busca.py", "lia_neural/e28_monitor.py", "lia_neural/e28_diag_e27.py",
          "lia_neural/e28_sinal.py", "lia_neural/e27_cli.py", "lia_neural/e27_tarefas.py", "lia_neural/e26_tarefas.py",
          "lia_neural/e26_cli.py", "lia_neural/e25_fluxo.py", "lia_neural/e24_fluxo.py", "lia_neural/e24_cli.py",
          "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py", "../testes/modelo_proprio/teste_e28.py",
          "../docs/avaliacao/E28_resource_budget.md"]

ler, _sha, wilson = C24.ler, C24._sha, C24.wilson
_boot = C26._e23()._boot_itens


def _json(nome):
    p = os.path.join(BASE, nome)
    return json.load(open(p)) if os.path.exists(p) else None


def _gravar_json(nome, x):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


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


def _vistos():
    ps = C27._anteriores() + sorted(glob.glob(os.path.join(E27, "dados", "*.jsonl"))) + sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))
    return {" ".join(t["tokens"]) for p in sorted(set(ps)) for t in ler(p)}


def _treino():
    """todo dado de TREINO já visto pelos geradores (o SFT27 viu tudo isto; o BASE, até o E26)"""
    return C27._treino_ant() + [os.path.join(E27, "dados", "curriculo.jsonl"), os.path.join(E27, "dados", "cur_ctl.jsonl")]


# ------------------------------------------------------------------ buscas
def buscar(nome, v, ex, p, o1, b1, m, sem):
    from . import e28_busca as Z
    if nome == "SH4":
        return Z.sh4(v, ex, p, o1, b1, ("gen", m), LAMBDA_H, M_H, R_H, semente=sem)
    if nome.startswith("SH4m"):
        return Z.sh4(v, ex, p, o1, b1, ("gen", m), LAMBDA_H, int(nome[4:]), R_H, semente=sem)
    if nome == "S4":
        return Z.s4(v, ex, p, o1, b1, m, semente=sem)
    if nome == "RND":
        return Z.aleatoria(v, ex, p, o1, b1, m, semente=sem)
    if nome in ("BFex", "BFdens"):
        return Z.melhor_primeiro(v, ex, p, o1, b1, ("gen", m), nome[2:], semente=sem)
    raise ValueError(nome)


def semente_busca(nome, g, s):
    return "SH4-%s-s%d" % (g, s) if nome == "SH4" else "%s-%s-s%d" % (nome, g, s)


def rodar_busca(t, nome, g, s, v, ex, p, o1, b1, m):
    """-> registro do sistema: níveis do 1º aceite, execuções, tempo, aceitos com correção (proposto_correto) e sequência"""
    from . import e22_busca as B
    t0 = time.time()
    x, aceitos, seq = buscar(nome, v, ex, p, o1, b1, m, semente_busca(nome, g, s))
    x["seg"] = round(time.time() - t0, 2)
    ok = [bool(B.correto(t, toks)) for _n, toks in aceitos]
    x["aceitos"] = [[n, o] for (n, _toks), o in zip(aceitos, ok)]
    x["proposto_correto"] = {"b%d" % o: any(o_ for (n, o_) in x["aceitos"] if n <= o) for o in B.ORCAMENTOS}
    if nome in COM_SEQ:
        x["seq"] = seq
    return x


def _ordens(t, mods):
    from . import e22_busca as B
    rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
    ords = {k: B.ordem_esbocos(t, ("pecas", mods["divp"][k]), rr) for k in (1, 2)}
    on = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
    return ords, on


def _preparar(v, ordem):
    from . import e22_busca as B
    for ch in B._esbocos(v, ordem, B.S_ESBOCOS, None):
        v.de(ch)


# ------------------------------------------------------------------ C1: calibração em dados consumidos do E27
def tarefas_calib():
    ts = []
    for p in ("dev_alvo", "teste_alvo"):
        ts += [dict(t, particao_e27=p) for t in ler(os.path.join(E27, "dados", p + ".jsonl"))]
    return ts


def _regs_e27():
    out = {}
    for p in ("dev_alvo", "teste_alvo"):
        for f in sorted(glob.glob(os.path.join(E27, "aval", p + ".parte*.json"))):
            for r in json.load(open(f))["registros"]:
                out[r["id"]] = r
    return out


def cmd_calibrar(a):
    import torch
    from . import e16_runtime as R, e22_busca as B, e25_fluxo as F
    R.instalar_sigterm()
    torch.set_num_threads(a.threads)
    dst = os.path.join(BASE, "c1", "parte%d%s.json" % (a.parte, ".smoke%d" % a.limite if a.limite else ""))
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    mods = C27._carregar(["SFT27"])
    e27 = _regs_e27()
    ts = tarefas_calib()[a.parte::a.partes][:a.limite or None]
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        t1 = time.time()
        ords, _on = _ordens(t, mods)
        ex = B.Executor(t)
        reg = {"id": t["id"], "celula": t["celula_e26"], "particao_e27": t["particao_e27"], "sistemas": {}}
        for s in SEMENTES:
            m = mods["G"]["SFT27"][s]
            o1, b1 = ords[A[s]]
            v = F.Vista(F.Fluxo(m, t), "f4")
            _preparar(v, o1)
            p = B.Pontuadores(v)
            for nome in BUSCAS:
                reg["sistemas"]["%s-SFT27-s%d" % (nome, s)] = rodar_busca(t, nome, "SFT27", s, v, ex, p, o1, b1, m)
            e = e27[t["id"]]["sistemas"]["SH4-SFT27-s%d" % s]["b300"]
            n = reg["sistemas"]["SH4-SFT27-s%d" % s]["b300"]
            reg.setdefault("reproduz", {})[s] = e == n
        reg["seg_total"] = round(time.time() - t1, 1)
        regs.append(reg)
        print("%d/%d %.0fs (%.0fs) rss %d MB reproduz %s" % (i + 1, len(ts), time.time() - t0, reg["seg_total"],
                                                             resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
                                                             all(reg["reproduz"].values())), flush=True)
    json.dump({"parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
               "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "registros": regs}, open(dst, "w"))
    os.chmod(dst, 0o444)


def suc(r, s, nivel="b300"):
    return float(r["sistemas"][s][nivel]["sucesso"])


def fa(r, s):
    x = r["sistemas"][s]["b300"]
    return float(x["aceitou"] and not x["sucesso"])


def pool(regs, f):
    """média por tarefa nas 3 sementes de f(r, s), bootstrap estratificado por célula"""
    return _boot([(r["celula"], sum(f(r, s) for s in SEMENTES) / len(SEMENTES)) for r in regs])


def comparar(regs, a, b):
    return _boot([(r["celula"], suc(r, a) - suc(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]])


def comparar_fa(regs, a, b):
    return _boot([(r["celula"], fa(r, a) - fa(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]])


def fa_entre(regs, nm):
    ac = sum(r["sistemas"][nm(s)]["b300"]["aceitou"] for r in regs for s in SEMENTES)
    return {"falsos": int(sum(fa(r, nm(s)) for r in regs for s in SEMENTES)), "aceitos": ac,
            "frac": round(sum(fa(r, nm(s)) for r in regs for s in SEMENTES) / ac, 4) if ac else None}


def tabela_c1(regs):
    out = {"n_tarefas": len(regs), "reproducao_sh4": "%d/%d" % (sum(all(r["reproduz"].values()) for r in regs), len(regs)),
           "sistemas": {}}
    for nome in BUSCAS:
        nm = lambda s, nome=nome: "%s-SFT27-s%d" % (nome, s)
        out["sistemas"][nome] = {
            "sucesso@300_por_semente": [int(sum(suc(r, nm(s)) for r in regs)) for s in SEMENTES],
            "sucesso@100_por_semente": [int(sum(suc(r, nm(s), "b100") for r in regs)) for s in SEMENTES],
            "proposto_correto@300": int(sum(r["sistemas"][nm(s)]["proposto_correto"]["b300"] for r in regs for s in SEMENTES)),
            "fa_entre_aceitos": fa_entre(regs, nm),
            "seg_medio": round(sum(r["sistemas"][nm(s)]["seg"] for r in regs for s in SEMENTES) / (3 * len(regs)), 2),
            "menos_SH4": pool(regs, lambda r, s, nm=nm: suc(r, nm(s)) - suc(r, "SH4-SFT27-s%d" % s)) if nome != "SH4" else None,
            "por_particao_e27": {p: int(sum(suc(r, nm(s)) for r in regs if r["particao_e27"] == p for s in SEMENTES))
                                 for p in ("dev_alvo", "teste_alvo")}}
    tot = {n: sum(out["sistemas"][n]["sucesso@300_por_semente"]) for n in CANDIDATAS}
    esc = max(CANDIDATAS, key=lambda n: (tot[n], -CANDIDATAS.index(n)))
    d = out["sistemas"][esc]["menos_SH4"]
    out["escolhida"] = esc
    out["escolhida_menos_SH4"] = d
    out["passa"] = d is not None and d["dif_pp"] >= C1_MIN
    out["escolha"] = esc if out["passa"] else None
    return out


def cmd_c1(a):
    fs = sorted(f for f in glob.glob(os.path.join(BASE, "c1", "parte*.json")) if ".smoke" not in f)
    regs = [r for f in fs for r in json.load(open(f))["registros"]]
    if len(regs) != len(tarefas_calib()):
        raise SystemExit("C1 incompleto: %d/%d tarefas" % (len(regs), len(tarefas_calib())))
    out = tabela_c1(regs)
    _gravar_json("c1.json", out)
    print(json.dumps(out, indent=1, ensure_ascii=False))


def escolha():
    c1 = _json("c1.json")
    return c1["escolha"] if c1 else None


# ------------------------------------------------------------------ dados
def _gerar_alvo(r, cel, n, vistos, nome, grupo, ret_aninhado=False):
    ts, info = C27._gerar(r, cel, "simples", n, vistos, nome, ret_aninhado=ret_aninhado)
    for t in ts:
        t["grupo"] = grupo
        t["corpo"] = cel[0]
    return ts, info


def _gerar_in(r, f, n, vistos, nome):
    ts, info = C27._gerar_in(r, f, n, vistos, nome)
    for t in ts:
        t["grupo"] = "in"
        t["corpo"] = t["celula_e26"].split("+")[0]
    return ts, info


def _particoes(r, n_trio, n_ret, n_par, n_in, vistos, nome_alvo, nome_in):
    from . import e26_tarefas as F, e27_tarefas as G
    man = {}
    alvo = []
    for cel in F.CEL_TESTE:
        x, info = _gerar_alvo(r, cel, n_trio, vistos, nome_alvo, "trio"); alvo += x
        man["%s|trio|%s" % (nome_alvo, F.nome(cel))] = info
    for cel in G.ALVO_A:
        x, info = _gerar_alvo(r, cel, n_ret, vistos, nome_alvo, "ret_aninhado", ret_aninhado=True); alvo += x
        man["%s|ret_aninhado|%s" % (nome_alvo, F.nome(cel))] = info
    for cel in G.ALVO:
        x, info = _gerar_alvo(r, cel, n_par, vistos, nome_alvo, "par"); alvo += x
        man["%s|par|%s" % (nome_alvo, F.nome(cel))] = info
    ind = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, n_in, vistos, nome_in); ind += x
        man["%s|%s" % (nome_in, x[0]["celula_e26"])] = info
    return {nome_alvo: alvo, nome_in: ind}, man


def _dup(ts):
    tr = {" ".join(t["tokens"]) for p in _treino() for t in ler(p)}
    return sum(" ".join(t["tokens"]) in tr for t in ts)


def cmd_dados_dev(a):
    if escolha() is None:
        raise SystemExit("recusado: C1 não escolheu busca (ou não rodou); o dev não é gerado")
    r = random.Random(SEM_DEV)
    parts, man = _particoes(r, N_DEV_TRIO, N_DEV_RET, N_DEV_PAR, N_DEV_IN, _vistos(), "dev_alvo", "retencao")
    out = {"grupos": man, "particoes": {}, "duplicatas_com_treino": {k: _dup(v) for k, v in parts.items()}}
    for k, v in parts.items():
        out["particoes"][k] = _gravar(k, v)
    json.dump(out, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("particoes", "duplicatas_com_treino")}, indent=1))


def cmd_c0(a):
    """(a) tamanhos registrados; (b) nenhuma duplicata por tokens com treino nem com dados anteriores (garantido na geração
    pelo conjunto `vistos`; recontado contra o treino); (c) nenhuma célula-trio em dado de treino; nenhum retorno profundo
    com o acumulador em célula FA-A de treino"""
    from . import e26_tarefas as F, e27_tarefas as G
    ra, rr = ler(os.path.join(DADOS, "dev_alvo.jsonl")), ler(os.path.join(DADOS, "retencao.jsonl"))
    n_esp = len(F.CEL_TESTE) * N_DEV_TRIO + len(G.ALVO_A) * N_DEV_RET + len(G.ALVO) * N_DEV_PAR
    a_ok = len(ra) == n_esp and len(rr) == len(F.FAM_RET) * N_DEV_IN
    b = {"dev_alvo": _dup(ra), "retencao": _dup(rr)}
    tr = C27.contar_celulas(_treino())
    trios = {F.nome(c) for c in F.CEL_TESTE}
    vaz = {p: {k: v for k, v in c.items() if k in trios} for p, c in tr.items()}
    fa_a = {F.nome(c) for c in G.ALVO_A + G.RESERVA[:1]}
    ret = {}
    for p in _treino():
        n = sum(1 for t in ler(p) if (lambda c: c is not None and F.nome(c) in fa_a)(G.celula_de(t["tokens"])) and C27._ret_profundo(t["tokens"]))
        if n:
            ret[os.path.relpath(p, HOME)] = n
    out = {"tamanhos": {"dev_alvo": len(ra), "esperado": n_esp, "retencao": len(rr)}, "a_passa": a_ok,
           "duplicatas_com_treino": b, "b_passa": not any(b.values()),
           "trios_em_treino": vaz, "ret_profundo_fa_a_em_treino": ret, "c_passa": not any(vaz.values()) and not ret,
           "grupos_dev_alvo": {g: sum(1 for t in ra if t["grupo"] == g) for g in ("trio", "ret_aninhado", "par")}}
    out["passa"] = out["a_passa"] and out["b_passa"] and out["c_passa"]
    _gravar_json("c0.json", out)
    print(json.dumps(out, indent=1, ensure_ascii=False))


def _congelamento_ok():
    cg = _json("congelado.json")
    if cg is None:
        return "sem congelamento"
    for p, h in cg["hashes"].items():
        if not os.path.exists(p) or _sha(p) != h:
            return "hash diferente do congelado: " + p
    return None


def cmd_dados_teste(a):
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    parts, man = _particoes(r, N_TESTE_TRIO, N_TESTE_RET, N_TESTE_PAR, N_TESTE_IN, _vistos(), "teste_alvo", "teste_in")
    out = {"grupos": man, "particoes": {}, "duplicatas_com_treino": {k: _dup(v) for k, v in parts.items()}}
    for k, v in parts.items():
        out["particoes"][k] = _gravar(k, v)
    json.dump(out, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("particoes", "duplicatas_com_treino")}, indent=1))


# ------------------------------------------------------------------ avaliação
def avaliar_tarefa(t, mods, X):
    """Por semente s (ordem dos esboços: DIV-P da linhagem A[s], como no E27): A0-s (E18, F2, estática);
    para g em BASE e SFT27: SH4-g-s e X-g-s; só SFT27: S4-SFT27-s e RND-SFT27-s. Uma vez: centro, N0, C0 (como no E27)."""
    from . import e20_busca as S20, e22_busca as B, e22_fluxo as F22, e25_fluxo as F
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["celula_e26"], "grupo": t.get("grupo"),
           "corpo": t.get("corpo"), "sistemas": {}}
    fl = F22.Fluxo(mods["e18"][1], t)
    ex = B.Executor(t)
    p2 = B.Pontuadores(fl)
    listas = {"%s-s%d" % (g, s): F.Fluxo(mods["G"][g][s], t) for g in GERADORES for s in SEMENTES}
    ords, (on, bn) = _ordens(t, mods)
    t1 = time.time()
    reg["cob"] = F22.cobertura(fl, "cands")
    for k, v in listas.items():
        reg["cob4_" + k] = F.cobertura_pos(v, "f4")              # oracle com vazamento: só diagnóstico (E28.md §6)
    reg["seg_cob"] = round(time.time() - t1, 2)
    vis = {k: F.Vista(v, "f4") for k, v in listas.items()}
    pts = {k: B.Pontuadores(v) for k, v in vis.items()}
    t1 = time.time()
    for k, v in vis.items():
        _preparar(v, ords[A[int(k[-1])]][0])
    _preparar(vis["BASE-s1"], ords[1][0]); _preparar(vis["BASE-s1"], on)
    reg["seg_f4_prep"] = round(time.time() - t1, 2)

    def rodar(nome, fn_):
        t2 = time.time()
        x = fn_()
        x["seg"] = round(time.time() - t2, 2)
        reg["sistemas"][nome] = x

    for s in SEMENTES:
        o1, b1 = ords[A[s]]
        g18 = mods["e18"][A[s]]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, p2, o1, b1, "gen", g18, semente="A0-s%d" % s))
        for g in GERADORES:
            k = "%s-s%d" % (g, s)
            m = mods["G"][g][s]
            buscas = ["SH4", X] + (["S4", "RND"] if g == "SFT27" else [])
            for nome in buscas:
                reg["sistemas"]["%s-%s-s%d" % (nome, g, s)] = rodar_busca(t, nome, g, s, vis[k], ex, pts[k], o1, b1, m)
    o1, b1 = ords[1]
    rodar("centro", lambda: B.estatica(vis["BASE-s1"], ex, pts["BASE-s1"], o1, b1, "centro", None, semente="centro"))
    rodar("N0", lambda: B.estatica(vis["BASE-s1"], ex, pts["BASE-s1"], on, bn, "cont", mods["cont"], semente="N0"))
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
    X = escolha()
    if X is None:
        raise SystemExit("recusado: C1 não escolheu busca")
    os.makedirs(os.path.join(BASE, "aval"), exist_ok=True)
    suf = "" if a.partes == 1 else ".parte%d" % a.parte
    dst = os.path.join(BASE, "aval", a.particao + suf + (".smoke%d" % a.limite if a.limite else "") + ".json")
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    if a.arquivo is None:
        if a.particao.startswith("teste"):
            m = _congelamento_ok()
            if m:
                raise SystemExit("recusado: " + m)
            if not os.path.exists(os.path.join(DADOS, "manifesto_teste.json")):
                raise SystemExit("recusado: holdout não gerado")
        else:
            c0 = _json("c0.json")
            if not c0 or not c0["passa"]:
                raise SystemExit("recusado: C0 não passou ou não calculado")
        if not os.path.exists(os.path.join(DADOS, a.particao + ".jsonl")):
            raise SystemExit("recusado: partição %s não gerada" % a.particao)
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = C27._carregar(["SFT27"])
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        t = dict(t)
        t.setdefault("celula_e26", t.get("celula"))
        if a.arquivo:
            t["particao"] = a.particao
        regs.append(avaliar_tarefa(t, mods, X))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "busca_X": X,
           "segundos": round(time.time() - t0, 1), "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
           "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"))
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise
def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def tabela(regs):
    out = {}
    for s in sorted({s for r in regs for s in r["sistemas"]}):
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"sucesso@%d" % o: int(sum(r["sistemas"][s]["b%d" % o]["sucesso"] for r in rs)) for o in (10, 50, 100, 300)}
        x["n"] = len(rs)
        ac = sum(r["sistemas"][s]["b300"]["aceitou"] for r in rs)
        f = int(sum(fa(r, s) for r in rs))
        x.update({"aceitos": ac, "falsos_aceites": f,
                  "fa_por_tarefa": {"frac": round(f / max(1, len(rs)), 3), "ic95": wilson(f, len(rs))},
                  "fa_entre_aceitos": {"frac": round(f / ac, 3) if ac else None, "ic95": wilson(f, ac) if ac else None},
                  "seg_medio": round(sum(r["sistemas"][s]["seg"] for r in rs) / max(1, len(rs)), 2)})
        if "proposto_correto" in rs[0]["sistemas"][s]:
            x["proposto_correto@300"] = int(sum(r["sistemas"][s]["proposto_correto"]["b300"] for r in rs))
        x["por_grupo@300"] = {g: "%d/%d" % (sum(suc(r, s) for r in rs if r["grupo"] == g), sum(1 for r in rs if r["grupo"] == g))
                              for g in sorted({r["grupo"] for r in rs})}
        x["por_celula@300"] = {c: "%d/%d" % (sum(suc(r, s) for r in rs if r["celula"] == c), sum(1 for r in rs if r["celula"] == c))
                               for c in sorted({r["celula"] for r in rs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    """oracle com vazamento (esboço da referência e referência nos outros buracos): diagnóstico, não gate"""
    out = {"n": len(regs), "F2_E18": sum(r["cob"]["cob_eq"] for r in regs)}
    for k in sorted({x[5:] for r in regs for x in r if x.startswith("cob4_")}):
        out[k] = {"F4_oracle": sum(r["cob4_" + k]["cob_eq"] for r in regs),
                  "por_grupo": {g: "%d/%d" % (sum(r["cob4_" + k]["cob_eq"] for r in regs if r["grupo"] == g),
                                              sum(1 for r in regs if r["grupo"] == g)) for g in sorted({r["grupo"] for r in regs})}}
    return out


def gates_dev(ra, rr, X):
    XS = lambda s: "%s-SFT27-s%d" % (X, s)
    SH = lambda s: "SH4-SFT27-s%d" % s
    SB = lambda s: "SH4-BASE-s%d" % s
    G = {}
    agg = pool(ra, lambda r, s: suc(r, XS(s)) - suc(r, SH(s)))
    ps = {s: comparar(ra, XS(s), SH(s)) for s in SEMENTES}
    G["G1"] = {"agregado": agg, "por_semente": ps,
               "passa": agg is not None and agg["dif_pp"] >= G1_GANHO and agg["ic95"][0] > 0 and all(v["dif_pp"] > 0 for v in ps.values())}
    g2 = {}
    for f in sorted({r["celula"] for r in rr}):
        rs = [r for r in rr if r["celula"] == f]
        g2[f] = {"menos_SH4_SFT27": pool(rs, lambda r, s: suc(r, XS(s)) - suc(r, SH(s))),
                 "menos_SH4_BASE": pool(rs, lambda r, s: suc(r, XS(s)) - suc(r, SB(s)))}
    G["G2"] = {"por_familia": g2, "passa": all(v["menos_SH4_SFT27"]["ic95"][0] >= G2_MARGEM and v["menos_SH4_BASE"]["ic95"][0] >= G2_MARGEM
                                               for v in g2.values())}
    todos = ra + rr
    d = {s: comparar_fa(todos, XS(s), SH(s)) for s in SEMENTES}
    ex_, sh_ = fa_entre(todos, XS), fa_entre(todos, SH)
    G["G3"] = {"fa_por_tarefa_menos_SH4": d, "fa_entre_aceitos": {"X": ex_, "SH4_SFT27": sh_, "SH4_BASE": fa_entre(todos, SB)},
               "passa_i": all(v["ic95"][1] <= G3_MARGEM for v in d.values()),
               "passa_ii": ex_["frac"] is not None and sh_["frac"] is not None and ex_["frac"] <= sh_["frac"]}
    G["G3"]["passa"] = G["G3"]["passa_i"] and G["G3"]["passa_ii"]
    G["primeiro_reprovado"] = next((g for g in ("G1", "G2", "G3") if not G[g]["passa"]), None)
    return G


def comparacoes(regs, X):
    out = {}
    for s in SEMENTES:
        u = "%s-SFT27-s%d" % (X, s)
        for v in ("SH4-SFT27-s%d" % s, "SH4-BASE-s%d" % s, "%s-BASE-s%d" % (X, s), "S4-SFT27-s%d" % s, "RND-SFT27-s%d" % s,
                  "A0-s%d" % s, "centro", "N0", "C0"):
            out["%s−%s" % (u, v)] = comparar(regs, u, v)
        out["SH4-SFT27-s%d−SH4-BASE-s%d" % (s, s)] = comparar(regs, "SH4-SFT27-s%d" % s, "SH4-BASE-s%d" % s)
    out["agregado|X_SFT27−SH4_BASE"] = pool(regs, lambda r, s: suc(r, "%s-SFT27-s%d" % (X, s)) - suc(r, "SH4-BASE-s%d" % s))
    out["agregado|X_BASE−SH4_BASE"] = pool(regs, lambda r, s: suc(r, "%s-BASE-s%d" % (X, s)) - suc(r, "SH4-BASE-s%d" % s))
    out["agregado|SH4_SFT27−SH4_BASE"] = pool(regs, lambda r, s: suc(r, "SH4-SFT27-s%d" % s) - suc(r, "SH4-BASE-s%d" % s))
    return out


def cmd_analisar(a):
    X = escolha()
    R = {"fase": a.fase, "busca_X": X}
    if a.fase == "dev":
        ra, rr = _ler_aval("dev_alvo"), _ler_aval("retencao")
        if not ra or not rr:
            raise SystemExit("faltam avaliações de dev")
        R["gates"] = gates_dev(ra, rr, X)
        R["tabelas"] = {"dev_alvo": tabela(ra), "retencao": tabela(rr)}
        R["por_grupo"] = {g: tabela([r for r in ra if r["grupo"] == g]) for g in ("trio", "ret_aninhado", "par")}
        R["cobertura_oracle"] = {"dev_alvo": cobertura_tab(ra), "retencao": cobertura_tab(rr)}
        R["comparacoes"] = {"dev_alvo": comparacoes(ra, X), "retencao": comparacoes(rr, X)}
        _gravar_json("analise_dev.json", {"busca_X": X, **R["gates"]})
        nome = "analise_dev_completa.json"
    else:
        rc, ri = _ler_aval("teste_alvo"), _ler_aval("teste_in")
        if not rc or not ri:
            raise SystemExit("faltam avaliações do holdout")
        XS = lambda s: "%s-SFT27-s%d" % (X, s)
        vb = pool(rc, lambda r, s: suc(r, XS(s)) - suc(r, "SH4-BASE-s%d" % s))
        ps = {s: comparar(rc, XS(s), "SH4-BASE-s%d" % s) for s in SEMENTES}
        vs = pool(rc, lambda r, s: suc(r, XS(s)) - suc(r, "SH4-SFT27-s%d" % s))
        vi = pool(ri, lambda r, s: suc(r, XS(s)) - suc(r, "SH4-BASE-s%d" % s))
        R["G4"] = {"alvo_menos_SH4_BASE": vb, "por_semente_menos_SH4_BASE": ps, "alvo_menos_SH4_SFT27": vs, "in_menos_SH4_BASE": vi,
                   "passa": vb["dif_pp"] >= G4_GANHO and vb["ic95"][0] > 0 and all(v["dif_pp"] > 0 for v in ps.values())
                   and vs["ic95"][0] > 0 and vi["ic95"][0] >= G4_MARGEM}
        R["tabelas"] = {"teste_alvo": tabela(rc), "teste_in": tabela(ri)}
        R["por_grupo"] = {g: tabela([r for r in rc if r["grupo"] == g]) for g in ("trio", "ret_aninhado", "par")}
        R["cobertura_oracle"] = {"teste_alvo": cobertura_tab(rc), "teste_in": cobertura_tab(ri)}
        R["comparacoes"] = {"teste_alvo": comparacoes(rc, X), "teste_in": comparacoes(ri, X)}
        todos = rc + ri
        R["fa"] = {"por_tarefa_menos_SH4_BASE": {s: comparar_fa(todos, XS(s), "SH4-BASE-s%d" % s) for s in SEMENTES},
                   "por_tarefa_menos_SH4_SFT27": {s: comparar_fa(todos, XS(s), "SH4-SFT27-s%d" % s) for s in SEMENTES},
                   "entre_aceitos": {"X": fa_entre(todos, XS), "SH4_SFT27": fa_entre(todos, lambda s: "SH4-SFT27-s%d" % s),
                                     "SH4_BASE": fa_entre(todos, lambda s: "SH4-BASE-s%d" % s)}}
        nome = "analise_teste.json"
    _gravar_json(nome, R)
    print(json.dumps({k: R[k] for k in R if k in ("busca_X", "gates", "G4")}, indent=1, ensure_ascii=False)[:15000])


def cmd_congelar(a):
    av = _json("analise_dev.json")
    if av is None or av.get("primeiro_reprovado") is not None:
        raise SystemExit("recusado: G1–G3 não passaram; o holdout não é gerado")
    from . import e24_cli as C24_
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [C24_.CKPT18[1], C24_.CKPT18[2]] + \
        [GER_PATH[g][s] for g in GERADORES for s in SEMENTES] + \
        [os.path.join(C24_.E21, "divp-s%d" % k, "modelo.pt") for k in (1, 2)] + [os.path.join(C24_.E21, "cont.json")] + \
        [os.path.join(DADOS, p + ".jsonl") for p in ("dev_alvo", "retencao")] + \
        [os.path.join(BASE, x) for x in ("c1.json", "c0.json", "analise_dev.json")]
    _gravar_json("congelado.json", {"busca_X": av["busca_X"], "hashes": {p: _sha(p) for p in arqs}})
    print(json.dumps({"busca_X": av["busca_X"], "arquivos": len(arqs)}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("c1", "dados_dev", "c0", "congelar", "dados_teste"):
        sp.add_parser(n)
    p = sp.add_parser("calibrar"); p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1)
    p.add_argument("--limite", type=int, default=0); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()

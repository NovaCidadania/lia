"""E27 (docs/avaliacao/E27.md): currículo escalado nas famílias-alvo, checagem de ambiguidade entre aceitos (V), falsos
aceites em duas métricas; 3 sementes; sem RFT e sem roteador.

  python -m lia_neural.e27_cli dados_cur                     # curriculo, cur_ctl, cur_val
  python -m lia_neural.e27_cli c0                            # gate de dados (antes de qualquer treino)
  python -m lia_neural.e27_cli treinar --braco SFT27|Sctl --semente S
  python -m lia_neural.e27_cli dados_dev                     # dev_alvo, dev_ood, retencao (depois dos 6 treinos)
  python -m lia_neural.e27_cli avaliar --particao P [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e27_cli analisar --fase dev|teste
  python -m lia_neural.e27_cli congelar                      # exige C2–C7
  python -m lia_neural.e27_cli dados_teste                   # teste_alvo, teste_in (depois do congelamento)
"""
import argparse, glob, json, os, random, resource, time

from . import e24_cli as C24
from . import e26_cli as C26

BASE = os.environ.get("LIA_E27_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e27")
DADOS = os.path.join(BASE, "dados")
HOME = C24.HOME
E26 = os.path.join(HOME, "e26")
CKPT18, DADOS18 = C24.CKPT18, C24.DADOS18
SEMENTES = (1, 2, 3)
A = C26.A                                     # linhagem (E18, DIV-P) de cada semente, como no E26
GEN_BASE = {s: os.path.join(E26, "S-s%d" % s, "modelo.pt") for s in SEMENTES}       # BASE = E26 S-s
SEM_CUR, SEM_DEV, SEM_TESTE = 27000, 27001, 27003
N_BASE, N_CTL = 40, 88
N_ALVO_VAR = {1: 150, 3: 50, 4: 40}           # tarefas por variante numa célula-alvo, pelo número de variantes da célula
N_EXTRA_VAR = 15
N_VAL_BASE, N_VAL_ALVO, N_VAL_EXTRA = 2, 2, 1
N_DEV_A_CEL, N_DEV_B_PAR, N_OOD, N_RET = 18, 2, 4, 10
N_TESTE_RES, N_TESTE_RET, N_TESTE_IN = 15, 15, 8
N_EX_CUR = 6930                               # exemplos de currículo por treino (= E26 S-s1)
PASSOS = 2000
C0_MIN_ABS, C0_MIN_ABS_VAR = 5, 2
C2_MIN, C2_IC_MIN, C3_MARGEM, C5_GANHO, C6_MARGEM, C7_MARGEM, C8_GANHO, C8_MARGEM = 25.0, 15.0, -5.0, 5.0, -5.0, 5.0, 5.0, -5.0
LAMBDA_H, M_H, R_H = C24.LAMBDA_H, C24.M_H, C24.R_H
BRACOS = ("SFT27", "Sctl")
REPO = C24.REPO
CODIGO = ["lia_neural/e27_cli.py", "lia_neural/e27_tarefas.py", "lia_neural/e27_amb.py", "lia_neural/e27_diag_e26.py",
          "lia_neural/e26_tarefas.py", "lia_neural/e26_treino.py", "lia_neural/e26_cli.py", "lia_neural/e25_rft.py",
          "lia_neural/e25_fluxo.py", "lia_neural/e24_cli.py", "lia_neural/e23_tarefas.py", "lia_neural/e22_fluxo.py",
          "lia_neural/e22_busca.py", "../testes/modelo_proprio/teste_e27.py", "../docs/avaliacao/E27_resource_budget.md"]

ler, _sha, wilson = C24.ler, C24._sha, C24.wilson
comparar, _boot = C26.comparar, C26._e23()._boot_itens


def ger_path(braco, s):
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


def _gravar_json(nome, x, forcar=False):
    p = os.path.join(BASE, nome)
    if os.path.exists(p) and not forcar:
        raise SystemExit("recusado: %s existe" % p)
    os.makedirs(BASE, exist_ok=True)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


def _treino_ant():
    """dados de TREINO anteriores: E18 treino, E24 treino_novo, E25 pool, E26 curriculo (o BASE já os viu)"""
    return C26._treino_ant() + [os.path.join(E26, "dados", "curriculo.jsonl")]


def _anteriores():
    """todos os dados anteriores (treino e avaliação E18–E26) e as partições do E27 já gravadas"""
    return C26._anteriores() + sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))


def _vistos():
    return {" ".join(t["tokens"]) for p in _anteriores() for t in ler(p)}


def contar_celulas(paths):
    from . import e26_tarefas as F, e27_tarefas as G
    out = {}
    for p in paths:
        c = {}
        for t in ler(p):
            x = G.celula_de(t["tokens"])
            if x is not None:
                c[F.nome(x)] = c.get(F.nome(x), 0) + 1
        out[os.path.relpath(p, HOME)] = c
    return out


def _gerar(r, cel, var, n, vistos, nome, ret_aninhado=False):
    from . import e26_tarefas as F, e27_tarefas as G
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = G.criar(r, cel, var, r.choice([0, 1]), vistos, ret_aninhado)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s %s (%d/%d)" % (nome, F.nome(cel), var, len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot, "abstratas": len({F.abstrata(t["tokens"]) for t in ts})}


def _gerar_in(r, f, n, vistos, nome):
    ts, info = C26._gerar_in(r, f, n, vistos, nome)
    for t in ts:
        t["familia_alvo"] = None; t["variante"] = None
    return ts, info


def _chave(cel, var):
    from . import e26_tarefas as F
    return "%s|%s" % (F.nome(cel), var)


def cmd_dados_cur(a):
    from . import e26_tarefas as F, e27_tarefas as G
    r = random.Random(SEM_CUR)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}}
    cur, ctl, val = [], [], []

    def grupo(cel, var, n, nv, destino):
        x, info = _gerar(r, cel, var, n + nv, vistos, "curriculo")
        for t in x[n:]:
            t["particao"] = "cur_val"
        destino += x[:n]; val.extend(x[n:])
        info["abstratas_curriculo"] = len({F.abstrata(t["tokens"]) for t in x[:n]})
        man["grupos"][_chave(cel, var)] = info
    for cel in G.CEL_BASE:
        grupo(cel, "simples", N_BASE, N_VAL_BASE, cur)
    for cel in G.ALVO:
        vs = G.variantes(cel)
        for var in vs:
            grupo(cel, var, N_ALVO_VAR[len(vs)], N_VAL_ALVO, cur)
    for cel in G.VAR_EXTRA:
        for var in ("composta", "aninhada"):
            grupo(cel, var, N_EXTRA_VAR, N_VAL_EXTRA, cur)
    for cel in G.CEL_BASE:
        x, info = _gerar(r, cel, "simples", N_CTL, vistos, "cur_ctl")
        ctl += x
        man["grupos"]["cur_ctl|" + _chave(cel, "simples")] = info
    man["abstratas_por_celula_alvo"] = {F.nome(c): len({F.abstrata(t["tokens"]) for t in cur if t["celula_e26"] == F.nome(c)})
                                        for c in G.ALVO}
    man["particoes"]["curriculo"] = _gravar("curriculo", cur)
    man["particoes"]["cur_ctl"] = _gravar("cur_ctl", ctl)
    man["particoes"]["cur_val"] = _gravar("cur_val", val)
    json.dump(man, open(os.path.join(DADOS, "manifesto_cur.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "abstratas_por_celula_alvo")}, indent=1))


def _ret_profundo(toks):
    """retorno final com profundidade ≥ 2 e o acumulador dentro (traço do ret_aninhado)"""
    from . import e24_tarefas as F24
    tr = F24.tracos(toks)
    return bool(tr and tr["prof_ret"] is not None and tr["prof_ret"] >= 2 and tr["ret_arit"])


def cmd_c0(a):
    """(a) cada célula-alvo com as tarefas registradas, ≥ 5 subestruturas e ≥ 2 por variante; (b) as 27 células de ordem ≤ 1
    presentes; (c) nenhuma célula de dev_ood nem reservada ao holdout em dado de treino, e nenhum retorno profundo
    (ret_aninhado) nas células FA-A de treino"""
    from . import e26_tarefas as F, e27_tarefas as G
    man = json.load(open(os.path.join(DADOS, "manifesto_cur.json")))
    cur = ler(os.path.join(DADOS, "curriculo.jsonl"))
    ctl = os.path.join(DADOS, "cur_ctl.jsonl")
    abs_cel = man["abstratas_por_celula_alvo"]
    abs_var = {k: v["abstratas_curriculo"] for k, v in man["grupos"].items() if not k.startswith("cur_ctl|")}
    n_ok = all(sum(1 for t in cur if t["celula_e26"] == F.nome(c)) >= 150 for c in G.ALVO)
    a_ok = n_ok and all(v >= C0_MIN_ABS for v in abs_cel.values()) and \
        all(abs_var[_chave(c, v)] >= C0_MIN_ABS_VAR for c in G.ALVO for v in G.variantes(c))
    pres = {F.nome(c): sum(1 for t in cur if t["celula_e26"] == F.nome(c)) for c in G.CEL_BASE}
    b_ok = all(v >= N_BASE for v in pres.values())
    trein = _treino_ant() + [os.path.join(DADOS, "curriculo.jsonl"), ctl]
    tr = contar_celulas(trein)
    proib = {F.nome(c) for c in G.CEL_OOD + G.RESERVA}
    vaz = {p: {k: v for k, v in c.items() if k in proib} for p, c in tr.items()}
    fa_a = {F.nome(c) for c in G.ALVO_A + G.RESERVA[:1]}
    ret = {}
    for p in trein:
        n = sum(1 for t in ler(p) if (lambda c: c is not None and F.nome(c) in fa_a)(G.celula_de(t["tokens"])) and _ret_profundo(t["tokens"]))
        if n:
            ret[os.path.relpath(p, HOME)] = n
    c_ok = not any(vaz.values()) and not ret
    out = {"tarefas_por_celula_alvo_ok": n_ok, "abstratas_por_celula_alvo": abs_cel, "abstratas_por_grupo": abs_var, "a_passa": a_ok,
           "celulas_base_no_curriculo": pres, "b_passa": b_ok, "proibidas_em_treino": vaz, "ret_profundo_fa_a_em_treino": ret,
           "c_passa": c_ok, "celulas_por_arquivo_de_treino": tr}
    out["passa"] = a_ok and b_ok and c_ok
    _gravar_json("c0.json", out)
    print(json.dumps({k: out[k] for k in ("a_passa", "b_passa", "c_passa", "passa", "abstratas_por_celula_alvo",
                                          "ret_profundo_fa_a_em_treino")}, indent=1, ensure_ascii=False))


def _exige_c0():
    c0 = _json("c0.json")
    if not c0 or not c0["passa"]:
        raise SystemExit("recusado: C0 (dados) não passou ou não calculado")


def pares_curriculo(ts, semente, n=N_EX_CUR):
    """[(tarefa, referência)] com n exemplos: passadas completas embaralhadas sobre as tarefas, a última truncada"""
    r = random.Random(semente)
    out = []
    while len(out) < n:
        x = list(ts); r.shuffle(x)
        out += [(t, t["tokens"]) for t in x[:n - len(out)]]
    return out


def cmd_treinar(a):
    from . import e18_modelo as M, e18_contrato as K, e25_rft as RF, e26_treino as Tr
    _exige_c0()
    saida = os.path.dirname(ger_path(a.braco, a.semente))
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    fonte = "curriculo" if a.braco == "SFT27" else "cur_ctl"
    pares = pares_curriculo(ler(os.path.join(DADOS, fonte + ".jsonl")), 27100 + a.semente)
    base = ler(os.path.join(DADOS18, "treino.jsonl")) + ler(os.path.join(HOME, "e24", "dados", "treino_novo.jsonl"))
    pool = ler(os.path.join(HOME, "e25", "dados", "pool.jsonl"))
    ex_tr = M.exemplos_treino(base, a.semente) + RF.exemplos([(t, t["tokens"]) for t in pool], 1000 + a.semente) + \
        RF.exemplos(pares, a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS18, "val_id.jsonl"))],
            "cur_val_ref": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "cur_val.jsonl"))]}
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"braco": a.braco, "semente": a.semente, "pid": os.getpid(), "inicial": GEN_BASE[a.semente], "fonte": fonte,
                  "exemplos_replay": len(ex_tr) - len(pares), "exemplos_curriculo": len(pares),
                  "tarefas_curriculo": len({t["id"] for t, _ in pares})}))
    meta = Tr.continuar(saida, GEN_BASE[a.semente], ex_tr, vals, semente=27000 + a.semente, passos=a.passos, threads=a.threads, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


def bracos_treinados():
    return [b for b in BRACOS if all(os.path.exists(ger_path(b, s)) for s in SEMENTES)]


# ------------------------------------------------------------------ dev / teste
def _dup_treino(ts):
    tr = {" ".join(t["tokens"]) for p in _treino_ant() + [os.path.join(DADOS, x + ".jsonl") for x in ("curriculo", "cur_ctl", "cur_val")]
          for t in ler(p)}
    return sum(" ".join(t["tokens"]) in tr for t in ts)


def cmd_dados_dev(a):
    from . import e26_tarefas as F, e27_tarefas as G
    _exige_c0()
    if bracos_treinados() != list(BRACOS):
        raise SystemExit("recusado: braços não treinados")
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}}
    ts = []
    for cel in G.ALVO_A:
        vs = G.variantes(cel)
        for var in vs:
            x, info = _gerar(r, cel, var, N_DEV_A_CEL // len(vs), vistos, "dev_alvo")
            man["grupos"]["dev_alvo|" + _chave(cel, var)] = info; ts += x
    for cel in G.ALVO_B:
        for var in G.variantes(cel):
            x, info = _gerar(r, cel, var, N_DEV_B_PAR, vistos, "dev_alvo")
            man["grupos"]["dev_alvo|" + _chave(cel, var)] = info; ts += x
    cur_abs = {F.abstrata(t["tokens"]) for t in ler(os.path.join(DADOS, "curriculo.jsonl"))}
    for t in ts:
        t["abstrata_nova"] = F.abstrata(t["tokens"]) not in cur_abs
    dev = {"dev_alvo": ts}
    ts = []
    for cel in G.CEL_OOD:
        x, info = _gerar(r, cel, "simples", N_OOD, vistos, "dev_ood")
        man["grupos"]["dev_ood|" + _chave(cel, "simples")] = info; ts += x
    dev["dev_ood"] = ts
    ts = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, N_RET, vistos, "retencao")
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
    from . import e26_tarefas as F, e27_tarefas as G
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    man = {"particoes": {}, "grupos": {}}
    ts = []
    for cel in G.RESERVA:
        x, info = _gerar(r, cel, "simples", N_TESTE_RES, vistos, "teste_alvo")
        man["grupos"]["teste_alvo|" + _chave(cel, "simples")] = info; ts += x
    for cel in G.ALVO_A:
        x, info = _gerar(r, cel, "simples", N_TESTE_RET, vistos, "teste_alvo", ret_aninhado=True)
        man["grupos"]["teste_alvo|" + _chave(cel, "simples") + "|ret_aninhado"] = info; ts += x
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
def _carregar(bracos):
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    return {"e18": {k: Rk._modelo(CKPT18[k]) for k in (1, 2)},
            "G": {**{"BASE": {s: Rk._modelo(GEN_BASE[s]) for s in SEMENTES}},
                  **{b: {s: Rk._modelo(ger_path(b, s)) for s in SEMENTES} for b in bracos}},
            "divp": {k: pecas(os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt")) for k in (1, 2)},
            "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
            "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(C24.E21, "cont.json")))["N0"], lam=0.0))}


def _diag_aceito(t, toks):
    """diagnósticos de um programa aceito (não reprovam nada): adequação (mutantes do candidato) e conformidade estrutural"""
    from . import e20_tarefas as E, e27_diag_e26 as G
    rej, mot = G.filtro_mutacao(t, toks)
    return {"mutante_sobrevive": rej, "tipo_mutante": mot, "esboco_igual_ref": E.esboco_de_tokens(toks) == E.esboco_de_tokens(t["tokens"])}


def avaliar_tarefa(t, mods, bracos):
    """Por semente s: A0-s (E18 da linhagem A[s], F2, estática); SH4-B-s para B em BASE (E26 S-s), SFT27 e (só dev_alvo) Sctl,
    cada um com a lista F4 e a pontuação do próprio gerador, busca contínua (E27.md §2); os sistemas com V (Vabs, Vmaj) são
    lidos da mesma execução. Uma vez: centro, N0, C0 (lista do BASE-1). Ordem dos esboços: DIV-P da linhagem A[s]."""
    from . import e20_busca as S20, e22_busca as B, e22_fluxo as F22, e25_fluxo as F, e27_amb as V
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["celula_e26"], "ordem": t.get("ordem"),
           "familia_alvo": t.get("familia_alvo"), "variante": t.get("variante"), "abstrata_nova": t.get("abstrata_nova"),
           "sistemas": {}, "aceitos": {}, "diag": {}}
    bs = ["BASE", "SFT27"] + (["Sctl"] if t["particao"] == "dev_alvo" and "Sctl" in bracos else [])
    fl = F22.Fluxo(mods["e18"][1], t)
    listas = {"%s-s%d" % (b, s): F.Fluxo(mods["G"][b][s], t) for b in bs for s in SEMENTES}
    ex = B.Executor(t)
    p2 = B.Pontuadores(fl)
    t1 = time.time()
    reg["cob"] = F22.cobertura(fl, "cands")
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

    for s in SEMENTES:
        o1, b1 = ords[A[s]]
        g18 = mods["e18"][A[s]]
        rodar("A0-s%d" % s, lambda: B.estatica(fl, ex, p2, o1, b1, "gen", g18, semente="A0-s%d" % s))
        for b in bs:
            k = "%s-s%d" % (b, s)
            m = mods["G"][b][s]
            t2 = time.time()
            x, aceitos, info = V.iterativa_continua(vis[k], ex, pts[k], o1, b1, ("gen", m), LAMBDA_H, M_H, R_H, semente="SH4-" + k)
            x["seg"] = round(time.time() - t2, 2)
            x["continuacao"] = info
            reg["sistemas"]["SH4-" + k] = x
            reg["aceitos"]["SH4-" + k] = aceitos
            for regra in V.REGRAS:
                t3 = time.time()
                y = V.resultado_v(t, aceitos, regra, info["execucoes"])
                y["top1"] = x["top1"]; y["seg"] = round(x["seg"] + time.time() - t3, 2)
                reg["sistemas"]["SH4-%sV%s-s%d" % (b, regra, s)] = y
            if aceitos:
                reg["diag"]["SH4-" + k] = _diag_aceito(t, aceitos[0][1])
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
    reg["sistemas"]["C0"]["top1"] = None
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
    bracos = bracos_treinados()
    if "SFT27" not in bracos:
        raise SystemExit("recusado: SFT27 não treinado")
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar(bracos)
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        t = dict(t)
        t.setdefault("celula_e26", t.get("familia_e25", t.get("celula")))
        if a.arquivo:
            t["particao"] = a.particao
        regs.append(avaliar_tarefa(t, mods, bracos))
        print("%d/%d %.0fs (%.1fs) rss %d MB" % (i + 1, len(ts), time.time() - t0, regs[-1]["seg_total"],
                                                 resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    out = {"particao": a.particao, "parte": a.parte, "partes": a.partes, "n": len(regs), "segundos": round(time.time() - t0, 1),
           "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "bracos": bracos, "fonte": src, "registros": regs}
    json.dump(out, open(dst, "w"), indent=1)
    os.chmod(dst, 0o444)
    print(json.dumps({k: out[k] for k in ("particao", "n", "segundos", "rss_max_mb")}))


# ------------------------------------------------------------------ análise
def _ler_aval(p):
    fs = sorted(glob.glob(os.path.join(BASE, "aval", p + ".json")) + glob.glob(os.path.join(BASE, "aval", p + ".parte*.json")))
    fs = [f for f in fs if ".smoke" not in f]
    return [r for f in fs for r in json.load(open(f))["registros"]] if fs else None


def suc(r, s):
    return float(r["sistemas"][s]["b300"]["sucesso"])


def fa(r, s):
    x = r["sistemas"][s]["b300"]
    return float(x["aceitou"] and not x["sucesso"])


def regra_v():
    """regra do V escolhida no C1 (E27.md §5); None = sem V"""
    from . import e27_amb as V
    c1 = json.load(open(os.path.join(V.SAIDA, "c1.json")))
    return c1["escolha"]


def nome_sis(b, s, regra):
    if b == "A0":
        return "A0-s%d" % s
    return "SH4-%sV%s-s%d" % (b, regra, s) if regra else "SH4-%s-s%d" % (b, s)


def tabela(regs):
    out = {}
    for s in sorted({s for r in regs for s in r["sistemas"]}):
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"sucesso@%d" % o: sum(r["sistemas"][s]["b%d" % o]["sucesso"] for r in rs) for o in (10, 50, 100, 300)}
        x["n"] = len(rs)
        ac = sum(r["sistemas"][s]["b300"]["aceitou"] for r in rs)
        f = sum(fa(r, s) for r in rs)
        x.update({"aceitos": ac, "falsos_aceites": int(f),
                  "fa_por_tarefa": {"frac": round(f / max(1, len(rs)), 3), "ic95": wilson(int(f), len(rs))},
                  "fa_entre_aceitos": {"frac": round(f / ac, 3) if ac else None, "ic95": wilson(int(f), ac) if ac else None},
                  "abstencoes": sum(r["sistemas"][s]["b300"].get("abstencao", False) for r in rs),
                  "seg_medio": round(sum(r["sistemas"][s]["seg"] for r in rs) / max(1, len(rs)), 2)})
        x["por_celula@300"] = {c: "%d/%d" % (sum(suc(r, s) for r in rs if r["celula"] == c), sum(1 for r in rs if r["celula"] == c))
                               for c in sorted({r["celula"] for r in rs})}
        x["por_variante@300"] = {v: "%d/%d" % (sum(suc(r, s) for r in rs if r.get("variante") == v), sum(1 for r in rs if r.get("variante") == v))
                                 for v in sorted({r.get("variante") for r in rs if r.get("variante")})}
        out[s] = x
    return out


def cobertura_tab(regs):
    out = {"n": len(regs), "F2_E18": sum(r["cob"]["cob_eq"] for r in regs)}
    for k in sorted({x[5:] for r in regs for x in r if x.startswith("cob4_")}):
        rs = [r for r in regs if "cob4_" + k in r]
        out[k] = {"F4": sum(r["cob4_" + k]["cob_eq"] for r in rs), "n": len(rs),
                  "por_celula": {c: "%d/%d" % (sum(r["cob4_" + k]["cob_eq"] for r in rs if r["celula"] == c),
                                               sum(1 for r in rs if r["celula"] == c)) for c in sorted({r["celula"] for r in rs})}}
    return out


def pool(regs, f):
    """média por tarefa nas 3 sementes de f(r, s), bootstrap estratificado por célula"""
    return _boot([(r["celula"], sum(f(r, s) for s in SEMENTES) / len(SEMENTES)) for r in regs])


def comparar_fa(regs, a, b):
    return _boot([(r["celula"], fa(r, a) - fa(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]])


def fa_entre(regs, nm):
    ac = sum(r["sistemas"][nm(s)]["b300"]["aceitou"] for r in regs for s in SEMENTES)
    return round(sum(fa(r, nm(s)) for r in regs for s in SEMENTES) / ac, 4) if ac else None


def gates_dev(ra, ro, rr, regra):
    X = lambda s: nome_sis("SFT27", s, regra)
    Bs = lambda s: nome_sis("BASE", s, regra)
    A0 = lambda s: "A0-s%d" % s
    G = {}
    fam = {f: [r for r in ra if r["familia_alvo"] == f] for f in ("FA-A", "FA-B")}
    c2 = {f: {"media_ic": pool(rs, lambda r, s: suc(r, X(s))), "por_semente": [round(100 * sum(suc(r, X(s)) for r in rs) / len(rs), 1) for s in SEMENTES],
              "BASE": pool(rs, lambda r, s: suc(r, Bs(s)))} for f, rs in fam.items()}
    G["C2"] = {"familias": c2, "passa": all(v["media_ic"]["dif_pp"] >= C2_MIN and v["media_ic"]["ic95"][0] >= C2_IC_MIN for v in c2.values())}
    c3 = {}
    for f in sorted({r["celula"] for r in rr}):
        rs = [r for r in rr if r["celula"] == f]
        c3[f] = pool(rs, lambda r, s: suc(r, X(s)) - suc(r, Bs(s)))
    G["C3"] = {"por_familia": c3, "passa": all(v["ic95"][0] >= C3_MARGEM for v in c3.values())}
    c4 = {f: {"agregado": pool(rs, lambda r, s: suc(r, X(s)) - suc(r, Bs(s))),
              "por_semente": {s: comparar(rs, X(s), Bs(s)) for s in SEMENTES}} for f, rs in fam.items()}
    G["C4"] = {"familias": c4, "passa": all(v["agregado"]["ic95"][0] > 0 and all(x["dif_pp"] > 0 for x in v["por_semente"].values())
                                            for v in c4.values())}
    c5 = {s: comparar(ro, X(s), A0(s)) for s in SEMENTES}
    G["C5"] = {"por_semente": c5, "passa": all(v["dif_pp"] >= C5_GANHO and v["ic95"][0] > 0 for v in c5.values())}
    c6 = {s: comparar(rr, X(s), A0(s)) for s in SEMENTES}
    G["C6"] = {"por_semente": c6, "passa": all(v["ic95"][0] >= C6_MARGEM for v in c6.values())}
    todos = ra + ro + rr
    d = {s: comparar_fa(todos, X(s), Bs(s)) for s in SEMENTES}
    ex, eb = fa_entre(todos, X), fa_entre(todos, Bs)
    G["C7"] = {"fa_por_tarefa_menos_BASE": d, "fa_entre_aceitos": {"sistema": ex, "BASE": eb, "A0": fa_entre(todos, A0)},
               "passa_i": all(v["ic95"][1] <= C7_MARGEM for v in d.values()), "passa_ii": ex is not None and eb is not None and ex <= eb}
    G["C7"]["passa"] = G["C7"]["passa_i"] and G["C7"]["passa_ii"]
    G["primeiro_reprovado"] = next((g for g in ("C2", "C3", "C4", "C5", "C6", "C7") if not G[g]["passa"]), None)
    return G


def cmd_analisar(a):
    R = {"fase": a.fase}
    regra = regra_v()
    R["regra_v"] = regra
    if a.fase == "dev":
        ra, ro, rr = _ler_aval("dev_alvo"), _ler_aval("dev_ood"), _ler_aval("retencao")
        if not ra or not ro or not rr:
            raise SystemExit("faltam avaliações de dev")
        R["gates"] = gates_dev(ra, ro, rr, regra)
        R["gates_sem_v"] = gates_dev(ra, ro, rr, None) if regra else None
        R["cobertura"] = {p: cobertura_tab(rg) for p, rg in (("dev_alvo", ra), ("dev_ood", ro), ("retencao", rr))}
        R["tabelas"] = {p: tabela(rg) for p, rg in (("dev_alvo", ra), ("dev_ood", ro), ("retencao", rr))}
        R["dev_alvo_abstrata_nova"] = tabela([r for r in ra if r.get("abstrata_nova")])
        R["atribuicao"] = {"SFT27_menos_Sctl": {s: comparar(ra, "SH4-SFT27-s%d" % s, "SH4-Sctl-s%d" % s) for s in SEMENTES},
                           "SFT27_menos_Sctl_agregado": pool(ra, lambda r, s: suc(r, "SH4-SFT27-s%d" % s) - suc(r, "SH4-Sctl-s%d" % s))}
        R["comparacoes"] = {}
        for p, rg in (("dev_alvo", ra), ("dev_ood", ro), ("retencao", rr)):
            for s in SEMENTES:
                for u in (nome_sis("SFT27", s, regra), nome_sis("SFT27", s, None), nome_sis("BASE", s, None)):
                    for v in ("A0-s%d" % s, "centro", "N0", "C0", nome_sis("BASE", s, regra)):
                        if u != v:
                            R["comparacoes"]["%s|%s−%s" % (p, u, v)] = comparar(rg, u, v)
        R["diag_aceitos"] = {}
        for s in SEMENTES:
            for b in ("BASE", "SFT27"):
                k = "SH4-%s-s%d" % (b, s)
                ls = [(r["diag"][k], r["sistemas"][k]["b300"]["sucesso"]) for r in ra + ro + rr if k in r["diag"] and r["sistemas"][k]["b300"]["aceitou"]]
                R["diag_aceitos"][k] = {"aceitos": len(ls),
                                        "falsos_com_mutante_sobrevivente": sum(d["mutante_sobrevive"] for d, ok in ls if not ok),
                                        "corretos_com_mutante_sobrevivente": sum(d["mutante_sobrevive"] for d, ok in ls if ok),
                                        "falsos_esboco_diferente": sum(not d["esboco_igual_ref"] for d, ok in ls if not ok),
                                        "corretos_esboco_diferente": sum(not d["esboco_igual_ref"] for d, ok in ls if ok)}
        _gravar_json("analise_dev.json", {"regra_v": regra, **R["gates"]})
        nome = "analise_dev_completa.json"
    else:
        rc, ri = _ler_aval("teste_alvo"), _ler_aval("teste_in")
        X = lambda s: nome_sis("SFT27", s, regra)
        R["tabelas"] = {"teste_alvo": tabela(rc), "teste_in": tabela(ri)}
        R["cobertura"] = {"teste_alvo": cobertura_tab(rc), "teste_in": cobertura_tab(ri)}
        ca = {s: comparar(rc, X(s), "A0-s%d" % s) for s in SEMENTES}
        ci = {s: comparar(ri, X(s), "A0-s%d" % s) for s in SEMENTES}
        R["C8"] = {"teste_alvo": ca, "teste_in": ci,
                   "passa": all(v["dif_pp"] >= C8_GANHO and v["ic95"][0] > 0 for v in ca.values()) and all(v["ic95"][0] >= C8_MARGEM for v in ci.values())}
        R["menos_BASE"] = {p: {s: comparar(rg, X(s), nome_sis("BASE", s, regra)) for s in SEMENTES} for p, rg in (("teste_alvo", rc), ("teste_in", ri))}
        R["fa"] = {p: {"por_tarefa_menos_BASE": {s: comparar_fa(rg, X(s), nome_sis("BASE", s, regra)) for s in SEMENTES},
                       "entre_aceitos": {"sistema": fa_entre(rg, X), "BASE": fa_entre(rg, lambda s: nome_sis("BASE", s, regra))}}
                   for p, rg in (("teste_alvo", rc), ("teste_in", ri))}
        nome = "analise_teste.json"
    _gravar_json(nome, R)
    print(json.dumps({k: R[k] for k in R if k in ("regra_v", "gates", "C8")}, indent=1, ensure_ascii=False)[:15000])


def cmd_congelar(a):
    av = _json("analise_dev.json")
    if av is None or av.get("primeiro_reprovado") is not None:
        raise SystemExit("recusado: C2–C7 não passaram; o holdout não é gerado")
    from . import e27_amb as V
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2]] + [GEN_BASE[s] for s in SEMENTES] + \
        [ger_path(b, s) for b in BRACOS for s in SEMENTES] + \
        [os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt") for k in (1, 2)] + [os.path.join(C24.E21, "cont.json")] + \
        [os.path.join(DADOS, p + ".jsonl") for p in ("curriculo", "cur_ctl", "cur_val", "dev_alvo", "dev_ood", "retencao")] + \
        [os.path.join(BASE, x) for x in ("c0.json", "analise_dev.json")] + [os.path.join(V.SAIDA, "c1.json")]
    _gravar_json("congelado.json", {"regra_v": av["regra_v"], "hashes": {p: _sha(p) for p in arqs}})
    print(json.dumps({"regra_v": av["regra_v"]}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_cur", "c0", "dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("treinar"); p.add_argument("--braco", choices=BRACOS, required=True)
    p.add_argument("--semente", type=int, choices=SEMENTES, required=True)
    p.add_argument("--passos", type=int, default=PASSOS); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("avaliar"); p.add_argument("--particao", required=True); p.add_argument("--threads", type=int, default=2)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--limite", type=int, default=0)
    p.add_argument("--arquivo", default=None, help="só smoke: avaliar tarefas de outro arquivo (dados já consumidos)")
    p = sp.add_parser("analisar"); p.add_argument("--fase", choices=["dev", "teste"], required=True)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()

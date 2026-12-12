"""E26 (docs/avaliacao/E26.md): currículo combinatório por células retidas, RFT contra SFT com a mesma exposição,
retenção e duas métricas de falsos aceites; 3 sementes.

  python -m lia_neural.e26_cli dados_cur                                    # currículo (ordem ≤ 1) e cur_val
  python -m lia_neural.e26_cli c0                                           # gate de dados (antes de qualquer treino)
  python -m lia_neural.e26_cli amostrar --semente S --conjunto curriculo|cur_val [--parte i --partes n]
  python -m lia_neural.e26_cli verificador --semente S                      # C1: falsos positivos do verificador do RFT
  python -m lia_neural.e26_cli treinar --braco R|S --semente S
  python -m lia_neural.e26_cli dados_dev                                    # dev_comb (ordem 2) e retencao
  python -m lia_neural.e26_cli avaliar --particao P [--parte i --partes n] [--limite k] [--arquivo F]
  python -m lia_neural.e26_cli analisar --fase dev|teste
  python -m lia_neural.e26_cli congelar                                     # exige C2, C3 e C5
  python -m lia_neural.e26_cli dados_teste                                  # teste_comb (ordem 3) e teste_in
"""
import argparse, glob, json, os, random, resource, time

from . import e24_cli as C24

BASE = os.environ.get("LIA_E26_BASE") or os.path.expanduser("~/.lia/modelo-proprio/e26")
DADOS = os.path.join(BASE, "dados")
AMOSTRAS = os.path.join(BASE, "amostras")
HOME = C24.HOME
E25 = os.path.join(HOME, "e25")
CKPT18, DADOS18 = C24.CKPT18, C24.DADOS18
SEMENTES = (1, 2, 3)
A = {1: 1, 2: 2, 3: 1}                     # linhagem de partida de cada semente (s3 parte da mesma de s1; muda só a semente do E26)
GEN_BASE = {s: os.path.join(E25, "S2-s%d" % A[s], "modelo.pt") for s in SEMENTES}     # E25 S2 (controle SFT, 2 rodadas)
N_CUR, N_CUR_VAL, N_DEV, N_RET, N_TESTE_COMB, N_TESTE_IN = 60, 6, 7, 7, 15, 8
SEM_CUR, SEM_DEV, SEM_TESTE = 26000, 26001, 26003
PASSOS = 2000
N_INDEP = 3000
C0_MIN_ABS, C1_FP_MAX, C2_MIN, C3_MARGEM, C3_QUEDA_FAM, C5_MARGEM, C6_GANHO, C7_MARGEM = 3, 0.02, 0.25, -5.0, 25.0, 5.0, 5.0, -5.0
LAMBDA_H, M_H, R_H = C24.LAMBDA_H, C24.M_H, C24.R_H
BRACOS = ("S", "R")
REPO = C24.REPO
CODIGO = ["lia_neural/e26_tarefas.py", "lia_neural/e26_treino.py", "lia_neural/e26_cli.py", "lia_neural/e25_rft.py",
          "lia_neural/e25_fluxo.py", "lia_neural/e25_cli.py", "lia_neural/e24_fluxo.py", "lia_neural/e24_cli.py",
          "lia_neural/e23_tarefas.py", "lia_neural/e22_fluxo.py", "lia_neural/e22_busca.py",
          "../testes/modelo_proprio/teste_e26.py", "../docs/avaliacao/E26_resource_budget.md"]

ler, _sha, wilson = C24.ler, C24._sha, C24.wilson


def _e23():
    from . import e23_cli as C
    return C


def comparar(regs, a, b):
    return _e23().comparar(regs, a, b)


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


def _gravar_json(nome, x):
    p = os.path.join(BASE, nome)
    if os.path.exists(p):
        raise SystemExit("recusado: %s existe" % p)
    json.dump(x, open(p, "w"), indent=1, ensure_ascii=False)
    os.chmod(p, 0o444)


def _treino_ant():
    """dados de TREINO anteriores (replay): E18 treino, E24 treino_novo, E25 pool"""
    return [os.path.join(DADOS18, "treino.jsonl"), os.path.join(HOME, "e24", "dados", "treino_novo.jsonl"),
            os.path.join(E25, "dados", "pool.jsonl")]


def _anteriores():
    """todos os dados anteriores (treino e avaliação de E18–E25) e as partições do E26 já gravadas"""
    return C24._anteriores(True) + sorted(glob.glob(os.path.join(E25, "dados", "*.jsonl"))) + \
        sorted(glob.glob(os.path.join(DADOS, "*.jsonl")))


def _vistos():
    return {" ".join(t["tokens"]) for p in _anteriores() for t in ler(p)}


def contar_celulas(paths):
    from . import e26_tarefas as F
    out = {}
    for p in paths:
        c = {}
        for t in ler(p):
            x = F.celula_de(t["tokens"])
            if x is not None:
                c[F.nome(x)] = c.get(F.nome(x), 0) + 1
        out[os.path.relpath(p, HOME)] = c
    return out


def _gerar(r, cel, n, vistos, nome):
    from . import e26_tarefas as F
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = F.criar(r, cel, r.choice([0, 1]), vistos)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, F.nome(cel), len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot,
                "abstratas": len({F.abstrata(t["tokens"]) for t in ts})}


def _gerar_in(r, f, n, vistos, nome):
    from . import e20_tarefas as E, e26_tarefas as F
    ts, tent, mot = [], 0, {}
    while len(ts) < n and tent < n * 3000:
        tent += 1
        t, m = F.criar_in(r, f, r.choice([0, 1]), vistos)
        if t:
            vistos.add(" ".join(t["tokens"]))
            t["particao"] = nome; t["celula_e26"] = E.nome_familia(*f); t["ordem"] = None
            ts.append(t)
        else:
            mot[m] = mot.get(m, 0) + 1
    if len(ts) < n:
        raise SystemExit("geração insuficiente %s %s (%d/%d)" % (nome, f, len(ts), n))
    return ts, {"tarefas": len(ts), "tentativas": tent, "descartes": mot}


def cmd_dados_cur(a):
    from . import e26_tarefas as F
    r = random.Random(SEM_CUR)
    vistos = _vistos()
    man = {"particoes": {}, "celulas": {}}
    cur, val = [], []
    for cel in F.CEL_TREINO:
        x, info = _gerar(r, cel, N_CUR + N_CUR_VAL, vistos, "curriculo")
        for t in x[N_CUR:]:
            t["particao"] = "cur_val"
        cur += x[:N_CUR]; val += x[N_CUR:]
        info["abstratas_curriculo"] = len({F.abstrata(t["tokens"]) for t in x[:N_CUR]})
        man["celulas"][F.nome(cel)] = info
    man["particoes"]["curriculo"] = _gravar("curriculo", cur)
    man["particoes"]["cur_val"] = _gravar("cur_val", val)
    json.dump(man, open(os.path.join(DADOS, "manifesto_cur.json"), "w"), indent=1)
    print(json.dumps(man["particoes"], indent=1))


def cmd_c0(a):
    """gate de dados: (a) cada célula de treino com N_CUR tarefas e ≥ C0_MIN_ABS estruturas abstratas; (b) cada nível não
    trivial dos eixos aparece no currículo; (c) nenhuma célula de dev (ordem 2) ou holdout (ordem 3) aparece em dado de TREINO
    (E18 treino, E24 treino_novo, E25 pool, currículo E26). Ocorrências em dados de avaliação anteriores são reportadas."""
    from . import e26_tarefas as F
    man = json.load(open(os.path.join(DADOS, "manifesto_cur.json")))
    cur = os.path.join(DADOS, "curriculo.jsonl")
    ca = {F.nome(c): man["celulas"][F.nome(c)]["abstratas_curriculo"] for c in F.CEL_TREINO}
    a_ok = all(v >= C0_MIN_ABS for v in ca.values()) and all(man["celulas"][F.nome(c)]["tarefas"] == N_CUR + N_CUR_VAL for c in F.CEL_TREINO)
    cel_cur = [F.de_nome(t["celula_e26"]) for t in ler(cur)]
    niveis = {"G:" + g: any(c[1] == g for c in cel_cur) for g in sorted(F.G_ACUM)}
    niveis.update({"U:" + u: any(c[2] == u for c in cel_cur) for u in ("c", "cc")})
    niveis["P:1"] = any(c[3] == 1 for c in cel_cur)
    tr = contar_celulas(_treino_ant() + [cur])
    alvo = {F.nome(c) for c in F.CEL_DEV + F.CEL_TESTE}
    vaz = {p: {k: v for k, v in c.items() if k in alvo} for p, c in tr.items()}
    c_ok = not any(vaz.values())
    aval = [p for p in _anteriores() if p not in _treino_ant() and os.path.dirname(p) != DADOS]
    ev = {p: {k: v for k, v in c.items() if k in alvo} for p, c in contar_celulas(aval).items()}
    out = {"abstratas_por_celula": ca, "a_passa": a_ok, "niveis_no_curriculo": niveis, "b_passa": all(niveis.values()),
           "celulas_alvo_em_treino": vaz, "c_passa": c_ok, "celulas_alvo_em_avaliacoes_anteriores": {k: v for k, v in ev.items() if v},
           "celulas_por_arquivo_de_treino": tr, "impossiveis": [F.nome(c) for c in F.celulas(True) if not F.possivel(c)]}
    out["passa"] = out["a_passa"] and out["b_passa"] and out["c_passa"]
    _gravar_json("c0.json", out)
    print(json.dumps({k: out[k] for k in ("a_passa", "b_passa", "c_passa", "passa", "niveis_no_curriculo",
                                          "celulas_alvo_em_avaliacoes_anteriores")}, indent=1, ensure_ascii=False))


# ------------------------------------------------------------------ RFT
def _arq_amostras(s, conj, parte=None):
    b = os.path.join(AMOSTRAS, "base-s%d-%s" % (s, conj))
    return b + (".parte%d.jsonl" % parte if parte is not None else "")


def ler_amostras(s, conj):
    fs = sorted(glob.glob(_arq_amostras(s, conj) + ".parte*.jsonl"))
    return [x for f in fs for x in ler(f)]


def _exige_c0():
    c0 = _json("c0.json")
    if not c0 or not c0["passa"]:
        raise SystemExit("recusado: C0 (dados) não passou ou não calculado")


def cmd_amostrar(a):
    import torch
    from . import e19_ranking as Rk, e25_rft as RF
    _exige_c0()
    torch.set_num_threads(a.threads)
    os.makedirs(AMOSTRAS, exist_ok=True)
    dst = _arq_amostras(a.semente, a.conjunto, a.parte)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    gen = Rk._modelo(GEN_BASE[a.semente])
    ts = ler(os.path.join(DADOS, a.conjunto + ".jsonl"))[a.parte::a.partes]
    t0 = time.time()
    with open(dst + ".tmp", "w") as f:
        for i, t in enumerate(ts):
            x = RF.amostrar(gen, t, semente=100 + a.semente)
            x["celula_e26"] = t["celula_e26"]
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
            if (i + 1) % 25 == 0:
                print("%d/%d %.0fs rss %d MB" % (i + 1, len(ts), time.time() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024), flush=True)
    os.rename(dst + ".tmp", dst)
    os.chmod(dst, 0o444)
    print(json.dumps({"arquivo": dst, "tarefas": len(ts), "segundos": round(time.time() - t0, 1)}))


def verificar_indep(t, toks, tag):
    """verificador independente (C1): exemplos visíveis + equivalência em N_INDEP entradas novas, semente própria"""
    from . import e18_tarefas as T, e20_busca as S20, e21_busca as B21
    if not S20.passa_visiveis(t, toks):
        return False
    return T.equivalente(toks, t["tokens"], B21.sig_de(t), random.Random("e26-indep|%s|%s" % (t["id"], tag)), N_INDEP)


def cmd_verificador(a):
    """C1: entre as peças aceitas pelo verificador do RFT (300 entradas) no cur_val, fração reprovada pelo verificador
    independente (3 000 entradas, outra semente). Programas inteiros aceitos contados à parte."""
    from . import e20_tarefas as E, e21_buracos as H, e25_rft as RF
    _exige_c0()
    ts = {t["id"]: t for t in ler(os.path.join(DADOS, "cur_val.jsonl"))}
    am = ler_amostras(a.semente, "cur_val")
    if len(am) != len(ts):
        raise SystemExit("recusado: amostras do cur_val incompletas")
    n_p = fp_p = n_prog = fp_prog = 0
    exemplos_fp = []
    for x in am:
        t = ts[x["id"]]
        ch = E.esboco_de_tokens(t["tokens"])
        sk = E.ESBOCOS[ch]
        ref = H.buracos(sk, t["tokens"])
        for i, b in enumerate(x["buracos"]):
            for e in b["aceitas"]:
                if e.split() == list(ref[i]):
                    continue
                n_p += 1
                prog = H.montar(sk, ref[:i] + [e.split()] + ref[i + 1:])
                if not verificar_indep(t, prog, "b%d|%s" % (i, e)):
                    fp_p += 1
                    if len(exemplos_fp) < 10:
                        exemplos_fp.append({"id": t["id"], "buraco": i, "aceita": e, "ref": " ".join(ref[i])})
        for p in x["programas"]:
            if p == t["tokens"]:
                continue
            n_prog += 1
            fp_prog += not verificar_indep(t, p, "p|" + " ".join(p))
    frac = fp_p / max(1, n_p)
    out = {"semente": a.semente, "rendimento_cur_val": RF.rendimento(am), "pecas_aceitas_nao_ref": n_p, "pecas_fp": fp_p,
           "frac_fp_pecas": round(frac, 4), "programas_aceitos_nao_ref": n_prog, "programas_fp": fp_prog,
           "maximo": C1_FP_MAX, "passa": frac <= C1_FP_MAX, "exemplos_fp": exemplos_fp,
           "rotulo": "aceitação por buraco com a referência nos outros buracos = supervisão por contexto privilegiado"}
    _gravar_json("c1-s%d.json" % a.semente, out)
    print(json.dumps({k: v for k, v in out.items() if k != "exemplos_fp"}, indent=1, ensure_ascii=False))


def r_viavel(s):
    c = _json("c1-s%d.json" % s)
    return bool(c and c["passa"])


def _pares(braco, s):
    from . import e25_rft as RF
    ts = {t["id"]: t for t in ler(os.path.join(DADOS, "curriculo.jsonl"))}
    am = ler_amostras(s, "curriculo")
    if len(am) != len(ts):
        raise SystemExit("recusado: amostras incompletas (%d/%d)" % (len(am), len(ts)))
    out = []
    for x in am:
        t = ts[x["id"]]
        alvos = RF.alvos_r(t, x)
        out += [(t, al) for al in alvos] if braco == "R" else [(t, t["tokens"])] * len(alvos)
    return out


def cmd_treinar(a):
    from . import e18_modelo as M, e18_contrato as K, e25_rft as RF, e26_treino as Tr
    _exige_c0()
    if a.braco == "R" and not r_viavel(a.semente):
        raise SystemExit("recusado: C1 não passou para s%d: o RFT é inviável (E26.md §5)" % a.semente)
    saida = os.path.dirname(ger_path(a.braco, a.semente))
    if os.path.exists(saida):
        raise SystemExit("recusado: %s existe" % saida)
    pares = _pares(a.braco, a.semente)
    base = ler(os.path.join(DADOS18, "treino.jsonl")) + ler(os.path.join(HOME, "e24", "dados", "treino_novo.jsonl"))
    pool = ler(os.path.join(E25, "dados", "pool.jsonl"))
    ex_tr = M.exemplos_treino(base, a.semente) + RF.exemplos([(t, t["tokens"]) for t in pool], 1000 + a.semente) + \
        RF.exemplos(pares, a.semente)
    vals = {"val_id_e18": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS18, "val_id.jsonl"))],
            "cur_val_ref": [(M.codificar(K.contrato_ouro(t), t), t["tokens"]) for t in ler(os.path.join(DADOS, "cur_val.jsonl"))]}
    os.makedirs(saida)
    log = open(os.path.join(saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"braco": a.braco, "semente": a.semente, "pid": os.getpid(), "inicial": GEN_BASE[a.semente],
                  "exemplos_replay": len(ex_tr) - len(pares), "exemplos_curriculo": len(pares),
                  "tarefas_curriculo": len({t["id"] for t, _ in pares})}))
    meta = Tr.continuar(saida, GEN_BASE[a.semente], ex_tr, vals, semente=26000 + a.semente, passos=a.passos, threads=a.threads, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


def bracos_treinados():
    return [b for b in BRACOS if all(os.path.exists(ger_path(b, s)) for s in SEMENTES)]


# ------------------------------------------------------------------ dev / teste
def _novidade(ts):
    """ocorrências das células de `ts` em todos os dados anteriores (treino e avaliação), menos o próprio arquivo"""
    from . import e26_tarefas as F
    alvo = {t["celula_e26"] for t in ts if t.get("ordem") is not None}
    c = contar_celulas([p for p in _anteriores() if os.path.dirname(p) != DADOS or "curriculo" in p or "cur_val" in p])
    return {p: {k: v for k, v in x.items() if k in alvo} for p, x in c.items() if any(k in alvo for k in x)}


def cmd_dados_dev(a):
    from . import e26_tarefas as F
    _exige_c0()
    if bracos_treinados() != list(BRACOS) and not (bracos_treinados() == ["S"] and not any(r_viavel(s) for s in SEMENTES)):
        raise SystemExit("recusado: braços finais não treinados")
    r = random.Random(SEM_DEV)
    vistos = _vistos()
    man = {"particoes": {}, "celulas": {}}
    ts = []
    for cel in F.CEL_DEV:
        x, info = _gerar(r, cel, N_DEV, vistos, "dev_comb")
        man["celulas"]["dev_comb|" + F.nome(cel)] = info
        ts += x
    man["novidade_dev_comb"] = _novidade(ts)
    man["particoes"]["dev_comb"] = _gravar("dev_comb", ts)
    ts = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, N_RET, vistos, "retencao")
        man["celulas"]["retencao|" + x[0]["celula_e26"]] = info
        ts += x
    man["particoes"]["retencao"] = _gravar("retencao", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_dev.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "novidade_dev_comb")}, indent=1))


def _congelamento_ok():
    c = _json("congelado.json")
    if not c:
        return "falta congelamento"
    for arq, h in c["hashes"].items():
        if _sha(arq) != h:
            return "%s mudou depois do congelamento" % arq
    return None


def cmd_dados_teste(a):
    from . import e26_tarefas as F
    m = _congelamento_ok()
    if m:
        raise SystemExit("recusado: " + m)
    r = random.Random(SEM_TESTE)
    vistos = _vistos()
    man = {"particoes": {}, "celulas": {}}
    ts = []
    for cel in F.CEL_TESTE:
        x, info = _gerar(r, cel, N_TESTE_COMB, vistos, "teste_comb")
        man["celulas"]["teste_comb|" + F.nome(cel)] = info
        ts += x
    man["novidade_teste_comb"] = _novidade(ts)
    man["particoes"]["teste_comb"] = _gravar("teste_comb", ts)
    ts = []
    for f in F.FAM_RET:
        x, info = _gerar_in(r, f, N_TESTE_IN, vistos, "teste_in")
        man["celulas"]["teste_in|" + x[0]["celula_e26"]] = info
        ts += x
    man["particoes"]["teste_in"] = _gravar("teste_in", ts)
    json.dump(man, open(os.path.join(DADOS, "manifesto_teste.json"), "w"), indent=1)
    print(json.dumps({k: man[k] for k in ("particoes", "novidade_teste_comb")}, indent=1))


# ------------------------------------------------------------------ avaliação
def _carregar(bracos):
    import torch
    from . import e19_ranking as Rk, e20_pecas as P, e21_pontuar as Q

    def pecas(p):
        m = P.Pecas(); m.load_state_dict(torch.load(p, weights_only=True)); m.eval(); return m
    return {"e18": {k: Rk._modelo(CKPT18[k]) for k in (1, 2)},
            "BASE": {k: Rk._modelo(GEN_BASE[k]) for k in (1, 2)},
            "G": {b: {s: Rk._modelo(ger_path(b, s)) for s in SEMENTES} for b in bracos},
            "divp": {k: pecas(os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt")) for k in (1, 2)},
            "nb18": P.NB(ler(os.path.join(DADOS18, "treino.jsonl"))),
            "cont": Q.Cont.de_estado(dict(json.load(open(os.path.join(C24.E21, "cont.json")))["N0"], lam=0.0))}


def avaliar_tarefa(t, mods, bracos):
    """Sistemas por semente s: A0-s (E18 da linhagem A[s], F2, estática); SH4-BASE-s (E25 S2, lista F4 do BASE-1, pontuação
    do BASE da linhagem); SH4-B-s para cada braço B (lista F4 E pontuação do próprio gerador B-s). Uma vez: centro, N0, C0
    (lista do BASE-1). Ordem dos esboços por semente: DIV-P da linhagem A[s] (observável)."""
    from . import e20_busca as S20, e22_busca as B, e22_fluxo as F22, e25_fluxo as F
    t0 = time.time()
    reg = {"id": t["id"], "particao": t["particao"], "celula": t["celula_e26"], "ordem": t.get("ordem"), "sistemas": {}}
    fl = F22.Fluxo(mods["e18"][1], t)
    listas = {"BASE": F.Fluxo(mods["BASE"][1], t)}
    for b in bracos:
        for s in SEMENTES:
            listas["%s-s%d" % (b, s)] = F.Fluxo(mods["G"][b][s], t)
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
        mb = mods["BASE"][A[s]]
        rodar("SH4-BASE-s%d" % s, lambda: B.iterativa(vis["BASE"], ex, pts["BASE"], o1, b1, ("gen", mb), LAMBDA_H, M_H, R_H,
                                                     semente="SH4-BASE-s%d" % s))
        for b in bracos:
            k = "%s-s%d" % (b, s)
            m = mods["G"][b][s]
            rodar("SH4-" + k, lambda: B.iterativa(vis[k], ex, pts[k], o1, b1, ("gen", m), LAMBDA_H, M_H, R_H, semente="SH4-" + k))
    o1, b1 = ords[1]
    rodar("centro", lambda: B.estatica(vis["BASE"], ex, pts["BASE"], o1, b1, "centro", None, semente="centro"))
    rodar("N0", lambda: B.estatica(vis["BASE"], ex, pts["BASE"], on, bn, "cont", mods["cont"], semente="N0"))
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
    bracos = bracos_treinados()
    src = a.arquivo or os.path.join(DADOS, a.particao + ".jsonl")
    ts = ler(src)[a.parte::a.partes][:a.limite or None]
    mods = _carregar(bracos)
    regs, t0 = [], time.time()
    for i, t in enumerate(ts):
        if "celula_e26" not in t:
            t["celula_e26"] = t.get("familia_e25", t.get("celula"))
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


def _lista(s):
    if s.startswith("A0"):
        return "cob"
    if s.startswith("SH4-") and not s.startswith("SH4-BASE"):
        return "cob4_" + s[4:]
    return "cob4_BASE"


def suc(r, s):
    return float(r["sistemas"][s]["b300"]["sucesso"])


def fa(r, s):
    x = r["sistemas"][s]["b300"]
    return float(x["aceitou"] and not x["sucesso"])


def tabela(regs):
    out = {}
    for s in sorted({s for r in regs for s in r["sistemas"]}):
        rs = [r for r in regs if s in r["sistemas"]]
        x = {"sucesso@%d" % o: sum(r["sistemas"][s]["b%d" % o]["sucesso"] for r in rs) for o in (10, 50, 100, 300)}
        x["n"] = len(rs)
        ac = sum(r["sistemas"][s]["b300"]["aceitou"] for r in rs)
        f = sum(fa(r, s) for r in rs)
        x["aceitos"] = ac
        x["falsos_aceites"] = int(f)
        x["fa_por_tarefa"] = {"frac": round(f / max(1, len(rs)), 3), "ic95": wilson(int(f), len(rs))}
        x["fa_entre_aceitos"] = {"frac": round(f / ac, 3) if ac else None, "ic95": wilson(int(f), ac) if ac else None}
        lst = _lista(s)
        x["ausente_da_lista"] = sum(1 for r in rs if not r["sistemas"][s]["b300"]["aceitou"] and lst in r and not r[lst]["cob_eq"])
        x["seg_medio"] = round(sum(r["sistemas"][s]["seg"] for r in rs) / max(1, len(rs)), 2)
        x["por_celula@300"] = {c: "%d/%d" % (sum(suc(r, s) for r in rs if r["celula"] == c), sum(1 for r in rs if r["celula"] == c))
                               for c in sorted({r["celula"] for r in rs})}
        out[s] = x
    return out


def cobertura_tab(regs):
    out = {"n": len(regs), "F2_E18": sum(r["cob"]["cob_eq"] for r in regs)}
    for k in sorted(x[5:] for x in regs[0] if x.startswith("cob4_")):
        c4 = [r["cob4_" + k] for r in regs]
        ps = [max(c["pos"]) for c in c4 if c["cob_eq"]]
        out[k] = {"F4": sum(c["cob_eq"] for c in c4), "F4_exata": sum(c["cob_exata"] for c in c4),
                  "pior_posicao_mediana": sorted(ps)[len(ps) // 2] if ps else None,
                  "por_celula": {c: "%d/%d" % (sum(r["cob4_" + k]["cob_eq"] for r in regs if r["celula"] == c),
                                               sum(1 for r in regs if r["celula"] == c)) for c in sorted({r["celula"] for r in regs})}}
    out["seg_total_medio"] = round(sum(r["seg_total"] for r in regs) / max(1, len(regs)), 1)
    return out


def corpo(r):
    return r["celula"].split("|")[0].split("+")[0]


def taxa_por_corpo(regs, sistema_s):
    """{corpo: média nas sementes da fração de sucesso}; sistema_s = função s -> nome"""
    out = {}
    for c in sorted({corpo(r) for r in regs}):
        rs = [r for r in regs if corpo(r) == c]
        por = [sum(suc(r, sistema_s(s)) for r in rs) / len(rs) for s in SEMENTES]
        out[c] = {"n": len(rs), "por_semente": [round(x, 3) for x in por], "media": round(sum(por) / len(por), 3),
                  "ic95_por_semente": [wilson(int(round(x * len(rs))), len(rs)) for x in por]}
    return out


def comparar_pool(regs, f):
    """diferença pareada agregada nas sementes: itens = (célula, média nas sementes de f(r, s)), bootstrap por célula"""
    it = [(r["celula"], sum(f(r, s) for s in SEMENTES) / len(SEMENTES)) for r in regs]
    return _e23()._boot_itens(it)


def comparar_fa(regs, a, b):
    it = [(r["celula"], fa(r, a) - fa(r, b)) for r in regs if a in r["sistemas"] and b in r["sistemas"]]
    return _e23()._boot_itens(it)


def _nome(b, s):
    return "SH4-%s-s%d" % (b, s) if b != "A0" else "A0-s%d" % s


def avaliar_c2(rd, b):
    tc = taxa_por_corpo(rd, lambda s: _nome(b, s))
    vs = {s: comparar(rd, _nome(b, s), _nome("BASE", s)) for s in SEMENTES}
    ok = all(v["media"] >= C2_MIN for v in tc.values()) and all(v["ic95"][0] > 0 for v in vs.values())
    return {"por_corpo": tc, "menos_BASE": vs, "passa": ok}


def avaliar_c3(rr, sist):
    """sist: s -> nome do sistema (braço ou roteador)"""
    va = {s: comparar(rr, sist(s), "A0-s%d" % s) for s in SEMENTES}
    vb = {s: comparar(rr, sist(s), _nome("BASE", s)) for s in SEMENTES}
    fam = {}
    for c in sorted({r["celula"] for r in rr}):
        rs = [r for r in rr if r["celula"] == c]
        x = sum(suc(r, sist(s)) for r in rs for s in SEMENTES) / (len(rs) * len(SEMENTES))
        y = sum(suc(r, _nome("BASE", s)) for r in rs for s in SEMENTES) / (len(rs) * len(SEMENTES))
        fam[c] = {"sistema": round(x, 3), "BASE": round(y, 3), "queda_pp": round(100 * (y - x), 1)}
    ok = all(v["ic95"][0] >= C3_MARGEM for v in list(va.values()) + list(vb.values())) and \
        all(v["queda_pp"] <= C3_QUEDA_FAM for v in fam.values())
    return {"menos_A0": va, "menos_BASE": vb, "por_familia": fam, "passa": ok}


def avaliar_c5(regs, sist):
    d = {s: comparar_fa(regs, sist(s), _nome("BASE", s)) for s in SEMENTES}
    dA = {s: comparar_fa(regs, sist(s), "A0-s%d" % s) for s in SEMENTES}

    def entre(nm):
        ac = sum(r["sistemas"][nm(s)]["b300"]["aceitou"] for r in regs for s in SEMENTES)
        return round(sum(fa(r, nm(s)) for r in regs for s in SEMENTES) / ac, 3) if ac else None
    ex, eb = entre(sist), entre(lambda s: _nome("BASE", s))
    ok = all(v["ic95"][1] <= C5_MARGEM for v in d.values()) and (ex is None or eb is None or ex <= eb)
    return {"fa_por_tarefa_menos_BASE": d, "fa_por_tarefa_menos_A0": dA, "fa_entre_aceitos": {"sistema": ex, "BASE": eb,
            "A0": entre(lambda s: "A0-s%d" % s)}, "passa": ok}


def roteador(regs_ajuste, b):
    """roteador observável: para cada esboço top-1 da ordem DIV-P (observável na inferência), o sistema (A0 ou braço b)
    com mais sucessos somados nas sementes nos dados de ajuste; empate -> braço"""
    tab = {}
    for r in regs_ajuste:
        for s in SEMENTES:
            k = json.dumps(r["sistemas"]["A0-s%d" % s]["top1"])
            x = tab.setdefault(k, [0, 0])
            x[0] += suc(r, "A0-s%d" % s); x[1] += suc(r, _nome(b, s))
    return {k: ("A0" if v[0] > v[1] else b) for k, v in tab.items()}


def aplicar_roteador(regs, rot, b):
    for r in regs:
        for s in SEMENTES:
            k = json.dumps(r["sistemas"]["A0-s%d" % s]["top1"])
            esc = rot.get(k, b)
            r["sistemas"]["ROT-s%d" % s] = dict(r["sistemas"]["A0-s%d" % s] if esc == "A0" else r["sistemas"][_nome(b, s)])


def cmd_analisar(a):
    R = {"fase": a.fase}
    if a.fase == "dev":
        rd, rr = _ler_aval("dev_comb"), _ler_aval("retencao")
        if not rd or not rr:
            raise SystemExit("faltam avaliações de dev")
        bracos = [b for b in BRACOS if all(_nome(b, s) in rd[0]["sistemas"] for s in SEMENTES)]
        R["bracos"] = bracos
        R["C1"] = {s: _json("c1-s%d.json" % s) for s in SEMENTES}
        R["cobertura"] = {"dev_comb": cobertura_tab(rd), "retencao": cobertura_tab(rr)}
        R["tabelas"] = {"dev_comb": tabela(rd), "retencao": tabela(rr)}
        R["C2"] = {b: avaliar_c2(rd, b) for b in bracos}
        R["C2"]["BASE_por_corpo"] = taxa_por_corpo(rd, lambda s: _nome("BASE", s))
        R["C3"] = {b: avaliar_c3(rr, lambda s, b=b: _nome(b, s)) for b in bracos}
        if "R" in bracos and "S" in bracos:
            pool = comparar_pool(rd, lambda r, s: suc(r, _nome("R", s)) - suc(r, _nome("S", s)))
            ps = {s: comparar(rd, _nome("R", s), _nome("S", s)) for s in SEMENTES}
            R["C4"] = {"agregado": pool, "por_semente": ps,
                       "passa": pool["ic95"][0] > 0 and all(v["dif_pp"] > 0 for v in ps.values())}
        else:
            R["C4"] = {"passa": False, "motivo": "R inviável (C1) ou não treinado"}
        R["C5"] = {b: avaliar_c5(rd + rr, lambda s, b=b: _nome(b, s)) for b in bracos}
        cand = [b for b in bracos if R["C2"][b]["passa"] and R["C3"][b]["passa"] and R["C5"][b]["passa"]]
        pref = ["R", "S"] if R["C4"]["passa"] else ["S", "R"]
        esc = next((b for b in pref if b in cand), None)
        R["roteador"] = None
        if esc is None:
            c2 = [b for b in pref if b in bracos and R["C2"][b]["passa"]]
            if c2:
                b = c2[0]
                rot = roteador(rd + rr, b)
                aplicar_roteador(rd, rot, b); aplicar_roteador(rr, rot, b)
                rs = lambda s: "ROT-s%d" % s
                R["roteador"] = {"braco": b, "tabela": rot, "C3": avaliar_c3(rr, rs), "C5": avaliar_c5(rd + rr, rs),
                                 "aviso": "ajustado e medido nos mesmos dados de dev (otimista); só o holdout decide"}
                if R["roteador"]["C3"]["passa"] and R["roteador"]["C5"]["passa"]:
                    esc = "ROT"
        R["escolha"] = esc
        R["escolhas"] = {"sistema": esc, "braco": (R["roteador"] or {}).get("braco", esc), "roteador": (R["roteador"] or {}).get("tabela")}
        if not any(R["C2"][b]["passa"] for b in bracos):
            R["primeiro_reprovado"] = "C2"
        elif esc is None and not any(R["C3"][b]["passa"] for b in bracos):
            R["primeiro_reprovado"] = "C3"
        elif esc is None:
            R["primeiro_reprovado"] = "C5"
        else:
            R["primeiro_reprovado"] = None
        R["comparacoes"] = {}
        for p, rg in (("dev_comb", rd), ("retencao", rr)):
            for s in SEMENTES:
                for u in [_nome(b, s) for b in ["BASE"] + bracos]:
                    for v in ("A0-s%d" % s, "centro", "N0", "C0", _nome("BASE", s)):
                        if u != v:
                            R["comparacoes"]["%s|%s−%s" % (p, u, v)] = comparar(rg, u, v)
        _gravar_json("analise_dev.json", {k: R[k] for k in ("C2", "C3", "C4", "C5", "escolha", "escolhas", "roteador", "primeiro_reprovado")})
        nome = "analise_dev_completa.json"
    else:
        cg = _json("congelado.json")["escolhas"]
        rc, ri = _ler_aval("teste_comb"), _ler_aval("teste_in")
        if cg["sistema"] == "ROT":
            aplicar_roteador(rc, cg["roteador"], cg["braco"]); aplicar_roteador(ri, cg["roteador"], cg["braco"])
            x = lambda s: "ROT-s%d" % s
        else:
            x = lambda s: _nome(cg["sistema"], s)
        R["cobertura"] = {"teste_comb": cobertura_tab(rc), "teste_in": cobertura_tab(ri)}
        R["tabelas"] = {"teste_comb": tabela(rc), "teste_in": tabela(ri)}
        c6 = {s: comparar(rc, x(s), "A0-s%d" % s) for s in SEMENTES}
        c7 = {s: comparar(ri, x(s), "A0-s%d" % s) for s in SEMENTES}
        R["C6"] = {"dif": c6, "passa": all(v["dif_pp"] >= C6_GANHO and v["ic95"][0] > 0 for v in c6.values())}
        R["C7"] = {"dif": c7, "passa": all(v["ic95"][0] >= C7_MARGEM for v in c7.values())}
        R["menos_BASE"] = {p: {s: comparar(rg, x(s), _nome("BASE", s)) for s in SEMENTES} for p, rg in (("teste_comb", rc), ("teste_in", ri))}
        R["fa"] = {p: avaliar_c5(rg, x) for p, rg in (("teste_comb", rc), ("teste_in", ri))}
        R["comparacoes"] = {"%s|%s−%s" % (p, x(s), v): comparar(rg, x(s), v) for p, rg in (("teste_comb", rc), ("teste_in", ri))
                            for s in SEMENTES for v in ("centro", "N0", "C0")}
        R["primeiro_reprovado"] = next((g for g in ("C6", "C7") if not R[g]["passa"]), None)
        nome = "analise_teste.json"
    _gravar_json(nome, R)
    print(json.dumps({k: R[k] for k in R if k in ("C2", "C3", "C4", "C5", "C6", "C7", "escolha", "primeiro_reprovado")},
                     indent=1, ensure_ascii=False)[:12000])


def cmd_congelar(a):
    av = _json("analise_dev.json")
    if av is None or av["escolha"] is None:
        raise SystemExit("recusado: nenhum sistema passou C2, C3 e C5; o holdout não é gerado")
    arqs = [os.path.join(REPO, c) for c in CODIGO] + [CKPT18[1], CKPT18[2], GEN_BASE[1], GEN_BASE[2]] + \
        [ger_path(b, s) for b in bracos_treinados() for s in SEMENTES] + \
        [os.path.join(C24.E21, "divp-s%d" % k, "modelo.pt") for k in (1, 2)] + \
        [os.path.join(C24.E21, "cont.json")] + [os.path.join(DADOS, p + ".jsonl") for p in ("curriculo", "cur_val", "dev_comb", "retencao")] + \
        [os.path.join(BASE, x) for x in ("c0.json", "analise_dev.json")]
    _gravar_json("congelado.json", {"escolhas": av["escolhas"], "hashes": {p: _sha(p) for p in arqs}})
    print(json.dumps(av["escolhas"], indent=1))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("dados_cur", "c0", "dados_dev", "dados_teste", "congelar"):
        sp.add_parser(n)
    p = sp.add_parser("amostrar"); p.add_argument("--semente", type=int, choices=SEMENTES, required=True)
    p.add_argument("--conjunto", choices=["curriculo", "cur_val"], required=True)
    p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1); p.add_argument("--threads", type=int, default=2)
    p = sp.add_parser("verificador"); p.add_argument("--semente", type=int, choices=SEMENTES, required=True)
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

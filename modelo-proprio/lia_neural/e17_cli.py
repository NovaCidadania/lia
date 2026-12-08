"""E17: CLI — dados, vazao, treinar, avaliar, resumo. Episódio: orçamento de execuções, só o runtime conclui, verificação final
pelo oráculo Python independente. Nada aqui usa os repositórios externos, modelos de terceiros, dados baixados ou testes fechados."""
import argparse, hashlib, json, os, random, resource, sys, time

BASE = os.path.expanduser("~/.lia/modelo-proprio/e17")
DADOS = os.path.join(BASE, "dados-v1")
N_TREINO = 3000          # por nível
N_VAL = 30               # por nível (originais)
N_VAR = 8                # por nível, cada uma com 3 variantes
N_OOD = 80
N_OOD_VAR = 20           # com ids_novos e frase_nova
FRASES_TREINO = [0, 1]


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def hash_lista(ts):
    h = hashlib.sha256()
    for t in ts:
        h.update(json.dumps(t, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()


# ------------------------------------------------------------------ dados
def _oraculo_tarefas(ts):
    """roda python_ref (oráculo) em visíveis + ocultos; confere visíveis com o interpretador; grava esperados_ocultos"""
    from . import e17_oraculo as O
    res = []
    for i in range(0, len(ts), 200):
        bloco = ts[i:i + 200]
        res += O.executar_lote([{"codigo": t["python_ref"], "chamadas": [e[0] for e in t["exemplos"]] + t["ocultos"]} for t in bloco])
    divergencias = 0
    for t, r in zip(ts, res):
        n = len(t["exemplos"])
        ok = all(s == "OK" for s, _ in r) and all(O.igual(rep, e[1]) for (_, rep), e in zip(r[:n], t["exemplos"]))
        if not ok:
            divergencias += 1
        t["esperados_ocultos"] = [rep for _, rep in r[n:]]
    return divergencias


def _gravar(nome, ts):
    p = os.path.join(DADOS + ".parcial", nome)
    with open(p, "w") as f:
        for t in ts:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    return {"tarefas": len(ts), "sha256": _sha(p), "hash_lista": hash_lista(ts)}


def cmd_dados(a):
    from . import e17_tarefas as T, e17_dsl as D
    if os.path.exists(DADOS):
        raise SystemExit("recusado: %s já existe" % DADOS)
    os.makedirs(DADOS + ".parcial", exist_ok=True)
    r = random.Random(17)
    man = {"versao": T.VERSAO, "dsl": D.VERSAO, "criado": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "semente": 17, "particoes": {}, "geracao": {}}
    val, var, ood, oodv, vistos = [], [], [], [], set()
    for nv in range(1, 8):
        ts, mot, tent = T.gerar_nivel(r, nv, N_VAL + N_VAR, FRASES_TREINO, T.NOMES_A)
        man["geracao"]["val_N%d" % nv] = {"tarefas": len(ts), "tentativas": tent, "descartes": mot}
        val += ts[:N_VAL]
        for t in ts[N_VAL:]:
            var.append(t)
            for tipo in ("ids_novos", "frase_nova", "ordem"):
                var.append(T.variante_de(r, t, tipo))
        vistos |= {" ".join(t["tokens"]) for t in ts}
    ts, mot, tent = T.gerar_nivel(r, 7, N_OOD + N_OOD_VAR, FRASES_TREINO, T.NOMES_A, destino="ood_val")
    man["geracao"]["ood_val"] = {"tarefas": len(ts), "tentativas": tent, "descartes": mot}
    ood = ts[:N_OOD]
    for t in ts[N_OOD:]:
        oodv.append(t)
        for tipo in ("ids_novos", "frase_nova"):
            oodv.append(T.variante_de(r, t, tipo))
    vistos |= {" ".join(t["tokens"]) for t in ts}
    treino = []
    for nv in range(1, 8):
        t0 = time.time()
        ts, mot, tent = T.gerar_nivel(r, nv, N_TREINO, FRASES_TREINO, T.NOMES_A, exclui_tokens=vistos)
        man["geracao"]["treino_N%d" % nv] = {"tarefas": len(ts), "tentativas": tent, "descartes": mot, "segundos": round(time.time() - t0, 1)}
        print("treino N%d" % nv, len(ts), tent, flush=True)
        treino += ts
    aud = {"divergencias_oraculo": {}}
    for nome, ts in (("val_id", val), ("val_variantes", var), ("ood_val", ood), ("ood_val_variantes", oodv)):
        aud["divergencias_oraculo"][nome] = _oraculo_tarefas(ts)
    amostra = random.Random(1).sample(treino, 1000)
    aud["divergencias_oraculo"]["treino_amostra_1000"] = _oraculo_tarefas([dict(t) for t in amostra])
    tok = lambda ts: {" ".join(t["tokens"]) for t in ts}  # noqa: E731
    fam = lambda ts: {t["familia"] for t in ts}  # noqa: E731
    conc = lambda ts: {tuple(t["conceitos"]) for t in ts}  # noqa: E731
    aud["sobreposicao_programas_treino"] = {k: len(tok(treino) & tok(v)) for k, v in (("val_id", val), ("ood_val", ood), ("ood_val_variantes", oodv))}
    aud["particao_ood_no_treino"] = sum(T.particao_ood(set(t["conceitos"])) is not None for t in treino)
    aud["conjuntos_de_conceitos_ood_val_no_treino"] = len(conc(ood) & conc(treino))
    aud["familias_ood_val_vistas_no_treino"] = len(fam(ood) & fam(treino))
    aud["familias_val_id_vistas_no_treino"] = "%d/%d" % (len(fam(val) & fam(treino)), len(fam(val)))
    aud["nomes_B_no_treino"] = sum(any(n in T.NOMES_B for n in t["assinatura"]["params"]) for t in treino)
    aud["frase_2_no_treino"] = sum(t["frase"] == 2 for t in treino)
    man["auditoria"] = aud
    for nome, ts in (("treino.jsonl", treino), ("val_id.jsonl", val), ("val_variantes.jsonl", var), ("ood_val.jsonl", ood),
                     ("ood_val_variantes.jsonl", oodv)):
        man["particoes"][nome] = _gravar(nome, ts)
    man["ood_teste"] = "NÃO gerado: só depois do congelamento e se o piloto passar (E17.md §8)"
    json.dump(man, open(os.path.join(DADOS + ".parcial", "manifesto.json"), "w"), indent=1, ensure_ascii=False)
    os.rename(DADOS + ".parcial", DADOS)
    for n in os.listdir(DADOS):
        os.chmod(os.path.join(DADOS, n), 0o444)
    print(json.dumps({k: v for k, v in man.items() if k != "geracao"}, indent=1, ensure_ascii=False))


def ler(nome):
    man = json.load(open(os.path.join(DADOS, "manifesto.json")))
    ts = [json.loads(l) for l in open(os.path.join(DADOS, nome))]
    if hash_lista(ts) != man["particoes"][nome]["hash_lista"]:
        raise SystemExit("dados %s não conferem com o manifesto" % nome)
    return ts


# ------------------------------------------------------------------ vazão e treino
def _exemplos(semente):
    from . import e17_modelo as M
    tr = M.exemplos_treino(ler("treino.jsonl"), semente)
    va = [(M.codificar_entrada(t), t["tokens"]) for t in ler("val_id.jsonl")]
    return tr, va


def cmd_vazao(a):
    """mede passos/s do treino SOZINHO (nenhum outro job), com os dados reais, por a.segundos"""
    import torch
    from . import e17_modelo as M
    tr, va = _exemplos(1)
    meta = M.treinar(os.path.join(BASE, "vazao-tmp"), tr, va[:64], semente=99, minutos=a.segundos / 60, min_passos=0, aval_cada=10 ** 9)
    out = {"passos": meta["passos"], "segundos": a.segundos, "passos_por_s": meta["passos"] / a.segundos, "exemplos_treino": len(tr),
           "parametros": meta["parametros"], "medido": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "rss_mb": M._rss()}
    import shutil
    shutil.rmtree(os.path.join(BASE, "vazao-tmp"), ignore_errors=True)
    p = os.path.join(BASE, "vazao.json")
    if os.path.exists(p):
        raise SystemExit("recusado: vazao.json existe")
    json.dump(out, open(p, "w"), indent=1)
    print(json.dumps(out))


def cmd_treinar(a):
    from . import e17_modelo as M
    tr, va = _exemplos(a.semente)
    if os.path.exists(a.saida):
        raise SystemExit("recusado: %s existe" % a.saida)
    os.makedirs(a.saida)
    log = open(os.path.join(a.saida, "treino.log"), "a")

    def L(s):
        log.write(s + "\n"); log.flush(); print(s, flush=True)
    L(json.dumps({"exemplos_treino": len(tr), "exemplos_val": len(va), "semente": a.semente, "pid": os.getpid(), "minutos": a.minutos,
                  "min_passos": a.min_passos}))
    meta = M.treinar(a.saida, tr, va, semente=a.semente, minutos=a.minutos, min_passos=a.min_passos, log=L)
    L(json.dumps({k: v for k, v in meta.items() if k != "historico"}))


# ------------------------------------------------------------------ episódio e avaliação
def verificar(t, cand):
    """oráculo independente: tradução Python do candidato (com os nomes reais) nos visíveis e ocultos"""
    from . import e17_dsl as D, e17_oraculo as O
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    src = D.para_python(D.analisar(cand, *sig), t["assinatura"]["params"], "f")
    r = O.executar_lote([{"codigo": src, "chamadas": [e[0] for e in t["exemplos"]] + t["ocultos"]}], timeout=60)[0]
    esp = [e[1] for e in t["exemplos"]] + t["esperados_ocultos"]
    n = len(t["exemplos"])
    ok = [s == "OK" and O.igual(rep, e) for (s, rep), e in zip(r, esp)]
    return all(ok[:n]), all(ok[n:]), src


def episodio(t, prop, orcamento=10, tempo=60.0):
    from . import e17_dsl as D, e17_modelo as M
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    m = {"id": t["id"], "nivel": t["nivel"], "familia": t["familia"], "estrutura": D.familia(t["tokens"]), "variante": t["variante"], "idioma": t.get("idioma"),
         "propostas": 0, "invalidas": 0, "execucoes": 0, "executou_sem_erro": False, "visiveis_ok": False, "estrito": False,
         "oraculo_visiveis": None, "seg_modelo": 0.0, "seg_total": 0.0, "chamadas": 0, "programa": None, "python": None}
    t0 = time.time()
    fb, tentadas, fila, fila_de, vazias = None, set(), [], None, 0
    while m["execucoes"] < orcamento and time.time() - t0 < tempo:
        chave = None if fb is None else json.dumps(fb["prog"])
        if fila_de != chave or not fila:
            ta = time.time()
            ops = prop(t, fb)
            m["seg_modelo"] += time.time() - ta; m["chamadas"] += 1
            fila = [o for o in ops if tuple(o) not in tentadas]; fila_de = chave
            if not fila:
                vazias += 1
                if vazias >= 3:
                    break
                continue
            vazias = 0
        cand = fila.pop(0); tentadas.add(tuple(cand)); m["propostas"] += 1
        if not D.valido(cand, *sig):
            m["invalidas"] += 1; continue
        m["execucoes"] += 1
        r = M.executar_fb(cand, t)
        if all(s is not None for s in r["saidas"]):
            m["executou_sem_erro"] = True
        if r["ok"]:
            m["visiveis_ok"] = True
            ov, oo, src = verificar(t, cand)
            m["oraculo_visiveis"], m["estrito"], m["programa"], m["python"] = ov, ov and oo, cand, src
            break
        fb = r
    m["seg_total"] = round(time.time() - t0, 3)
    return m


def _propositor(a):
    from . import e17_tarefas as T
    s = a.sistema
    if s == "enumeracao":
        return T.propositor_enumeracao(a.orcamento * 3), None
    if s == "enumeracao50":
        return T.propositor_enumeracao(a.orcamento * 50 * 3), None
    if s == "templates":
        return T.propositor_templates(ler("treino.jsonl")), None
    if s == "copia":
        return T.propositor_copia(ler("treino.jsonl")), None
    from . import e17_modelo as M
    import torch
    torch.set_num_threads(a.threads)
    if s == "aleatorio":
        torch.manual_seed(a.semente); modelo = M.Prior(); modelo.eval()
    else:
        modelo = M.carregar(s)
    medir = {}
    p = M.propositor(modelo, k=4, sem_pedido=a.ablacao == "sem_pedido", sem_exemplos=a.ablacao == "sem_exemplos",
                     sem_feedback=a.ablacao == "sem_feedback", semente=a.semente, medir_fb=medir)
    return p, medir


def cmd_avaliar(a):
    from . import e16_runtime as R
    R.instalar_sigterm()
    if os.path.exists(a.saida):
        raise SystemExit("recusado: %s existe" % a.saida)
    ts = []
    for nome in a.particoes:
        if "teste" in nome:
            raise SystemExit("o piloto não usa partição de teste")
        ts += ler(nome + ".jsonl")
    if a.niveis:
        ts = [t for t in ts if t["nivel"] in a.niveis]
    if a.so_originais:
        ts = [t for t in ts if t["variante"] == "original"]
    prop, medir = _propositor(a)
    if a.orcamento_mult:
        a.orcamento *= a.orcamento_mult
    res, t0 = [], time.time()
    for i, t in enumerate(ts):
        res.append(episodio(t, prop, a.orcamento, a.tempo))
        if (i + 1) % 25 == 0:
            print("%d/%d estrito=%d seg=%.0f" % (i + 1, len(ts), sum(x["estrito"] for x in res), time.time() - t0), flush=True)
    if medir is not None:
        for x in res:
            if x["id"] in medir:
                x["fb_muda_escolha"] = medir[x["id"]]["muda"]
    out = {"sistema": a.sistema, "ablacao": a.ablacao, "orcamento": a.orcamento, "tempo": a.tempo, "particoes": a.particoes,
           "segundos": round(time.time() - t0, 1), "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "resultados": res}
    os.makedirs(os.path.dirname(a.saida), exist_ok=True)
    json.dump(out, open(a.saida, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(resumo_de(res), ensure_ascii=False))


def resumo_de(res):
    n = max(1, len(res))
    pct = lambda k: round(100.0 * sum(bool(r[k]) for r in res) / n, 1)  # noqa: E731
    fbm = [r["fb_muda_escolha"] for r in res if "fb_muda_escolha" in r]
    return {"n": len(res), "estrito_pct": pct("estrito"), "visiveis_ok_pct": pct("visiveis_ok"), "executou_sem_erro_pct": pct("executou_sem_erro"),
            "propostas_invalidas": sum(r["invalidas"] for r in res), "execucoes_media": round(sum(r["execucoes"] for r in res) / n, 2),
            "visiveis_ok_ocultos_falham": sum(bool(r["visiveis_ok"]) and not r["estrito"] for r in res),
            "seg_total_media": round(sum(r["seg_total"] for r in res) / n, 2), "seg_modelo_media": round(sum(r["seg_modelo"] for r in res) / n, 2),
            "fb_muda_escolha": "%d/%d" % (sum(fbm), len(fbm)) if fbm else None}


def bootstrap(a_res, b_res, n=10000, semente=0, chave="estrutura"):
    bi = {r["id"]: r for r in b_res}
    por = {}
    for r in a_res:
        if r["id"] in bi:
            por.setdefault(r[chave], []).append(float(r["estrito"]) - float(bi[r["id"]]["estrito"]))
    cls = list(por)
    if not cls:
        return None
    tot = lambda cs: (sum(sum(por[c]) for c in cs), sum(len(por[c]) for c in cs))  # noqa: E731
    s, k = tot(cls)
    rr = random.Random(semente); am = []
    for _ in range(n):
        cs = [cls[rr.randrange(len(cls))] for _ in cls]
        s2, k2 = tot(cs); am.append(100.0 * s2 / k2)
    am.sort()
    return {"dif_pp": round(100.0 * s / k, 1), "ic95": [round(am[int(0.025 * n)], 1), round(am[int(0.975 * n) - 1], 1)], "clusters": len(cls), "tarefas": k}


def cmd_resumo(a):
    res = {}
    for p in a.arquivos:
        d = json.load(open(p)); nome = os.path.basename(p).replace(".json", "")
        res[nome] = d["resultados"]
        print("==", nome, json.dumps(resumo_de(d["resultados"]), ensure_ascii=False), "rss_max_mb=%s" % d.get("rss_max_mb"))
        por = {}
        for r in d["resultados"]:
            k = ("N%d" % r["nivel"]) + ("" if r["variante"] == "original" else "/" + r["variante"])
            por.setdefault(k, []).append(r["estrito"])
        print("   ", " ".join("%s=%d/%d" % (k, sum(v), len(v)) for k, v in sorted(por.items())))
    for par in a.pares or []:
        x, y = par.split(":")
        print("%s − %s" % (x, y), bootstrap(res[x], res[y]))


def main():
    ap = argparse.ArgumentParser(prog="e17")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("dados")
    p = sp.add_parser("vazao"); p.add_argument("--segundos", type=float, default=180)
    p = sp.add_parser("treinar"); p.add_argument("--semente", type=int, required=True); p.add_argument("--minutos", type=float, required=True)
    p.add_argument("--min-passos", type=int, required=True); p.add_argument("--saida", required=True)
    p = sp.add_parser("avaliar")
    p.add_argument("--sistema", required=True); p.add_argument("--ablacao", choices=["sem_pedido", "sem_exemplos", "sem_feedback"])
    p.add_argument("--particoes", nargs="+", required=True); p.add_argument("--niveis", nargs="*", type=int)
    p.add_argument("--so-originais", action="store_true"); p.add_argument("--orcamento", type=int, default=10)
    p.add_argument("--orcamento-mult", type=int, default=0); p.add_argument("--tempo", type=float, default=60.0)
    p.add_argument("--semente", type=int, default=1); p.add_argument("--threads", type=int, default=2); p.add_argument("--saida", required=True)
    p = sp.add_parser("resumo"); p.add_argument("arquivos", nargs="+"); p.add_argument("--pares", nargs="*")
    a = ap.parse_args()
    {"dados": cmd_dados, "vazao": cmd_vazao, "treinar": cmd_treinar, "avaliar": cmd_avaliar, "resumo": cmd_resumo}[a.cmd](a)


if __name__ == "__main__":
    main()

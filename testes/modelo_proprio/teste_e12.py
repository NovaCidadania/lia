#!/usr/bin/env python3
"""Testes do E12 (gerador novo sem nomear a edição, runtime com feedback observável, verificador por espaço de versões, especialista
CEGIS, pares contrafactuais que diferem só no feedback, filtro de atalhos, isolamento treino/avaliação, rede e portão).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e12.py"""
import collections, copy, json, os, random, shutil, stat, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e12_tarefas as T, e12_ambiente as E, e12_cli as C, e12_modelo as MO  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


def grupos(part, n, semente=3):
    r = random.Random(semente)
    fams = T.particao_familias(part)
    out = []
    i = 0
    while len(out) < n:
        ms, _ = T.gerar_grupo(r, part, r.choice(fams), "tst|%s|%d" % (part, i))
        i += 1
        if ms and all(E.especialista_viavel(w)[0] for w in ms):
            out.append(ms)
    return out


GS = grupos("treino", 40)
MUNDOS = [w for g in GS for w in g]


def teste_particoes():
    tr = set(T.particao_familias("treino"))
    for p in ("dev_novas", "dev_composicoes", "teste_novas", "teste_composicoes"):
        checar(not (tr & set(T.particao_familias(p))), "famílias de %s não aparecem no treino" % p)
    checar(not (set(T.particao_familias("dev_novas")) & set(T.particao_familias("teste_novas"))), "agg novo do dev ≠ agg novo do teste")
    checar(not (set(T.particao_familias("dev_composicoes")) & set(T.particao_familias("teste_composicoes"))), "composições reservadas disjuntas")
    checar(set(T.particao_familias("treino")) == set(T.particao_familias("dev_conhecidas")), "dev_conhecidas usa as famílias do treino")


def teste_pedido_sem_edicao():
    ruins = 0
    for w in MUNDOS:
        txt = w["pedido"]["texto"].split("Exemplos:")[0]
        palavras = set(txt.replace(".", " ").replace(",", " ").split())
        if any(op in txt for op in (">", "<", "==", "!=", " + ", "%")) or palavras & {"max", "min", "maior", "menor"}:
            ruins += 1
        if any(str(v) in txt.split() for v in w["verdade"] if isinstance(v, int) and v not in (1,)):
            ruins += 1
    checar(ruins == 0, "o pedido (propriedades) não nomeia operador nem constante", ruins)
    for w in MUNDOS:
        f = T.compilar(w["fonte_d"])
        if all(T.rodar(f, xs, k) == y for xs, k, y in w["pedido"]["exemplos"]):
            checar(False, "D falha em algum exemplo", w["id"]); return
    checar(True, "D falha em pelo menos um exemplo do pedido")
    mult = 0
    for g in GS:
        if g[0]["classe"] == "determinada":
            continue
        mu = E.Mundo(T.visao_runtime(g[0]))
        mult += len({mu.tab.cls[i] for i in mu.consistentes([])}) >= 2
    checar(mult == sum(g[0]["classe"] != "determinada" for g in GS), "ambíguas/insuficientes: mais de um candidato passa no pedido")


def teste_runtime():
    w = MUNDOS[0]
    rv = T.visao_runtime(w)
    checar(not ({"ocultos", "validacao", "verdade", "plano_ouro", "fonte_verdade", "classe", "referencia_fonte"} & set(rv)), "visão de runtime sem rótulos")
    try:
        E.Mundo(w); recusou = False
    except AssertionError:
        recusou = True
    checar(recusou, "o runtime recusa a tarefa com rótulos do avaliador")
    mu = E.Mundo(rv)
    est = E.estado_inicial(mu)
    checar(E.validar_estado(est), "estado selado com hash")
    e2 = E.passo(mu, est, {"acao": "editar", "sitio": 99, "valor": ">"})
    checar(not e2["historico"][-1]["valida"] and e2["edicoes"] == {} and len(e2["historico"]) == 1, "ação inválida não muda o código e consome orçamento")
    s = next(i for i in range(mu.S) if len(mu.perms[i]) > 1)
    v = next(x for x in mu.perms[s] if x != mu.d[s])
    e3 = E.passo(mu, est, {"acao": "editar", "sitio": s, "valor": v})
    checar(e3["edicoes"] == {str(s): v}, "editar aplica a edição")
    e4 = E.passo(mu, e3, {"acao": "desfazer"})
    checar(e4["edicoes"] == {} and e4["decisao"] in (None, "verificada"), "desfazer restaura")
    e5 = E.passo(mu, est, {"acao": "testar", "teste": 0})
    vis = E.visao(mu, e5)
    checar(vis["linhas"][mu.ne]["esperado"] is not None and all(ln["esperado"] is None for ln in vis["linhas"][mu.ne + 1:]),
           "só o teste executado revela o esperado")
    checar(E.validar_acao({"acao": "testar", "teste": 0}, mu, e5) == "teste_ja_revelado", "não repete teste revelado")
    e = est
    for _ in range(E.ORCAMENTO):
        if e["decisao"]:
            break
        e = E.passo(mu, e, {"acao": "desfazer"})
    checar(e["decisao"] == "orcamento", "orçamento esgotado encerra sem 'verificada'")
    # o verificador só aceita com espaço de versões de uma única classe
    acc = 0
    for w in MUNDOS:
        mu = E.Mundo(T.visao_runtime(w))
        fim = E.episodio(mu, E.especialista)
        if fim["decisao"] == "verificada":
            acc += 1
            V = mu.consistentes(fim["revelados"])
            assert len({mu.tab.cls[i] for i in V}) == 1
    checar(acc > 0, "verificada só com espaço de versões de uma classe (%d episódios)" % acc)
    w2 = copy.deepcopy(MUNDOS[0]); w2["ocultos"] = []; w2["validacao"] = []; w2["verdade"] = [0]; w2["plano_ouro"] = {}
    a, b = E.Mundo(T.visao_runtime(MUNDOS[0])), E.Mundo(T.visao_runtime(w2))
    checar(E.visao(a, E.estado_inicial(a)) == E.visao(b, E.estado_inicial(b)), "visão independe dos ocultos, da verdade e do plano")


def teste_contrafactuais():
    n = mudou = 0
    for g in GS:
        if len(g) != 2 or g[0]["classe"] != "ambigua":
            continue
        mus = [E.Mundo(T.visao_runtime(w)) for w in g]
        checar(mus[0].t["fonte_d"] == mus[1].t["fonte_d"] and mus[0].t["pedido"] == mus[1].t["pedido"] and mus[0].t["testes"] == mus[1].t["testes"],
               "par: mesmo código, pedido e entradas de teste (%s)" % g[0]["grupo"])
        p = E.par_contrafactual(mus)
        if p is None:
            continue
        n += 1
        va, aa, vb, ab = p
        checar(va != vb and E.mascarar_feedback(va) == E.mascarar_feedback(vb), "estado do par difere só no feedback (%s)" % g[0]["grupo"])
        mudou += aa != ab
        voc = MO.vocabulario([{"visao": va}, {"visao": vb}])
        ca, cb = MO.codificar(va, voc, "sem_feedback"), MO.codificar(vb, voc, "sem_feedback")
        checar(all(ca[k].equal(cb[k]) for k in ("tok", "pos", "sit", "lin", "glob")), "sem feedback, as entradas do par são idênticas")
    checar(n > 0 and mudou == n, "o alvo correto muda com o feedback em todos os pares (%d)" % n)


def teste_especialista_e_bases():
    for g in GS:
        if len(g) == 2:
            mus = [E.Mundo(T.visao_runtime(w)) for w in g]
            a0, a1 = E.especialista(mus[0], E.estado_inicial(mus[0])), E.especialista(mus[1], E.estado_inicial(mus[1]))
            if a0 != a1:
                checar(False, "especialista age igual nos dois mundos antes de qualquer evidência", g[0]["grupo"]); return
    checar(True, "especialista age igual nos dois mundos antes de qualquer evidência (não usa a verdade)")
    res = collections.Counter()
    for w in MUNDOS:
        mu = E.Mundo(T.visao_runtime(w))
        for nm, pol in (("regras", E.politica_regras), ("busca", E.politica_busca), ("aleatorio", E.politica_aleatoria(1))):
            m = E.medir(w, mu, E.episodio(mu, pol))
            res[nm] += m["acoes"] <= E.ORCAMENTO
        p = E.previa_regras(mu)
        res["previa_editar"] += p["acao"] == "editar"
    checar(all(res[nm] == len(MUNDOS) for nm in ("regras", "busca", "aleatorio")), "linhas de base respeitam o orçamento", dict(res))
    checar(res["previa_editar"] == len(MUNDOS), "tentativa prévia das regras é uma edição plausível")


def teste_atalhos():
    exs = [{"chave": "a", "alvo": {"acao": "desfazer"}}] * 8 + [{"chave": "a", "alvo": {"acao": "testar", "teste": 1}}] * 2 \
        + [{"chave": "b", "alvo": {"acao": "abster"}}] * 3
    f, rem = C.filtrar_atalhos(exs, 1)
    cnt = collections.Counter((x["chave"], json.dumps(x["alvo"])) for x in f)
    checar(cnt[("a", json.dumps({"acao": "desfazer"}))] == 2 and cnt[("b", json.dumps({"acao": "abster"}))] == 0 and rem == 9,
           "filtro de atalhos limita a ação mais frequente por chave a 50 % (chave determinística é removida)", (cnt, rem))


def teste_dados_isolados():
    d = tempfile.mkdtemp()
    old = dict(C.N_PART)
    try:
        for k in C.N_PART:
            C.N_PART[k] = 6
        C.N_PART["treino"] = 20
        C.main(["dados", "--saida", os.path.join(d, "x"), "--processos", "2"])
        m = json.load(open(os.path.join(d, "x", "manifesto.json")))
        checar(m["sobreposicao_fonte_d_treino_avaliacao"] == 0 and m["sobreposicao_fonte_d_treino_validacao"] == 0,
               "nenhuma fonte defeituosa de avaliação/validação no treino")
        for p in T.AVALIACAO:
            cam = os.path.join(d, "x", "tarefas_%s.jsonl" % p)
            ro = not (os.stat(cam).st_mode & stat.S_IWUSR)
            checar(ro == p.startswith("teste_"), "permissão de %s (%s)" % (p, "0444" if ro else "gravável"))
        aval = set()
        for p in ("dev_conhecidas", "dev_novas", "dev_composicoes", "validacao"):
            aval |= {json.loads(l)["id"] for l in open(os.path.join(d, "x", "tarefas_%s.jsonl" % p))}
        ids = {json.loads(l)["tarefa"] for l in open(os.path.join(d, "x", "passos_recuperacao.jsonl"))}
        checar(ids and not (ids & aval) and all(i.startswith("e12|treino|") for i in ids), "passos de treino só de tarefas do treino")
        vis = [json.loads(l)["visao"] for l in open(os.path.join(d, "x", "passos_recuperacao.jsonl"))]
        proib = ("ocultos", "validacao", "verdade", "plano_ouro", "fonte_verdade", "esperados_testes", "classe")
        checar(not any(k in v for v in vis for k in proib), "visão de treino sem rótulos ocultos")
    finally:
        C.N_PART.clear(); C.N_PART.update(old)
        for root, _, fs in os.walk(d):
            for f in fs:
                os.chmod(os.path.join(root, f), 0o644)
        shutil.rmtree(d)


def teste_modelo():
    d = tempfile.mkdtemp()
    try:
        exs = []
        for w in MUNDOS[:30]:
            mu = E.Mundo(T.visao_runtime(w))
            passos, _ = E.trajetoria(mu, E.estado_inicial(mu))
            exs += [{"visao": v, "alvo": a, "tarefa": w["id"], "familia": w["familia"]} for v, a in passos]
        voc = MO.vocabulario(exs)
        x = exs[0]["visao"]
        c = MO.codificar(x, voc, "completo")
        checar(c["lin"].shape[1] == MO.F_LINHA and c["sit"].shape[1] == MO.F_SITIO and c["glob"].shape[0] == MO.F_GLOBAL, "dimensões das features")
        se = MO.codificar(x, voc, "sem_estado")
        checar(float(se["sit"].abs().sum()) == 0 and len(se["tok"]) == len(x["sitios"]), "sem_estado tira código e sítios")
        sp = MO.codificar(x, voc, "sem_pedido")
        checar(float(sp["glob"][:8].abs().sum()) == 0, "sem_pedido tira as propriedades")
        info = MO.treinar(exs, exs[:20], d, 1, "completo", passos=10, lote_n=8, avaliar_cada=5, log=lambda *_: None)
        checar(info["passos"] == 10 and os.path.exists(os.path.join(d, "politica.pt")), "treino curto salva checkpoint")
        rede, voc2, enc = MO.carregar(d)
        pol = MO.politica(rede, voc2, enc)
        mu = E.Mundo(T.visao_runtime(MUNDOS[0]))
        est = E.estado_inicial(mu)
        checar(E.validar_acao(pol(mu, est), mu, est) is None, "a rede só propõe ações válidas")
        fim = E.episodio(mu, pol)
        checar(fim["decisao"] in ("verificada", "pedir_contexto", "abster", "orcamento"), "episódio termina por decisão do runtime/política")
        for a in (x for x in exs if x["alvo"]["acao"] == "editar"):
            s = a["visao"]["sitios"][a["alvo"]["sitio"]]
            if MO.idx_val(s["classe"], MO.val_idx(s["classe"], a["alvo"]["valor"], s["valor_d"]), s["valor_d"]) != a["alvo"]["valor"]:
                checar(False, "codificação de valor é inversível"); break
        else:
            checar(True, "codificação de valor é inversível")
    finally:
        shutil.rmtree(d)


def teste_portao():
    def ep(nm_ok, i, part="dev_conhecidas", ini="limpo", rec=False, falso=False):
        return {"tarefa": "t%d" % i, "grupo": "g%d" % i, "familia": "f%d" % (i % 7), "sucesso_estrito": nm_ok, "falso_concluido": falso,
                "particao": part, "inicio": ini, "recuperacao": rec}
    idx = [(i, ["dev_conhecidas", "dev_novas"][i % 2], ["limpo", "tentativa"][(i // 2) % 2]) for i in range(40)]
    bom = lambda: [ep(True, i, p, s, s == "tentativa") for i, p, s in idx]  # noqa: E731
    ruim = lambda: [ep(False, i, p, s, s == "tentativa") for i, p, s in idx]  # noqa: E731
    pb = lambda ok: [{"grupo": "g%d" % i, "familia": "f%d" % (i % 7), "flip_correto": ok} for i in range(30)]  # noqa: E731
    res = {"episodios": {}, "pares": {}}
    for nm in C.SIMPLES + ("exaustivo",):
        res["episodios"][nm] = ruim(); res["pares"][nm] = pb(False)
    for k in (1, 2):
        res["episodios"]["P-completo-s%d" % k] = bom(); res["pares"]["P-completo-s%d" % k] = pb(True)
        for v in ("sem_feedback", "sem_pedido", "imitacao", "sem_estado"):
            res["episodios"]["P-%s-s%d" % (v, k)] = ruim(); res["pares"]["P-%s-s%d" % (v, k)] = pb(False)
    p = C.portao(res, 1)
    checar(p["passa"] and set(p["criterios"]) == {"G1a", "G1b", "G2a", "G2b", "G3", "G4", "G5"}, "portão com 7 critérios", p["criterios"])
    res["episodios"]["P-completo-s1"][0]["falso_concluido"] = True
    checar(not C.portao(res, 1)["criterios"]["G4"], "um falso concluído reprova G4")
    res["episodios"]["P-completo-s1"][0]["falso_concluido"] = False
    res["pares"]["P-completo-s1"] = pb(False)
    q = C.portao(res, 1)["criterios"]
    checar(not q["G3"] and not q["G2b"], "flip no acaso reprova G2b e G3")


if __name__ == "__main__":
    for f in (teste_particoes, teste_pedido_sem_edicao, teste_runtime, teste_contrafactuais, teste_especialista_e_bases, teste_atalhos,
              teste_dados_isolados, teste_modelo, teste_portao):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

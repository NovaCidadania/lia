#!/usr/bin/env python3
"""Testes do E11b (ambiente de ações com pré-condições, estado com hash, feedback sem ocultos, só o runtime declara 'verificada',
especialista com recuperação, linhas de base, codificação/ablações, treino curto, portão B).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e11b.py"""
import copy, json, os, random, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import e11_tarefas as T, e11b_ambiente as E, e11b_cli as C, e11b_modelo as MO  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


TS, _ = T.gerar_particao("treino", 8, 11)
CACHE = tempfile.mkdtemp()


def teste_ambiente():
    t = TS[0]
    amb = E.Ambiente(t, CACHE)
    est = E.estado_inicial(amb, t["id"])
    checar(E.validar_estado(est), "estado inicial válido e selado")
    est2 = E.passo(amb, est, {"acao": "editar", "sitio": 999, "valor": "maior"})
    checar(not est2["historico"][-1]["valida"] and est2["edicoes"] == {} and len(est2["historico"]) == 1, "ação inválida não muda o código e consome orçamento")
    s0 = amb.sts[0]
    v = E.valores_validos(s0)[0]
    est3 = E.passo(amb, est, {"acao": "editar", "sitio": 0, "valor": v})
    checar(est3["edicoes"] == {"0": v} and est3["feedback"] is not None, "editar aplica a edição e devolve feedback")
    est4 = E.passo(amb, est3, {"acao": "desfazer"})
    checar(est4["edicoes"] == {} and est4["feedback"] == est["feedback"], "desfazer restaura o código anterior")
    if len(amb.sts) >= 3:
        e = est
        for j in range(3):
            e = E.passo(amb, e, {"acao": "editar", "sitio": j, "valor": E.valores_validos(amb.sts[j])[0]})
        checar(e["historico"][-1]["motivo"] == "mais_de_dois_sitios" or e["decisao"] is not None, "no máximo dois sítios editados (código em C)")
    e = est
    for _ in range(E.ORCAMENTO):
        e = E.passo(amb, e, {"acao": "desfazer"})
    checar(e["decisao"] in ("abstem", "so_visiveis") and len(e["historico"]) == E.ORCAMENTO, "orçamento esgotado encerra sem 'verificada'")
    t2 = copy.deepcopy(t); t2["oculto"] = []; t2["referencia"] = "x"; t2["plano_ouro"] = None
    a2 = E.Ambiente(t2)
    checar(a2.feedback({}) == E.Ambiente(t).feedback({}), "feedback independe dos ocultos, da referência e do ouro")
    d = E.episodio(t, lambda amb, est: {"acao": "editar", "sitio": t["plano_ouro"]["edicoes"][len(est["edicoes"]) % len(t["plano_ouro"]["edicoes"])]["sitio"],
                                         "valor": t["plano_ouro"]["edicoes"][len(est["edicoes"]) % len(t["plano_ouro"]["edicoes"])]["valor"]}, CACHE)
    m = E.medir(t, d, CACHE)
    checar(not m["falso_concluido"], "episódio com as edições-ouro não gera falso concluído", m)


def teste_especialista():
    ok = 0
    for t in TS:
        passos, fim = E.trajetoria_especialista(t, random.Random(3), CACHE, p_desvio=1.0)
        alvos = [(a, alvo) for _, a, alvo in passos]
        if alvos and alvos[0][0]["acao"] == "editar" and len(alvos) > 1 and alvos[1][0]["acao"] == "desfazer":
            checar(not alvos[0][1] and alvos[1][1], "edição de desvio não é alvo; o desfazer seguinte é (%s)" % t["id"])
        d = {"decisao": fim["decisao"], "plano": E.Ambiente.plano(fim["edicoes"]) if fim["edicoes"] else None, "primeira_edicao": None, "acoes": 0, "invalidas": 0}
        ok += E.medir(t, d, CACHE)["sucesso_estrito"]
    checar(ok == len(TS), "o especialista resolve todas as tarefas (verificada ou pede contexto)", ok)


def teste_linhas_de_base():
    ex = E.expectativas("A função f deveria: retorna a soma dos elementos de xs que são maiores ou iguais a k multiplicados por 3.")
    checar(ex["cmp"] == "maior_igual" and ex["arit"] == "multiplicar" and 3 in ex["nums"], "regras leem a expectativa do texto", ex)
    for nm, pol in (("regras", E.politica_regras), ("busca", E.politica_busca), ("aleatorio", E.politica_aleatoria(1))):
        ms = [E.medir(t, E.episodio(t, pol, CACHE), CACHE) for t in TS]
        checar(all(m["acoes"] <= E.ORCAMENTO for m in ms), "%s respeita o orçamento" % nm)


def teste_modelo():
    d = tempfile.mkdtemp()
    try:
        exs = []
        for t in TS:
            passos, _ = E.trajetoria_especialista(t, random.Random(1), CACHE)
            amb = E.Ambiente(t, CACHE)
            exs += [{"tarefa": t["id"], "familia": t["familia"], "visao": MO.visao(amb, est), "alvo": a} for est, a, alvo in passos if alvo]
        voc = MO.vocabulario(exs, 1)
        x = exs[0]["visao"]
        c, sp, se, sf = (MO.codificar(x, voc, v) for v in ("completo", "sem_pedido", "sem_estado", "sem_feedback"))
        checar(len(sp["txt"]) == 2 and len(c["txt"]) > 5, "sem_pedido remove o texto")
        checar(all(sum(f[:-4]) == 0 for f in se["sitios"]) and any(sum(f[:-4]) > 0 for f in c["sitios"]), "sem_estado deixa nos sítios só a posição")
        checar(sum(sf["estado"][:20]) == 0 and sum(c["estado"][:20]) > 0, "sem_feedback zera as relações dos visíveis")
        checar(not ({x["nome"]} | set(x["params"])) & set(MO.palavras(x)) and "<f>" in MO.palavras(x) and "<p0>" in MO.palavras(x),
               "nomes do código são anonimizados no texto")
        info = MO.treinar(exs, exs[:10], d, 1, "completo", passos=8, lote=8, avaliar_cada=4, log=lambda *_: None)
        checar(info["passos"] == 8 and os.path.exists(os.path.join(d, "politica.pt")) and info["abortado"] is None, "treino curto salva o checkpoint")
        rede, voc2, var = MO.carregar(d)
        pol = MO.politica(rede, voc2, var)
        t = TS[0]
        amb = E.Ambiente(t, CACHE)
        a = pol(amb, E.estado_inicial(amb, t["id"]))
        checar(E.validar_acao(a, amb, E.estado_inicial(amb, t["id"])) is None, "a política só propõe ações válidas")
        res = E.episodio(t, pol, CACHE)
        checar(res["decisao"] in ("verificada", "so_visiveis", "abstem", "pedir_contexto", "abster"), "episódio da rede termina com decisão do runtime/política")
    finally:
        shutil.rmtree(d)


def teste_cli():
    esq = C.esqueletos_avaliacao()
    fams = [f for f in T.familias() if T.particao_familia(f) == "teste"]
    checar(len(esq) > len(fams), "esqueletos de avaliação calculados das famílias (sem ler arquivos)")
    d = tempfile.mkdtemp()
    try:
        json.dump({"passa": False}, open(os.path.join(d, "pa.json"), "w"))
        try:
            C.main(["dados", "--dados-a", d, "--portao-a", os.path.join(d, "pa.json"), "--saida", os.path.join(d, "b")])
            recusou = False
        except SystemExit:
            recusou = True
        checar(recusou and not os.path.exists(os.path.join(d, "b")), "E11b recusa gerar treino sem o portão A")
    finally:
        shutil.rmtree(d)
    m = {"familia": "f", "sucesso_estrito": True, "falso_concluido": False, "primeira_ok": True, "n_defeitos": 2}
    mz = dict(m, sucesso_estrito=False, primeira_ok=False)
    R = {part: {**{nm: [mz] * 4 for nm in C.SIMPLES}, "P-completo-s1": [dict(m, familia="f%d" % i) for i in range(4)],
                **{"P-%s-s1" % v: [dict(mz, familia="f%d" % i) for i in range(4)] for v in ("sem_pedido", "sem_estado", "sem_feedback")}} for part in ("dev", "dev_ood")}
    for part in R:
        for nm in C.SIMPLES:
            R[part][nm] = [dict(mz, familia="f%d" % i) for i in range(4)]
    p = C.portao_b(R, 1)
    checar(p["passa"] and set(p["criterios"]) == {"B1_acima_da_melhor_simples_dev", "B2_acima_da_melhor_simples_dev_ood", "B3_zero_falsos_concluidos",
                                                  "B4_ablacoes_degradam"}, "portão B com os 4 critérios", p["criterios"])
    R["dev"]["P-completo-s1"][0]["falso_concluido"] = True
    checar(not C.portao_b(R, 1)["criterios"]["B3_zero_falsos_concluidos"], "um falso concluído reprova o portão B")


if __name__ == "__main__":
    try:
        for f in (teste_ambiente, teste_especialista, teste_linhas_de_base, teste_modelo, teste_cli):
            f()
    finally:
        shutil.rmtree(CACHE)
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

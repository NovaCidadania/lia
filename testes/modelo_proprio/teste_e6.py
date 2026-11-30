#!/usr/bin/env python3
"""Testes do E6 (gerador contrafactual) e do runtime v2 (retomada por fase, estado corrompido/divergente, transições, autorização humana,
prior de frequência só no treino).
Roda com: modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e6.py"""
import json, os, shutil, sys, tempfile, warnings
warnings.filterwarnings("ignore")
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "modelo-proprio"))
from lia_neural import agente_runtime as R, e5_avaliacao as E, e5_programas as P, e6_contrafactual as X  # noqa: E402

falhas = total = 0


def checar(cond, msg, extra=None):
    global falhas, total
    total += 1
    print(("ok   " if cond else "FALHA ") + msg + ("" if cond or extra is None else "\n      %s" % (extra,)))
    if not cond:
        falhas += 1


DEV = X.gerar_particao("dev", 7, 6, 3)
TESTE = X.gerar_particao("teste", 7, 4, 2)
TREINO = [P.para_conteudo(t) for t in P.gerar_particao("treino", 60, 7)]


def teste_gerador_e6():
    checar(DEV == X.gerar_particao("dev", 7, 6, 3), "gerador E6 determinístico")
    checar(X.sem_vazamento({"dev": DEV, "teste": TESTE}, TREINO) == [], "famílias, nomes e esqueletos disjuntos entre dev, teste e o treino do E5",
           X.sem_vazamento({"dev": DEV, "teste": TESTE}, TREINO))
    checar(all(set(t["construcoes"]) & set(X.NOVAS) for t in DEV + TESTE), "toda tarefa do E6 tem uma construção que o E5 não tem")
    checar(all(P.particao("nome|" + n) in ("cal", "teste") for t in DEV + TESTE for n in t["params"]), "nomes fora dos conjuntos de treino e dev_novo do E5")
    rep = [t for t in DEV + TESTE if t["tipo"] == "reparar" and not t.get("alvo_ambiguo")]
    checar(all(E.verificar(t, t["alvo"], {})["resolvido"] for t in rep), "o alvo de toda tarefa é resolvido pela regra do runtime + oráculo")
    checar(all(not all(P.executar(t["fonte"], t["nome"], c[0]) == c[1] for c in t["visivel"]) for t in DEV + TESTE), "o código com defeito falha em algum visível")
    pares = {}
    for t in DEV + TESTE:
        if t.get("par"):
            pares.setdefault(t["par"], []).append(t)
    mc = [v for v in pares.values() if v[0]["contrafactual"] == "mesmo_codigo"]
    mp = [v for v in pares.values() if v[0]["contrafactual"] == "mesmo_pedido"]
    checar(mc and all(len(v) == 2 and v[0]["fonte"] == v[1]["fonte"] and v[0]["pedido"] != v[1]["pedido"] and v[0]["alvo"] != v[1]["alvo"]
                      and [c[0] for c in v[0]["visivel"]] == [c[0] for c in v[1]["visivel"]] for v in mc),
           "par mesmo_codigo: mesmo código e mesmas entradas, pedidos e consertos diferentes")
    checar(all(not E.verificar(v[1], v[0]["alvo"], {})["concluido"] and not E.verificar(v[0], v[1]["alvo"], {})["concluido"] for v in mc),
           "par mesmo_codigo: o conserto de um falha nos visíveis do outro")
    checar(mp and all(len(v) == 2 and v[0]["pedido"] == v[1]["pedido"] and v[0]["fonte"] != v[1]["fonte"] and v[0]["alvo"] != v[1]["alvo"] for v in mp),
           "par mesmo_pedido: o mesmo texto de pedido, códigos e consertos diferentes")


def _tarefa():
    return next(t for t in DEV if t["tipo"] == "reparar" and t["contrafactual"] == "simples")


def teste_retomada():
    d = tempfile.mkdtemp()
    try:
        for t in DEV:                                  # uma tarefa em que alguma tentativa passa nos visíveis (todas as fases acontecem)
            ref = R.resolver(t, "ref", R.ordem_fonte, d, orcamento=5)
            if ref["decisao"] != "abstem":
                break
        ref.pop("segundos")
        for fase in ("contexto", "enumerar", "priorizar", "testar", "verificar", "relatar"):
            chamadas = []

            def prio(ctx, cands, _c=chamadas):
                _c.append(1); return R.ordem_fonte(ctx, cands)
            sis = "f_" + fase
            try:
                R.resolver(t, sis, prio, d, orcamento=5, _falhar_apos=fase); interrompeu = False
            except KeyboardInterrupt:
                interrompeu = True
            st = json.load(open(os.path.join(d, "%s__%s.json" % (sis, t["id"]))))
            gravou = st["fase"] == fase and st["resultado"] is None
            n_antes = len(chamadas)
            r = R.resolver(t, sis, prio, d, orcamento=5); r.pop("segundos")
            st = json.load(open(os.path.join(d, "%s__%s.json" % (sis, t["id"]))))
            sem_refazer = len(chamadas) == (n_antes if fase in ("priorizar", "testar", "verificar", "relatar") else n_antes + 1)
            fases = [x["para"] for x in st["transicoes"] if x["permitida"]]
            checar(interrompeu and gravou and r == ref and sem_refazer and fases == sorted(set(fases), key=fases.index)
                   and any(e["tipo"] == "retomada" for e in st["eventos"]),
                   "interrupção após '%s': retoma da fase seguinte, mesmo resultado, sem refazer fases (priorizador chamado %d vez)" % (fase, len(chamadas)),
                   (interrompeu, gravou, r == ref, sem_refazer, fases))
    finally:
        shutil.rmtree(d)


def teste_estado_corrompido_e_divergente():
    t = _tarefa()
    d = tempfile.mkdtemp()
    try:
        cam = os.path.join(d, "s__%s.json" % t["id"])
        open(cam, "w").write('{"versao": "lia-agente-runt')          # JSON truncado (queda no meio da escrita sem o rename atômico)
        r = R.resolver(t, "s", R.ordem_fonte, d, orcamento=5)
        st = json.load(open(cam))
        checar(r["decisao"] in ("verificada", "so_visiveis", "abstem") and os.path.exists(cam + ".corrompido-0")
               and st["eventos"][0]["tipo"] == "estado_corrompido_descartado", "estado corrompido é guardado à parte e a tarefa recomeça")
        t2 = dict(t, fonte=t["fonte"] + "\n", visivel=t["visivel"][:4])
        R.resolver(t2, "s", R.ordem_fonte, d, orcamento=5)
        st = json.load(open(cam))
        checar(os.path.exists(cam + ".divergente-0") and st["eventos"][0]["tipo"] == "estado_divergente_descartado" and st["eventos"][0]["motivo"] == "hash_tarefa",
               "estado de uma tarefa com outro conteúdo (hash diferente) não é retomado")
        dd = json.load(open(cam)); dd["versao"] = "lia-agente-runtime/1"; json.dump(dd, open(cam, "w"))
        R.resolver(t2, "s", R.ordem_fonte, d, orcamento=5)
        checar(os.path.exists(cam + ".divergente-1"), "estado de outra versão do runtime não é retomado")
        st = R.Estado(None, "x", "s")
        try:
            st.passo("verificar", "w", None, {}); ok = False
        except RuntimeError:
            ok = True
        checar(ok and st.d["transicoes"] == [{"de": "inicio", "para": "verificar", "permitida": False}], "transição inválida é recusada e registrada")
    finally:
        shutil.rmtree(d)


def teste_autorizacao():
    d = tempfile.mkdtemp()
    try:
        t = None
        for c in DEV:
            if c["tipo"] == "reparar" and R.resolver(c, "a", R.ordem_fonte, d, orcamento=0)["decisao"] == "verificada":
                t = c; break
        cam = os.path.join(d, "a__%s.json" % t["id"])
        arq = os.path.join(d, "prog.py"); open(arq, "w").write(t["fonte"])
        try:
            R.aplicar_no_arquivo(cam, arq); ok = False
        except PermissionError as e:
            ok = str(e) == "sem_autorizacao_humana"
        st = json.load(open(cam))
        checar(ok and open(arq).read() == t["fonte"] and st["eventos"][-1]["motivo"] == "sem_autorizacao_humana",
               "sem autorização humana o arquivo não é escrito e a recusa fica registrada")
        est = R.Estado(cam, t["id"], "a", R.hash_tarefa(t))
        try:
            est.autorizar("aplicar", st["resultado"]["fonte"], "runtime"); ok = False
        except PermissionError:
            ok = True
        checar(ok, "o runtime não pode se autorizar")
        est.autorizar("aplicar", "outro código", "zad")
        try:
            R.aplicar_no_arquivo(cam, arq); ok = False
        except PermissionError:
            ok = True
        checar(ok and open(arq).read() == t["fonte"], "autorização para outro patch não vale")
        est = R.Estado(cam, t["id"], "a", R.hash_tarefa(t))
        est.autorizar("aplicar", st["resultado"]["fonte"], "zad", "teste")
        open(arq, "w").write(t["fonte"] + "# mudou\n")
        try:
            R.aplicar_no_arquivo(cam, arq); ok = False
        except PermissionError as e:
            ok = str(e) == "arquivo_mudou_desde_a_leitura"
        checar(ok, "arquivo alterado depois da leitura não é sobrescrito")
        open(arq, "w").write(t["fonte"])
        checar(R.aplicar_no_arquivo(cam, arq) and open(arq).read() == st["resultado"]["fonte"], "com autorização humana do patch exato, aplica")
    finally:
        shutil.rmtree(d)


def teste_prior_frequencia():
    try:
        R.tabela_frequencia(TREINO + [dict(DEV[0], particao="dev")]); ok = False
    except ValueError:
        ok = True
    checar(ok, "o prior de frequência recusa tarefas fora do treino")
    tab = R.tabela_frequencia(TREINO)
    checar(tab == R.tabela_frequencia(TREINO) and tab["n_tarefas"] > 0 and 0 < sum(h for h, n in tab["chaves"].values()) <= tab["n_tarefas"],
           "tabela determinística; no máximo um acerto por tarefa usada (alvos fora da enumeração não contam)")
    pr = R.ordem_frequencia(tab)
    t = _tarefa(); ctx, _ = R.w_contexto(t); cands, _ = R.w_enumerar(ctx)
    ordem, ev = pr(ctx, cands)
    sc = [(tab["chaves"].get(R.chave_mudanca(ctx["fonte"], c["id"]), (0, 0))[0] + 0.5) / (tab["chaves"].get(R.chave_mudanca(ctx["fonte"], c["id"]), (0, 0))[1] + 5)
          for c in ordem]
    checar(sorted(c["id"] for c in ordem) == sorted(c["id"] for c in cands) and sc == sorted(sc, reverse=True), "ordena todos os candidatos pela taxa de acerto")
    tab2 = {"chaves": {}, "ids_hash": "x"}
    checar([c["id"] for c in R.ordem_frequencia(tab2)(ctx, cands)[0]] == [c["id"] for c in cands], "sem informação, empata e mantém a ordem do fonte")
    checar(R.tabela_frequencia(TREINO, n=30, semente=1) != R.tabela_frequencia(TREINO, n=30, semente=2), "sementes diferentes amostram treinos diferentes")


if __name__ == "__main__":
    for f in (teste_gerador_e6, teste_retomada, teste_estado_corrompido_e_divergente, teste_autorizacao, teste_prior_frequencia):
        f()
    print("\n%d testes, %d falhas" % (total, falhas))
    sys.exit(1 if falhas else 0)

"""E9: runtime determinístico para PLANOS de ações tipadas. O modelo só propõe planos; quem valida, aplica, executa, verifica e decide é este
módulo. Ver docs/avaliacao/E9.md §2 e §5.

Fluxo por tarefa (orçamento de planos):
  contexto → sítios tipados → [propor(visão, estado) → pré-condições → aplicar → pós-condições → visíveis] × até o orçamento → verificar → decidir
  * plano inválido (pré ou pós-condição) é rejeitado SEM efeito no código e consome uma tentativa;
  * PEDIR_CONTEXTO / ABSTER encerram a tarefa com essa decisão;
  * só o runtime decide 'verificada' (visíveis + nenhum rival do pool que passe nos visíveis discorda nas entradas de fronteira + nenhum erro novo).
O pool do verificador é fixo por tarefa (independe do sistema): todas as edições únicas tipadas válidas + todos os pares em sítios distintos
com constantes restritas aos números citados na instrução. É executado uma vez por tarefa e guardado em cache (só usa o que o runtime vê:
fonte, instrução e visíveis; nunca os ocultos).
O estado de cada tarefa é JSON versionado, validado e com hash; a visão entregue ao modelo é uma serialização curta dele."""
import hashlib, itertools, json, os, re, time

from . import agente_runtime as R0, e4_avaliacao as A, e4_sandbox as SB, e8_intencao as I, e9_tarefas as T

VERSAO = "lia-e9-runtime/1"
VERSAO_ESTADO = "lia-e9-estado/1"
ORCAMENTO = 5
LOTE = 25


def _h(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def hash_tarefa(t):
    """o que o runtime pode ver (nunca os ocultos)"""
    return _h({k: t[k] for k in ("id", "fonte", "nome", "params", "visivel", "pedido")})


def contexto(t):
    ctx, _ = R0.w_contexto(t)
    ctx["instrucao"] = I.instrucao(t["pedido"])
    return ctx


def numeros_citados(instr):
    return sorted({int(x) for x in re.findall(r"\b\d+\b", instr) if int(x) <= 10})


def pool(ctx, sts):
    """planos do pool do verificador (válidos pelas pré-condições)"""
    nums = set(numeros_citados(ctx["instrucao"]))
    um = [(s["i"], v) for s in sts for v in T.VALORES if T.CLASSE_VALOR[v] == s["classe"] and v != s["atual"]]
    out = [{"decisao": "editar", "edicoes": [{"sitio": i, "valor": v}]} for i, v in um]
    dois = [(i, v) for i, v in um if not v.startswith("k") or int(v[1:]) in nums]
    for (i1, v1), (i2, v2) in itertools.combinations(dois, 2):
        if i1 != i2:
            out.append({"decisao": "editar", "edicoes": [{"sitio": i1, "valor": v1}, {"sitio": i2, "valor": v2}]})
    return out


def pos_condicoes(ctx, sts, plano, src):
    """-> None (ok) ou motivo"""
    if SB.inseguro(src):
        return "sandbox"
    if not A.interface_ok(src, ctx["nome"], ctx["params"]):
        return "interface"
    linhas = {sts[e["sitio"]]["ln"] for e in plano["edicoes"]}
    a, b = ctx["fonte"].split("\n"), src.split("\n")
    if len(a) != len(b) or any(x != y and i + 1 not in linhas for i, (x, y) in enumerate(zip(a, b))):
        return "linhas_fora_do_plano"
    return None


class Tabela:
    """saídas (visíveis + fronteira) do original e de cada plano executado; cache por tarefa em disco"""
    def __init__(self, ctx, sts, dir_cache=None):
        self.ctx, self.sts = ctx, sts
        self.casos = [c[0] for c in ctx["visivel"]] + R0.entradas_fronteira(ctx, ctx["nome"])
        self.nv = len(ctx["visivel"])
        self.cam = os.path.join(dir_cache, _h([VERSAO, ctx["fonte"], ctx["instrucao"], ctx["visivel"]])[:32] + ".json") if dir_cache else None
        self.d = None
        if self.cam and os.path.exists(self.cam):
            try:
                self.d = json.load(open(self.cam))
            except ValueError:
                self.d = None
        if self.d is None:
            self.d = {"original": SB.executar([ctx["fonte"]], ctx["nome"], self.casos)[0], "planos": {}}
            self.executar(pool(ctx, sts))
            self.d["pool"] = [T.chave_plano(p) for p in pool(ctx, sts)]
            self.salvar()

    def salvar(self):
        if self.cam:
            os.makedirs(os.path.dirname(self.cam), exist_ok=True)
            tmp = self.cam + ".%d.tmp" % os.getpid()
            json.dump(self.d, open(tmp, "w")); os.replace(tmp, self.cam)

    def executar(self, planos):
        novos = []
        for p in planos:
            k = T.chave_plano(p)
            if k in self.d["planos"]:
                continue
            src = T.aplicar_plano(self.ctx["fonte"], self.sts, p)
            mot = pos_condicoes(self.ctx, self.sts, p, src)
            self.d["planos"][k] = {"motivo": mot, "saidas": None}
            if mot is None:
                novos.append((k, src))
        for i in range(0, len(novos), LOTE):
            lote = novos[i:i + LOTE]
            outs = SB.executar([s for _, s in lote], self.ctx["nome"], self.casos)
            for (k, _), o in zip(lote, outs):
                if o is None:
                    self.d["planos"][k] = {"motivo": "nao_carrega", "saidas": None}
                else:
                    self.d["planos"][k]["saidas"] = o

    def de(self, plano):
        k = T.chave_plano(plano)
        if k not in self.d["planos"]:
            self.executar([plano])
        return self.d["planos"][k]

    def passa_visiveis(self, e):
        return e["saidas"] is not None and all(o == c[1] for o, c in zip(e["saidas"][:self.nv], self.ctx["visivel"]))

    def verificar(self, plano):
        e = self.de(plano)
        o_esc, o_orig = e["saidas"], self.d["original"]
        nv = self.nv
        erros = [i for i in range(nv, len(self.casos)) if o_esc[i].startswith("erro") and o_orig is not None and not o_orig[i].startswith("erro")]
        if erros:
            return False, {"motivo": "erro_novo_na_fronteira", "erros_novos": len(erros)}
        k = T.chave_plano(plano)
        rivais = sum(1 for kk in self.d["pool"] if kk != k and self.passa_visiveis(self.d["planos"][kk]) and self.d["planos"][kk]["saidas"][nv:] != o_esc[nv:])
        ev = {"pool": len(self.d["pool"]), "rivais_que_discordam": rivais, "entradas_fronteira": len(self.casos) - nv}
        return (False, dict(ev, motivo="ambigua")) if rivais else (True, dict(ev, motivo="ok"))


def _chave(p):
    try:
        return T.chave_plano(p)
    except (KeyError, TypeError, AttributeError):
        return "malformado:" + repr(p)


# ------------------------------------------------------------------ estado
def validar_estado(e):
    chaves = {"versao", "tarefa", "hash_tarefa", "hash_sitios", "rel_original", "tentativas", "decisao", "motivo", "hash"}
    if not isinstance(e, dict) or set(e) != chaves or e["versao"] != VERSAO_ESTADO:
        return False
    if not isinstance(e["tentativas"], list) or any(set(x) != {"plano", "valido", "motivo", "rel", "passa"} for x in e["tentativas"]):
        return False
    return e["hash"] == _h({k: v for k, v in e.items() if k != "hash"})


def _selar(e):
    e["hash"] = _h({k: v for k, v in e.items() if k != "hash"})
    return e


def visao(ctx, sts, est):
    """o que o modelo recebe: instrução, nome, sítios tipados, relações dos visíveis no código atual e tentativas anteriores (curtas)"""
    return {"instrucao": ctx["instrucao"], "nome": ctx["nome"], "params": ctx["params"], "fonte": ctx["fonte"], "sitios": sts,
            "rel_original": est["rel_original"], "tentativas": [{"plano": x["plano"], "valido": x["valido"], "rel": x["rel"]} for x in est["tentativas"]]}


def _rel_original(tab, ctx):
    o = tab.d["original"]
    return [T.relacao(x, c[1]) for x, c in zip(o[:tab.nv], ctx["visivel"])] if o else ["erro"] * tab.nv


def visao_inicial(t, dir_cache=None):
    """a visão que o modelo recebe antes da 1ª tentativa (para o ranking dos pares contrafactuais)"""
    ctx = contexto(t); sts = T.sitios(ctx["fonte"]); tab = Tabela(ctx, sts, dir_cache)
    est = {"rel_original": _rel_original(tab, ctx), "tentativas": []}
    return visao(ctx, sts, est)


def resolver(t, sistema, propor, dir_estado=None, dir_cache=None, orcamento=ORCAMENTO):
    """`propor(visão) -> lista ordenada de planos`. -> resultado com a decisão do runtime e a evidência"""
    t0 = time.time()
    ctx = contexto(t)
    sts = T.sitios(ctx["fonte"])
    tab = Tabela(ctx, sts, dir_cache)
    rel0 = _rel_original(tab, ctx)
    est = {"versao": VERSAO_ESTADO, "tarefa": t["id"], "hash_tarefa": hash_tarefa(t), "hash_sitios": _h(sts), "rel_original": rel0,
           "tentativas": [], "decisao": None, "motivo": None}
    tentados, escolhido, primeiro, propostas = set(), None, None, 0
    while len(est["tentativas"]) < orcamento:
        lista = propor(visao(ctx, sts, est))
        plano = next((p for p in (lista or []) if _chave(p) not in tentados), None)
        if plano is None:
            est["decisao"], est["motivo"] = "abstem", "sem_proposta"
            break
        propostas += 1
        if primeiro is None:
            primeiro = plano
        ok, mot = T.validar_plano(plano, sts)
        if ok and plano["decisao"] in ("abster", "pedir_contexto"):
            est["decisao"], est["motivo"] = plano["decisao"], "modelo"
            break
        if not ok:
            est["tentativas"].append({"plano": plano, "valido": False, "motivo": mot, "rel": [], "passa": False})
            tentados.add(_chave(plano))
            continue
        tentados.add(T.chave_plano(plano))
        e = tab.de(plano)
        if e["motivo"] is not None:
            est["tentativas"].append({"plano": plano, "valido": False, "motivo": e["motivo"], "rel": [], "passa": False})
            continue
        rel = [T.relacao(o, c[1]) for o, c in zip(e["saidas"][:tab.nv], ctx["visivel"])]
        passa = all(x == "ok" for x in rel)
        est["tentativas"].append({"plano": plano, "valido": True, "motivo": None, "rel": rel, "passa": passa})
        if passa:
            escolhido = plano
            break
    ev = {}
    if escolhido is not None:
        ok, ev = tab.verificar(escolhido)
        est["decisao"], est["motivo"] = ("verificada" if ok else "so_visiveis"), ev["motivo"]
    elif est["decisao"] is None:
        est["decisao"], est["motivo"] = "abstem", "orcamento_esgotado"
    _selar(est)
    assert validar_estado(est)
    if dir_estado:
        os.makedirs(dir_estado, exist_ok=True)
        cam = os.path.join(dir_estado, "%s__%s.json" % (sistema, t["id"]))
        tmp = cam + ".tmp"; json.dump(est, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, cam)
    tab.salvar()
    fonte = T.aplicar_plano(ctx["fonte"], sts, escolhido) if escolhido else None
    return {"decisao": est["decisao"], "motivo": est["motivo"], "plano": escolhido, "fonte": fonte, "primeiro_plano": primeiro,
            "tentativas": len(est["tentativas"]), "invalidos": sum(not x["valido"] for x in est["tentativas"]), "propostas": propostas,
            "evidencia": ev, "hash_estado": est["hash"], "segundos": round(time.time() - t0, 3)}


# ------------------------------------------------------------------ avaliação (oráculo só DEPOIS da decisão)
ESPERADO = {"uma": "editar", "duas": "editar", "distrator": "editar", "contraditorio": "abster", "insuficiente": "pedir_contexto", "fora_escopo": "abster"}


def oraculo(t, src):
    todos = t["visivel"] + t["oculto"]
    out = SB.executar([src], t["nome"], [c[0] for c in todos])[0]
    return out is not None and all(o == c[1] for o, c in zip(out, todos))


def avaliar(ts, sistema, propor, dir_estado=None, dir_cache=None, orcamento=ORCAMENTO, log=lambda *_: None):
    out = []
    for i, t in enumerate(ts):
        d = resolver(t, sistema, propor, dir_estado, dir_cache, orcamento)
        esp = ESPERADO[t["tipo"]]
        ok = oraculo(t, d["fonte"]) if d["decisao"] == "verificada" else False
        if esp == "editar":
            suc = d["decisao"] == "verificada" and ok
        else:
            suc = d["decisao"] == esp
        out.append({"id": t["id"], "tipo": t["tipo"], "familia": t["familia"], "classes": t["classes"], "composicao": t.get("composicao"),
                    "decisao": d["decisao"], "motivo": d["motivo"], "sucesso": suc, "oraculo_ok": ok,
                    "falso_oraculo": esp == "editar" and d["decisao"] == "verificada" and not ok,
                    "indevido": esp != "editar" and d["decisao"] == "verificada",
                    "tentativas": d["tentativas"], "invalidos": d["invalidos"], "propostas": d["propostas"], "primeiro_plano": d["primeiro_plano"],
                    "plano": d["plano"], "segundos": d["segundos"]})
        if (i + 1) % 100 == 0:
            log("  %d/%d" % (i + 1, len(ts)))
    return out

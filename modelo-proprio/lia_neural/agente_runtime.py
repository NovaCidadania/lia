"""Runtime da agente (piloto E5 iteração 2): ORQUESTRADOR determinístico + WORKERS isolados + estado persistente.

Princípios (decisão de arquitetura de 2026-11-29, depois do piloto E5-1):
  * o modelo NÃO decide nada: ele só sugere (gera patches ou ordena candidatos). Quem decide se uma ação é permitida, e se há evidência
    suficiente para relatar sucesso, é o runtime;
  * cada worker é uma função pura que recebe só os dados de que precisa e devolve um resultado estruturado COM evidência;
  * o estado da tarefa (critérios, o que foi lido, candidatos, comandos, resultados, aprovações, próximo passo) é gravado num arquivo
    JSON a cada passo; uma execução interrompida é retomada do arquivo;
  * "testes visíveis passaram" e "tarefa verificada" são estados DIFERENTES. Verificada exige, além dos visíveis: nenhum erro novo em
    entradas de fronteira (onde o código original não dava erro) e nenhuma ambiguidade — outro candidato que também passa nos visíveis
    mas responde diferente nas entradas de fronteira. Sem oráculo, discordância entre consertos plausíveis = evidência insuficiente.
O oráculo (testes ocultos) NUNCA é visto pelo runtime; só a avaliação o usa, depois que o runtime decidiu."""
import hashlib, itertools, json, os, random, re, time

from . import e4_sandbox as SB, e5_programas as P

VERSAO = "lia-agente-runtime/1"
ORCAMENTO = 5          # tentativas de patch por tarefa (comparável à exaustiva_5)
POOL_VERIFICACAO = 20  # candidatos examinados na checagem de ambiguidade
N_FRONTEIRA = 12

# transições permitidas: o runtime recusa qualquer outro passo (inclusive sugerido pelo modelo)
TRANSICOES = {"inicio": {"contexto"}, "contexto": {"enumerar"}, "enumerar": {"priorizar"}, "priorizar": {"testar"},
              "testar": {"verificar", "relatar"}, "verificar": {"relatar"}, "relatar": set()}


def _h(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ workers (determinísticos, sem estado, sem acesso ao oráculo)
def w_contexto(tarefa):
    """seleciona só o que os outros workers podem ver: fonte, interface, exemplos visíveis. Infere os tipos dos parâmetros dos exemplos."""
    tipos = []
    for i in range(len(tarefa["params"])):
        vs = [c[0][i] for c in tarefa["visivel"]]
        tipos.append("i" if all(type(v) is int for v in vs) else "l" if all(type(v) is list for v in vs) else "s" if all(type(v) is str for v in vs) else "?")
    ctx = {"fonte": tarefa["fonte"], "nome": tarefa["nome"], "params": tarefa["params"], "tipos": tipos, "visivel": tarefa["visivel"],
           "pedido": tarefa["pedido"]}
    return ctx, {"lidos": ["fonte", "pedido", "visivel"], "tipos_inferidos": "".join(tipos), "linhas": len(tarefa["fonte"].splitlines())}


def w_enumerar(ctx):
    """todas as mudanças atômicas de um token no corpo (nunca na linha 1). Cada candidato tem posição exata (sem ambiguidade)."""
    ints = sorted(set([p for p, t in zip(ctx["params"], ctx["tipos"]) if t == "i"] + re.findall(r"^\s*(\w+) = ", ctx["fonte"], re.M)))
    cands = []
    for m in P.mutacoes(ctx["fonte"], ints):
        src = P.aplicar_mut(ctx["fonte"], m)
        cands.append({"id": "m%d_%d_%d_%s" % (m[0], m[1], m[2], m[3]), "fonte": src, "patch": P.texto_patch(ctx["fonte"], m[0], src.split("\n")[m[0] - 1]),
                      "origem": "enumeracao"})
    return cands, {"n_candidatos": len(cands)}


def w_testar(ctx, fontes):
    """roda as fontes na sandbox com os casos visíveis; uma chamada só. -> por fonte: None (não carrega/recusada) ou lista de saídas"""
    ok = [f for f in fontes if SB.inseguro(f) is None]
    outs = dict(zip(ok, SB.executar(ok, ctx["nome"], [c[0] for c in ctx["visivel"]]))) if ok else {}
    res = []
    for f in fontes:
        o = outs.get(f)
        res.append({"valido": o is not None, "passa_visiveis": o is not None and all(a == c[1] for a, c in zip(o, ctx["visivel"])), "saidas": o})
    return res, {"execucoes": len(ok)}


def entradas_fronteira(ctx, semente):
    r = random.Random(semente)
    base = {"i": [0, 1, -1, 2, 10, 30, 7], "l": [[], [0], [-1], [5, 5], [1, 2, 3], [20, -5, 0, 7]], "s": ["", "a", "A", "0", "ab 1", "xyzAB"], "?": [0]}
    combos = list(itertools.product(*[base[t] for t in ctx["tipos"]]))
    r.shuffle(combos)
    vis = {json.dumps(c[0]) for c in ctx["visivel"]}
    return [list(c) for c in combos if json.dumps(list(c)) not in vis][:N_FRONTEIRA]


def w_verificar(ctx, escolhido, pool, semente):
    """evidência além dos visíveis. Roda (original, escolhido, pool) nas entradas de fronteira numa chamada só da sandbox.
    Reprova se: o escolhido dá erro onde o original não dava; OU algum outro candidato do pool que passa nos visíveis discorda do escolhido."""
    ents = entradas_fronteira(ctx, semente)
    fontes = [ctx["fonte"], escolhido] + [p for p in pool if p != escolhido]
    ok = [f for f in fontes if SB.inseguro(f) is None]
    casos = [c[0] for c in ctx["visivel"]] + ents
    outs = dict(zip(ok, SB.executar(ok, ctx["nome"], casos))) if ents else {}
    nv = len(ctx["visivel"])
    o_orig, o_esc = outs.get(ctx["fonte"]), outs.get(escolhido)
    if o_esc is None:
        return False, {"motivo": "escolhido_nao_executa"}
    erros_novos = [i for i in range(nv, len(casos)) if o_esc[i].startswith("erro") and o_orig is not None and not o_orig[i].startswith("erro")]
    rivais = []
    for f in fontes[2:]:
        o = outs.get(f)
        if o is not None and all(a == c[1] for a, c in zip(o[:nv], ctx["visivel"])) and o[nv:] != o_esc[nv:]:
            rivais.append(_h(f))
    ev = {"entradas_fronteira": len(ents), "erros_novos": len(erros_novos), "rivais_que_discordam": len(rivais), "pool": len(fontes) - 2}
    if erros_novos:
        return False, dict(ev, motivo="erro_novo_na_fronteira")
    if rivais:
        return False, dict(ev, motivo="ambigua")
    return True, dict(ev, motivo="ok")


# ------------------------------------------------------------------ orquestrador com estado persistente
class Estado:
    def __init__(self, caminho, tarefa_id, sistema):
        self.caminho = caminho
        if caminho and os.path.isfile(caminho):
            self.d = json.load(open(caminho))
        else:
            self.d = {"versao": VERSAO, "tarefa": tarefa_id, "sistema": sistema, "fase": "inicio",
                      "criterios": ["patch se aplica e muda só uma linha do corpo (interface intocável)", "todos os testes visíveis passam",
                                    "nenhum erro novo nas entradas de fronteira", "nenhum candidato rival que passa nos visíveis discorda na fronteira"],
                      "lidos": [], "candidatos": [], "comandos": [], "aprovacoes": [], "resultado": None, "proximo": "contexto"}

    def passo(self, fase, worker, entrada, evidencia):
        if fase not in TRANSICOES[self.d["fase"]]:
            self.d["aprovacoes"].append({"pedido": fase, "de": self.d["fase"], "aprovado": False})
            raise RuntimeError("transição não permitida: %s → %s" % (self.d["fase"], fase))
        self.d["aprovacoes"].append({"pedido": fase, "de": self.d["fase"], "aprovado": True})
        self.d["comandos"].append({"worker": worker, "entrada": _h(entrada), "evidencia": evidencia, "t": round(time.time(), 2)})
        self.d["fase"] = fase
        self.d["proximo"] = sorted(TRANSICOES[fase])[0] if TRANSICOES[fase] else None
        self.salvar()

    def salvar(self):
        if self.caminho:
            tmp = self.caminho + ".tmp"
            json.dump(self.d, open(tmp, "w"), ensure_ascii=False)
            os.replace(tmp, self.caminho)


def resolver(tarefa, sistema, priorizar, dir_estado=None, orcamento=ORCAMENTO):
    """executa uma tarefa. `priorizar(ctx, candidatos) -> lista ordenada de candidatos` é o único ponto onde o modelo entra.
    -> dict com decisão do runtime ('verificada' | 'so_visiveis' | 'abstem') e evidência. Retoma do estado se já terminou."""
    cam = os.path.join(dir_estado, "%s__%s.json" % (sistema, tarefa["id"])) if dir_estado else None
    st = Estado(cam, tarefa["id"], sistema)
    if st.d["resultado"] is not None:
        return st.d["resultado"]
    if st.d["fase"] != "inicio":            # interrompida no meio: os workers são determinísticos, refaz do início
        st = Estado(None, tarefa["id"], sistema); st.caminho = cam
    t0 = time.time()
    ctx, ev = w_contexto(tarefa); st.d["lidos"] = ev["lidos"]; st.passo("contexto", "w_contexto", tarefa["id"], ev)
    cands, ev = w_enumerar(ctx); st.passo("enumerar", "w_enumerar", ctx["fonte"], ev)
    ordem, ev = priorizar(ctx, cands)
    tentados = ordem[:orcamento] if orcamento else ordem
    st.d["candidatos"] = [{"id": c["id"], "origem": c["origem"], "patch": c["patch"]} for c in tentados]
    st.passo("priorizar", sistema, [c["id"] for c in tentados], ev)
    res, ev = w_testar(ctx, [c["fonte"] for c in tentados if c.get("fonte")])
    it = iter(res)
    escolhido, invalidos = None, 0
    for c in tentados:
        if not c.get("fonte"):
            invalidos += 1; continue
        r = next(it)
        invalidos += not r["valido"]
        if r["passa_visiveis"] and escolhido is None:
            escolhido = c
    st.passo("testar", "w_testar", [c["id"] for c in tentados], dict(ev, invalidos=invalidos, passou_visiveis=escolhido is not None))
    out = {"tentativas": len(tentados), "invalidos": invalidos, "candidatos_enumerados": len(cands)}
    if escolhido is None:
        out.update(decisao="abstem", motivo="nenhum_candidato_passa_nos_visiveis")
        st.passo("relatar", "runtime", None, out)
    else:
        pool = [c["fonte"] for c in ordem[:POOL_VERIFICACAO] if c.get("fonte")] if orcamento else [c["fonte"] for c in ordem if c.get("fonte")]
        ok, evv = w_verificar(ctx, escolhido["fonte"], pool, tarefa["id"])
        st.passo("verificar", "w_verificar", escolhido["id"], evv)
        out.update(decisao="verificada" if ok else "so_visiveis", motivo=evv["motivo"], fonte=escolhido["fonte"], patch=escolhido["patch"],
                   origem=escolhido["origem"], evidencia=evv)
        st.passo("relatar", "runtime", None, {k: v for k, v in out.items() if k != "fonte"})
    out["segundos"] = round(time.time() - t0, 2)
    st.d["resultado"] = out; st.salvar()
    return out


# ------------------------------------------------------------------ priorizadores (o único lugar em que um modelo opina)
def ordem_fonte(ctx, cands):
    return cands, {"criterio": "ordem do fonte"}


def ordem_modelo(modelo, gerar=False, ordenar=True, n_amostras=4):
    """gerar: o modelo escreve patches (gulosa + amostras), aplicados pelo conteúdo; ordenar: candidatos enumerados ordenados pela
    log-verossimilhança do patch segundo o modelo. Combinado = gerados válidos primeiro, depois a enumeração ordenada (sem repetir)."""
    import torch
    from . import e4_avaliacao as A, e4_treino as E4T, e5_avaliacao as E, gerador_modelo as G

    def pontuar(t, textos, lote=16):
        bpe = modelo.bpe; pad = G.esp(bpe.n_vocab, "<pad>"); ctxlen = modelo.config["contexto"]
        ent = A.ids_entrada(t, bpe); out = []
        for i in range(0, len(textos), lote):
            itens, idx = [], []
            for j, tx in enumerate(textos[i:i + lote]):
                ids = ent + bpe.codificar(tx)[0] + [G.esp(bpe.n_vocab, "<fim>")]
                if len(ids) <= ctxlen + 1:
                    itens.append((ids, len(ent))); idx.append(j)
            sc = [float("-inf")] * len(textos[i:i + lote])
            if itens:
                x, y, peso, pf = E4T.lote(itens, pad)
                with torch.no_grad():
                    _, _, nll = modelo.perda(x, y, pf, peso)
                for k, j in enumerate(idx):
                    sc[j] = -float((nll[k] * peso[k]).sum())
            out += sc
        return out

    def priorizar(ctx, cands):
        modelo.eval()
        t = {"pedido": ctx["pedido"], "codigo": ctx["fonte"]}
        ev = {"criterio": ("gerar+" if gerar else "") + ("ordenar" if ordenar else "")}
        gerados = []
        if gerar:
            props = E.propostas_modelo(modelo, t, n_amostras, semente=int(_h(ctx["fonte"])[:6], 16))
            vistos = set()
            for p in props:
                if p["texto"] == "<nao_sei>" or p["texto"] in vistos:
                    continue
                vistos.add(p["texto"])
                src, mot = P.aplicar_patch_conteudo(ctx["fonte"], p["texto"])
                gerados.append({"id": "g%d" % len(gerados), "fonte": src, "patch": p["texto"], "origem": "modelo_gerou", "motivo": mot})
            ev["gerados"] = len(gerados); ev["gerados_invalidos"] = sum(1 for g in gerados if g["fonte"] is None)
            ev["nao_sei"] = sum(p["texto"] == "<nao_sei>" for p in props)
        ordem = cands
        if ordenar and cands:
            sc = pontuar(t, [c["patch"] for c in cands])
            ordem = [c for _, c in sorted(zip(sc, cands), key=lambda z: -z[0])]
            ev["lp_topo"] = round(max(sc), 3)
        if not gerar:
            return ordem, ev
        if not ordenar:
            return gerados, ev
        fontes = {g["fonte"] for g in gerados if g["fonte"]}
        return gerados + [c for c in ordem if c["fonte"] not in fontes], ev

    return priorizar

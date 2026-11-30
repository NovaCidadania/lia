"""Runtime da agente (piloto E5 iteração 2): ORQUESTRADOR determinístico + WORKERS isolados + estado persistente.

Princípios (decisão de arquitetura de 2026-11-29, depois do piloto E5-1):
  * o modelo NÃO decide nada: ele só sugere (gera patches ou ordena candidatos). Quem decide se uma ação é permitida, e se há evidência
    suficiente para relatar sucesso, é o runtime;
  * cada worker é uma função pura que recebe só os dados de que precisa e devolve um resultado estruturado COM evidência;
  * o estado da tarefa (critérios, o que foi lido, ordem dos candidatos, comandos, resultados de cada fase, transições, autorizações
    humanas, eventos, próximo passo) é gravado num arquivo JSON a cada passo; uma execução interrompida continua da fase seguinte à última gravada (sem chamar o modelo de novo);
    estado corrompido ou de outra tarefa/versão é guardado à parte e a tarefa recomeça;
  * nenhuma ação externa (escrever arquivo) sem autorização HUMANA explícita registrada; transições de fase são eventos internos;
  * "testes visíveis passaram" e "tarefa verificada" são estados DIFERENTES. Verificada exige, além dos visíveis: nenhum erro novo em
    entradas de fronteira (onde o código original não dava erro) e nenhuma ambiguidade — outro candidato que também passa nos visíveis
    mas responde diferente nas entradas de fronteira. Sem oráculo, discordância entre consertos plausíveis = evidência insuficiente.
O oráculo (testes ocultos) NUNCA é visto pelo runtime; só a avaliação o usa, depois que o runtime decidiu."""
import hashlib, itertools, json, os, random, re, time

from . import e4_sandbox as SB, e5_programas as P

VERSAO = "lia-agente-runtime/2"
ORCAMENTO = 5          # tentativas de patch por tarefa (comparável à exaustiva_5)
POOL_VERIFICACAO = "todos"  # v2: a checagem de ambiguidade usa TODOS os candidatos enumerados (igual para todos os sistemas)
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
def hash_tarefa(tarefa):
    """identidade do que o runtime pode ver da tarefa (nunca o oráculo): estado salvo com outro hash não é retomado"""
    return _h({k: tarefa[k] for k in ("id", "fonte", "nome", "params", "visivel", "pedido")})


class Estado:
    """estado de UMA tarefa num arquivo JSON, escrito atomicamente a cada passo.
    `transicoes`: eventos internos do runtime (passagem de fase permitida/recusada) — NÃO são aprovações humanas.
    `autorizacoes`: só eventos explícitos registrados por `autorizar(..., por=<pessoa>)`; nenhuma ação externa acontece sem uma.
    `eventos`: descartes (estado corrompido/divergente), retomadas e recusas."""

    def __init__(self, caminho, tarefa_id, sistema, h_tarefa=None):
        self.caminho, self.eventos_abertura = caminho, []
        self.d = None
        if caminho and os.path.isfile(caminho):
            try:
                d = json.load(open(caminho))
                if not isinstance(d, dict):
                    raise ValueError("não é objeto")
            except (ValueError, OSError) as e:
                self._descartar("corrompido", str(e)[:120])
            else:
                motivo = ("versao" if d.get("versao") != VERSAO else "tarefa" if d.get("tarefa") != tarefa_id else "sistema" if d.get("sistema") != sistema
                          else "hash_tarefa" if h_tarefa is not None and d.get("hash_tarefa") != h_tarefa else None)
                if motivo:
                    self._descartar("divergente", motivo)
                else:
                    self.d = d
        if self.d is None:
            self.d = {"versao": VERSAO, "tarefa": tarefa_id, "sistema": sistema, "hash_tarefa": h_tarefa, "fase": "inicio",
                      "criterios": ["patch se aplica e muda só uma linha do corpo (interface intocável)", "todos os testes visíveis passam",
                                    "nenhum erro novo nas entradas de fronteira", "nenhum candidato enumerado que passa nos visíveis discorda na fronteira"],
                      "lidos": [], "hash_candidatos": None, "ordem": None, "testes": None, "verificacao": None,
                      "comandos": [], "transicoes": [], "autorizacoes": [], "eventos": [], "resultado": None, "proximo": "contexto"}
        self.d["eventos"] += self.eventos_abertura

    def _descartar(self, tipo, motivo):
        k = 0
        while os.path.exists("%s.%s-%d" % (self.caminho, tipo, k)):
            k += 1
        os.replace(self.caminho, "%s.%s-%d" % (self.caminho, tipo, k))
        self.eventos_abertura.append({"tipo": "estado_%s_descartado" % tipo, "motivo": motivo, "guardado_em": "%s.%s-%d" % (os.path.basename(self.caminho), tipo, k)})

    def evento(self, tipo, **kw):
        self.d["eventos"].append(dict(kw, tipo=tipo, t=round(time.time(), 2)))

    def passo(self, fase, worker, entrada, evidencia):
        if fase not in TRANSICOES[self.d["fase"]]:
            self.d["transicoes"].append({"de": self.d["fase"], "para": fase, "permitida": False})
            self.salvar()
            raise RuntimeError("transição não permitida: %s → %s" % (self.d["fase"], fase))
        self.d["transicoes"].append({"de": self.d["fase"], "para": fase, "permitida": True})
        self.d["comandos"].append({"worker": worker, "entrada": _h(entrada), "evidencia": evidencia, "t": round(time.time(), 2)})
        self.d["fase"] = fase
        self.d["proximo"] = sorted(TRANSICOES[fase])[0] if TRANSICOES[fase] else None
        self.salvar()

    def autorizar(self, acao, alvo, por, nota=""):
        """autorização HUMANA explícita para uma ação sobre um alvo exato (hash). O runtime e o modelo não podem se autorizar."""
        if not por or por in ("runtime", "modelo", "orquestrador", "worker"):
            raise PermissionError("autorização precisa identificar uma pessoa, não '%s'" % por)
        self.d["autorizacoes"].append({"acao": acao, "alvo": _h(alvo), "por": por, "nota": nota, "t": round(time.time(), 2)})
        self.salvar()

    def autorizado(self, acao, alvo):
        return any(a["acao"] == acao and a["alvo"] == _h(alvo) for a in self.d["autorizacoes"])

    def salvar(self):
        if self.caminho:
            tmp = self.caminho + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.d, f, ensure_ascii=False)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self.caminho)


ORDEM_FASES = ("inicio", "contexto", "enumerar", "priorizar", "testar", "verificar", "relatar")


def _passou(st, fase):
    return ORDEM_FASES.index(st.d["fase"]) >= ORDEM_FASES.index(fase)


def resolver(tarefa, sistema, priorizar, dir_estado=None, orcamento=ORCAMENTO, _falhar_apos=None):
    """executa uma tarefa. `priorizar(ctx, candidatos) -> (lista ordenada, evidência)` é o único ponto onde o modelo entra.
    -> dict com decisão do runtime ('verificada' | 'so_visiveis' | 'abstem') e evidência.
    RETOMADA: cada fase concluída fica no arquivo com o que produziu (ordem dos candidatos, resultados dos testes, verificação); uma
    execução interrompida continua da fase seguinte SEM refazer as anteriores (o priorizador/modelo não é chamado de novo). Contexto e
    enumeração são recalculados (determinísticos, baratos) e conferidos contra o hash salvo; divergência descarta o estado.
    `_falhar_apos`: só para testes — simula uma interrupção logo depois de gravar essa fase."""
    cam = os.path.join(dir_estado, "%s__%s.json" % (sistema, tarefa["id"])) if dir_estado else None
    ht = hash_tarefa(tarefa)
    st = Estado(cam, tarefa["id"], sistema, ht)
    if st.d["resultado"] is not None:
        return st.d["resultado"]
    if st.d["fase"] != "inicio":
        st.evento("retomada", de_fase=st.d["fase"])

    def marco(fase):
        if _falhar_apos == fase:
            raise KeyboardInterrupt("interrupção simulada após " + fase)

    t0 = time.time()
    ctx, ev = w_contexto(tarefa)
    if not _passou(st, "contexto"):
        st.d["lidos"] = ev["lidos"]; st.d["hash_fonte"] = _h(ctx["fonte"]); st.passo("contexto", "w_contexto", tarefa["id"], ev); marco("contexto")
    cands, ev = w_enumerar(ctx)
    hc = _h([(c["id"], c["fonte"]) for c in cands])
    if not _passou(st, "enumerar"):
        st.d["hash_candidatos"] = hc; st.passo("enumerar", "w_enumerar", ctx["fonte"], ev); marco("enumerar")
    elif st.d["hash_candidatos"] != hc:
        st.evento("divergencia_enumeracao"); st.salvar()
        os.replace(cam, cam + ".divergente-enum")
        return resolver(tarefa, sistema, priorizar, dir_estado, orcamento, _falhar_apos)
    por_id = {c["id"]: c for c in cands}
    if not _passou(st, "priorizar"):
        ordem, ev = priorizar(ctx, cands)
        st.d["ordem"] = [{"id": c["id"], "origem": c["origem"], "patch": c["patch"]} for c in ordem]
        tentados = ordem[:orcamento] if orcamento else ordem
        st.d["candidatos"] = st.d["ordem"][:len(tentados)]
        st.passo("priorizar", sistema, [c["id"] for c in tentados], ev); marco("priorizar")
    else:
        ordem = []
        for c in st.d["ordem"]:
            if c["origem"] == "enumeracao":
                ordem.append(por_id[c["id"]])
            else:                                   # gerado pelo modelo: reaplica o patch salvo (determinístico), sem chamar o modelo
                ordem.append(dict(c, fonte=P.aplicar_patch_conteudo(ctx["fonte"], c["patch"])[0]))
        tentados = ordem[:orcamento] if orcamento else ordem
    if not _passou(st, "testar"):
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
        st.d["testes"] = {"invalidos": invalidos, "escolhido": escolhido["id"] if escolhido else None}
        st.passo("testar", "w_testar", [c["id"] for c in tentados], dict(ev, invalidos=invalidos, passou_visiveis=escolhido is not None)); marco("testar")
    invalidos = st.d["testes"]["invalidos"]
    escolhido = next((c for c in tentados if c["id"] == st.d["testes"]["escolhido"]), None)
    out = {"tentativas": len(tentados), "invalidos": invalidos, "candidatos_enumerados": len(cands)}
    if escolhido is None:
        out.update(decisao="abstem", motivo="nenhum_candidato_passa_nos_visiveis")
    else:
        if not _passou(st, "verificar"):
            # pool de ambiguidade = TODOS os candidatos enumerados: igual para todos os sistemas (não depende da ordem do priorizador)
            ok, evv = w_verificar(ctx, escolhido["fonte"], [c["fonte"] for c in cands], tarefa["id"])
            st.d["verificacao"] = {"ok": ok, "evidencia": evv}
            st.passo("verificar", "w_verificar", escolhido["id"], evv); marco("verificar")
        ok, evv = st.d["verificacao"]["ok"], st.d["verificacao"]["evidencia"]
        out.update(decisao="verificada" if ok else "so_visiveis", motivo=evv["motivo"], fonte=escolhido["fonte"], patch=escolhido["patch"],
                   origem=escolhido["origem"], evidencia=evv)
    if not _passou(st, "relatar"):                  # interrompida entre gravar 'relatar' e gravar o resultado: não repete a transição
        st.passo("relatar", "runtime", None, {k: v for k, v in out.items() if k != "fonte"}); marco("relatar")
    out["segundos"] = round(time.time() - t0, 2)
    st.d["resultado"] = out; st.salvar()
    return out


def aplicar_no_arquivo(caminho_estado, arquivo):
    """ação EXTERNA (escreve no disco): só com resultado 'verificada' E autorização humana registrada para exatamente esse patch, e só se
    o arquivo ainda contém o código que o runtime viu. Toda recusa fica registrada no estado."""
    d = json.load(open(caminho_estado))
    st = Estado(caminho_estado, d.get("tarefa"), d.get("sistema"), d.get("hash_tarefa"))
    res = st.d.get("resultado") or {}
    motivo = None
    if res.get("decisao") != "verificada":
        motivo = "resultado_nao_verificado"
    elif not st.autorizado("aplicar", res["fonte"]):
        motivo = "sem_autorizacao_humana"
    else:
        atual = open(arquivo).read() if os.path.isfile(arquivo) else None
        if atual is None:
            motivo = "arquivo_ausente"
        elif _h(atual) != st.d.get("hash_fonte"):
            motivo = "arquivo_mudou_desde_a_leitura"
    if motivo is None:
        tmp = arquivo + ".tmp"
        open(tmp, "w").write(res["fonte"]); os.replace(tmp, arquivo)
        st.evento("aplicado", arquivo=os.path.basename(arquivo)); st.salvar()
        return True
    st.evento("aplicacao_recusada", motivo=motivo); st.salvar()
    raise PermissionError(motivo)


# ------------------------------------------------------------------ priorizadores (o único lugar em que um modelo opina)
def ordem_fonte(ctx, cands):
    return cands, {"criterio": "ordem do fonte"}


# prior de FREQUÊNCIA (sem rede): taxa de acerto de cada tipo de mudança, contada SÓ em tarefas de treino. Desenhado depois do E5
# iteração 2 (pós-hoc no dev_novo); congelado antes da avaliação E6. Não é uma LLM: é uma tabela de contagens.
VERSAO_FREQ = "lia-prior-frequencia/1"
_PALAVRAS = ("and", "or", "not", "min", "max")


def _classe(s):
    return "N" if s.isdigit() else ("V" if s.isidentifier() and s not in _PALAVRAS else s)


def chave_mudanca(fonte, cid):
    """tipo de uma mudança enumerada: classe do token antigo/novo, operador literal, delta numérico limitado a ±2, palavra-chave da linha"""
    ln, c0, c1, novo = cid[1:].split("_", 3); ln, c0, c1 = int(ln), int(c0), int(c1)
    linha = fonte.split("\n")[ln - 1]; old = linha[c0:c1]
    kw = linha.strip().split(" ")[0]
    kw = kw if kw in ("if", "elif", "while", "for", "return") else ("aug" if any(a in linha for a in ("+=", "-=", "*=")) else "atr")
    extra = str(max(-2, min(2, int(novo) - int(old)))) if old.isdigit() and novo.isdigit() else ""
    return "|".join((_classe(old), _classe(novo) if novo else "", old if _classe(old) not in "NV" else "", novo if _classe(novo or "x") not in "NV" else "", extra, kw))


def tabela_frequencia(tarefas, n=8000, semente=None):
    """conta, nas tarefas de TREINO, quantos candidatos de cada tipo existem e quantos são o conserto certo. Recusa qualquer outra partição.
    semente=None: as n primeiras; senão uma amostra de n com essa semente."""
    if any(t.get("particao") != "treino" for t in tarefas):
        raise ValueError("o prior de frequência só pode ser estimado em tarefas de treino")
    ts = list(tarefas)
    if semente is not None:
        ts = random.Random("%s|%s" % (VERSAO_FREQ, semente)).sample(ts, min(n, len(ts)))
    else:
        ts = ts[:n]
    cont, usadas = {}, 0
    for t in ts:
        if t["tipo"] != "reparar" or t.get("alvo_ambiguo"):
            continue
        alvo, m = P.aplicar_patch_conteudo(t["fonte"], t["alvo"])
        if m:
            continue
        ctx, _ = w_contexto(t); cands, _ = w_enumerar(ctx)
        for c in cands:
            k = chave_mudanca(ctx["fonte"], c["id"]); x = cont.setdefault(k, [0, 0])
            x[0] += c["fonte"] == alvo; x[1] += 1
        usadas += 1
    return {"versao": VERSAO_FREQ, "semente": semente, "n_tarefas": usadas, "ids_hash": _h([t["id"] for t in ts]), "chaves": cont}


def ordem_frequencia(tabela, a=0.5, b=5.0):
    """priorizador: candidatos em ordem decrescente de (acertos + a) / (total + b) do seu tipo; empate → ordem do fonte"""
    ch = tabela["chaves"]

    def priorizar(ctx, cands):
        sc = []
        for c in cands:
            h, n = ch.get(chave_mudanca(ctx["fonte"], c["id"]), (0, 0))
            sc.append((h + a) / (n + b))
        ordem = [cands[i] for i in sorted(range(len(cands)), key=lambda i: (-sc[i], i))]
        return ordem, {"criterio": "frequencia_treino", "tabela": tabela["ids_hash"]}
    return priorizar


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

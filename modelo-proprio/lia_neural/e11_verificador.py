"""E11a: verificadores comparados sobre o MESMO espaço de candidatos C (docs/avaliacao/E11.md §4–§6).

Cada verificador decide, para um candidato c que passa nos visíveis (VP), entre aceitar / rejeitar / abster:
  V0 atual        — regra do E10 nas 12 entradas de fronteira: erro novo → rejeita; algum rival de VP discorda → abstém; senão aceita.
  V1 discriminante — mesma regra, mas nas entradas de fronteira + 300 entradas geradas (aleatórias e dirigidas às constantes do código
                     e dos critérios). Não usa critérios: discordância entre candidatos NÃO diz quem está certo, então só leva a abster.
  V2 propriedades  — critérios executáveis nas 12 de fronteira + 30 geradas: violar critério ou erro novo → rejeita; rivais só contam
                     se também satisfazem os critérios; rival que discorda → abstém; senão aceita.
  V3 disc.+prop.   — V2 nas 12 de fronteira + 300 geradas.
As entradas do runtime vêm só do que ele vê (fonte, critérios, visíveis), com semente derivada do hash dessa visão. Os ocultos, a
referência e o plano-ouro nunca entram aqui; o avaliador (rótulos, oráculo) roda em `avaliador()` DEPOIS das decisões."""
import hashlib, itertools, json, os, random, re, time

from . import e9_tarefas as T9, e11_sandbox as S11, e11_tarefas as T

VERSAO = "lia-e11-verificador/1"
N_FRONT, N_GER, N_GER_V2, N_AVAL = 12, 300, 30, 400
VERIFICADORES = ("V0", "V1", "V2", "V3")
USA_CRIT = {"V0": False, "V1": False, "V2": True, "V3": True}


def _h(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def plano_de_chave(k):
    d = json.loads(k)
    return {"decisao": d["decisao"], "edicoes": [{"sitio": a, "valor": b} for a, b in d["edicoes"]]}


def hash_visao(v):
    return _h(v)


def constantes(v):
    cs = set()
    for txt in [v["fonte"]] + [c["codigo"] for c in v["criterios"]]:
        cs |= {int(x) for x in re.findall(r"(?<![\w.])\d+(?![\w.])", txt) if int(x) <= 50}
    for a, _ in v["visivel"]:
        for x in a:
            if type(x) is int:
                cs.add(x)
    return sorted(cs)


def entradas_fronteira(v):
    base = {"i": [0, 1, -1, 2, 10, 7], "l": [[], [0], [-1], [5, 5], [1, 2, 3], [20, -5, 0, 7]]}
    r = random.Random(hash_visao(v) + "|front")
    combos = [list(c) for c in itertools.product(*[base[t] for t in v["tipos"]])]
    r.shuffle(combos)
    vis = [a for a, _ in v["visivel"]]
    return [c for c in combos if c not in vis][:N_FRONT]


def entradas_geradas(v, n=N_GER):
    """aleatórias (mesma família de tipos) + dirigidas: valores perto das constantes do código/critérios/visíveis"""
    r = random.Random(hash_visao(v) + "|ger")
    cs = constantes(v)
    perto = sorted({c + d for c in cs for d in (-1, 0, 1)})
    out, vistos = [], {json.dumps(a) for a, _ in v["visivel"]}
    while len(out) < n:
        a = []
        dirigida = r.random() < 0.5
        for t in v["tipos"]:
            if t == "l":
                tam = r.randint(0, 8)
                a.append([r.choice(perto) if dirigida and r.random() < 0.6 else r.randint(-8, 16) for _ in range(tam)])
            else:
                a.append(r.choice(perto) if dirigida else r.randint(-4, 14))
        k = json.dumps(a)
        if k not in vistos:
            vistos.add(k); out.append(a)
    return out


class Tabela:
    """execuções de C nos visíveis e de VP (+ o original) nas entradas do runtime; cache em disco por hash da visão"""
    def __init__(self, v, dir_cache=None):
        self.v = v
        self.sts = T9.sitios(v["fonte"])
        self.C = T.candidatos(self.sts)
        self.front = entradas_fronteira(v)
        self.ger = entradas_geradas(v)
        self.casos = self.front + self.ger
        self.crit = [c["codigo"] for c in v["criterios"]]
        self.cam = os.path.join(dir_cache, hash_visao([VERSAO, v])[:32] + ".json") if dir_cache else None
        self.d = None
        if self.cam and os.path.exists(self.cam):
            try:
                self.d = json.load(open(self.cam))
            except ValueError:
                self.d = None
        if self.d is None:
            t0 = time.time()
            self.d = self._construir()
            self.d["segundos"] = round(time.time() - t0, 3)
            self.salvar()

    def _construir(self):
        v = self.v
        fontes = [T9.aplicar_plano(v["fonte"], self.sts, p) for p in self.C]
        ents = [a for a, _ in v["visivel"]]
        outs = S11.executar(fontes, v["nome"], ents)
        vp = [i for i, o in enumerate(outs) if o is not None and all(x == c[1] for x, c in zip(o["saidas"], v["visivel"]))]
        ex = S11.executar([v["fonte"]] + [fontes[i] for i in vp], v["nome"], self.casos, self.crit)
        orig = ex[0]
        return {"n_C": len(self.C), "rel_vis": {T9.chave_plano(self.C[i]): [T9.relacao(x, c[1]) for x, c in zip(o["saidas"], v["visivel"])]
                                                 if o is not None else None for i, o in enumerate(outs)},
                "vp": [T9.chave_plano(self.C[i]) for i in vp], "original": orig,
                "exec": {T9.chave_plano(self.C[i]): e for i, e in zip(vp, ex[1:])}}

    def salvar(self):
        if self.cam:
            os.makedirs(os.path.dirname(self.cam), exist_ok=True)
            tmp = self.cam + ".%d.tmp" % os.getpid()
            json.dump(self.d, open(tmp, "w")); os.replace(tmp, self.cam)

    def indices(self, nome):
        nf = len(self.front)
        if nome in ("V0",):
            return list(range(nf))
        if nome == "V2":
            return list(range(nf + N_GER_V2))
        return list(range(len(self.casos)))

    def decidir(self, nome, k):
        """k = chave de plano em VP -> (decisão, motivo)"""
        e, o = self.d["exec"].get(k), self.d["original"]
        if e is None:
            return "rejeita", "nao_executa"
        S = self.indices(nome)
        crit = USA_CRIT[nome] and bool(self.crit)
        if any(e["saidas"][i].startswith("erro") and o is not None and not o["saidas"][i].startswith("erro") for i in S):
            return "rejeita", "erro_novo"
        if crit and any(e["violacoes"][i] for i in S):
            return "rejeita", "viola_criterio"
        mine = [e["saidas"][i] for i in S]
        for kk in self.d["vp"]:
            if kk == k:
                continue
            r = self.d["exec"].get(kk)
            if r is None:
                continue
            if crit and any(r["violacoes"][i] for i in S):
                continue
            if [r["saidas"][i] for i in S] != mine:
                return "abstem", "rival_discorda"
        return "aceita", "ok"


# ------------------------------------------------------------------ pipeline com propositor (orçamento de propostas)
ORCAMENTO = 5


def pipeline(tab, nome, propostas, orcamento=ORCAMENTO):
    """propostas: lista ordenada de planos. -> {decisao: verificada|so_visiveis|abstem, plano, tentativas, motivo}"""
    tent = 0
    for p in propostas:
        if tent >= orcamento:
            break
        tent += 1
        ok, _ = T9.validar_plano(p, tab.sts)
        if not ok:
            continue
        k = T9.chave_plano(p)
        if k not in tab.d["vp"]:
            continue
        dec, mot = tab.decidir(nome, k)
        if dec == "aceita":
            return {"decisao": "verificada", "plano": p, "tentativas": tent, "motivo": mot}
        if dec == "abstem":
            return {"decisao": "so_visiveis", "plano": p, "tentativas": tent, "motivo": mot}
    return {"decisao": "abstem", "plano": None, "tentativas": tent, "motivo": "orcamento_esgotado" if tent >= orcamento else "sem_proposta"}


def exaustivo(tab, nome):
    """o runtime sozinho: percorre VP na ordem de C e aceita o primeiro candidato que o verificador aceita (cobertura do runtime, não do modelo)"""
    for k in tab.d["vp"]:
        dec, mot = tab.decidir(nome, k)
        if dec == "aceita":
            return {"decisao": "verificada", "plano": plano_de_chave(k), "tentativas": None, "motivo": mot}
    return {"decisao": "abstem" if not tab.d["vp"] else "so_visiveis", "plano": None, "tentativas": None, "motivo": "nenhum_aceito"}


def propostas_busca(tab):
    return list(tab.C)


# ------------------------------------------------------------------ avaliador (só depois das decisões; nunca chega ao runtime)
def avaliador(t, tab, dir_cache=None):
    """rótulos por candidato de VP: ok (passa em todos os visíveis+ocultos) e 'indeterminado' (existe outro candidato de VP que satisfaz
    os critérios da tarefa em ocultos + 400 entradas do avaliador e discorda dele nessas entradas)."""
    cam = os.path.join(dir_cache, "aval-" + _h([VERSAO, t["id"], t["fonte"]])[:32] + ".json") if dir_cache else None
    if cam and os.path.exists(cam):
        try:
            return json.load(open(cam))
        except ValueError:
            pass
    r = random.Random(t["id"] + "|aval")
    ents = [a for a, _ in t["oculto"]] + [T.entrada(t["familia"], r) for _ in range(N_AVAL)]
    no = len(t["oculto"])
    crit = [c["codigo"] for c in t["criterios"]]
    fontes = [T9.aplicar_plano(t["fonte"], tab.sts, plano_de_chave(k)) for k in tab.d["vp"]]
    ex = S11.executar([t["referencia"]] + fontes, t["nome"], ents, crit + [t["criterio_det"]["codigo"]])
    ref = ex[0]
    nc = len(crit)
    mask = (1 << nc) - 1
    out = {"ref_viola_criterio": any(v & mask for v in ref["violacoes"]), "ref_viola_det": any(v >> nc & 1 for v in ref["violacoes"]), "cand": {}}
    for k, e in zip(tab.d["vp"], ex[1:]):
        out["cand"][k] = {"ok": e is not None and e["saidas"][:no] == ref["saidas"][:no],
                          "equivalente": e is not None and e["saidas"] == ref["saidas"],
                          "satisfaz": e is not None and not any(v & mask for v in e["violacoes"]), "saidas": e["saidas"] if e else None}
    for k, c in out["cand"].items():
        c["indeterminado"] = any(kk != k and o["satisfaz"] and o["saidas"] != c["saidas"] for kk, o in out["cand"].items())
    for c in out["cand"].values():
        del c["saidas"]
    gold = T9.chave_plano(t["plano_ouro"])
    out["ouro_em_vp"] = gold in out["cand"]
    if cam:
        os.makedirs(os.path.dirname(cam), exist_ok=True)
        tmp = cam + ".%d.tmp" % os.getpid()
        json.dump(out, open(tmp, "w")); os.replace(tmp, cam)
    return out


def oraculo(t, tab, plano):
    """o plano passa em todos os visíveis e ocultos (avaliação; só depois da decisão)"""
    if plano is None:
        return False
    src = T9.aplicar_plano(t["fonte"], tab.sts, plano)
    todos = t["visivel"] + t["oculto"]
    o = S11.executar([src], t["nome"], [a for a, _ in todos])[0]
    return o is not None and o["saidas"] == [x for _, x in todos]


def avaliar_tarefa(t, dir_cache=None):
    """todas as decisões (por candidato e por pipeline) de uma tarefa, com os rótulos do avaliador"""
    t0 = time.time()
    v = T.visao_runtime(t)
    tab = Tabela(v, dir_cache)
    seg_runtime = tab.d.get("segundos")
    dec = {nm: {k: tab.decidir(nm, k)[0] for k in tab.d["vp"]} for nm in VERIFICADORES}
    pipes = {}
    gold = t["plano_ouro"]
    for nm in VERIFICADORES:
        pipes[nm] = {"ouro": pipeline(tab, nm, [gold]), "busca": pipeline(tab, nm, propostas_busca(tab)), "exaustivo": exaustivo(tab, nm)}
    av = avaliador(t, tab, dir_cache)
    orc = {}
    for nm in VERIFICADORES:
        for pr, d in pipes[nm].items():
            if d["decisao"] == "verificada":
                k = T9.chave_plano(d["plano"])
                d["ok"] = av["cand"][k]["ok"] if k in av["cand"] else oraculo(t, tab, d["plano"])
            else:
                d["ok"] = False
    unidades = [{"chave": k, "ouro": k == T9.chave_plano(gold), **{nm: dec[nm][k] for nm in VERIFICADORES}, **av["cand"][k]} for k in tab.d["vp"]]
    del orc
    return {"id": t["id"], "familia": t["familia"], "tipo": t["tipo"], "estrutura": t["estrutura"], "nivel": t["nivel"], "n_defeitos": t["n_defeitos"],
            "classes_defeito": sorted({d["classe"] for d in t["defeitos"]}), "ood": t["ood"], "n_C": tab.d["n_C"], "n_vp": len(tab.d["vp"]),
            "ouro_em_vp": av["ouro_em_vp"], "ref_viola_criterio": av["ref_viola_criterio"], "ref_viola_det": av["ref_viola_det"],
            "unidades": unidades, "pipelines": pipes, "segundos_runtime": seg_runtime, "segundos": round(time.time() - t0, 3),
            "timeouts": sum(1 for e in tab.d["exec"].values() if e and any(s == "erro:Sandbox" for s in e["saidas"]))}

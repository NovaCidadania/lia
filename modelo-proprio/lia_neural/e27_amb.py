"""E27 (docs/avaliacao/E27.md §2): checagem de ambiguidade entre aceitos (V) e calibração no dev consumido do E26 (C1).

Busca contínua: a mesma busca SH4 do E22/E26, mas o 1º programa que passa nos visíveis não encerra a busca; ela segue na
mesma ordem até esgotar o orçamento (300 execuções nos visíveis), o prazo (60 s) ou juntar MAX_ACEITOS aceitos distintos.
Até o 1º aceite a busca é idêntica à do E26, então o sistema sem V é lido da mesma execução.

Checagem V (não lê a referência): os aceitos com posição ≤ o rodam em N_AMB entradas sem rótulo (tipos da assinatura,
semente "e27-amb|id") e são agrupados pelo vetor de saídas.
  * V-abs: mais de um grupo -> abstenção;
  * V-maj: o 1º programa do maior grupo (empate: o grupo que contém o 1º aceite).

  python -m lia_neural.e27_amb calibrar --parte P --partes N      # C1: busca contínua do S do E26 nas 95 tarefas
  python -m lia_neural.e27_amb c1                                  # tabela por regra e escolha registrada
"""
import argparse, glob, json, os, random, resource, time

from . import e17_dsl as D
from . import e17_tarefas as T17
from . import e18_tarefas as T
from . import e22_busca as B

VERSAO = "lia-e27-amb/1"
MAX_ACEITOS = 8
N_AMB = 64
REGRAS = ("abs", "maj")
NIVEIS = B.ORCAMENTOS
SAIDA = os.environ.get("LIA_E27_C1") or os.path.join(os.path.expanduser("~/.lia/modelo-proprio/e27"), "c1")
# critério do C1 (E27.md §5): redução relativa mínima dos falsos entre aceitos e perda máxima de acertos do 1º aceite
C1_RED_MIN = 1 / 3
C1_PERDA_MAX = 0.03


class OrcamentoContinuo(B.Orcamento):
    """como B.Orcamento, mas aceitar não encerra a busca: grava os aceitos distintos (posição de execução, tokens)"""

    def __init__(self, ex, T_, prazo=B.PRAZO_S):
        super().__init__(ex, T_, prazo)
        self.aceitos = []

    def executar(self, toks):
        k = tuple(toks)
        if k in self.vistos:
            return self.vistos[k]
        if self.n >= self.T or len(self.aceitos) >= MAX_ACEITOS:
            raise B.Esgotado()
        if time.time() - self.t0 > self.prazo:
            self.estourou = True
            raise B.Esgotado()
        self.n += 1
        passa, ac, tr = self.ex.rodar(toks)
        self.vistos[k] = (ac, tr)
        if passa:
            self.aceitos.append((self.n, list(toks)))
            if self.aceito is None:
                self.aceito = (self.n, list(toks))
        return ac, tr


def iterativa_continua(*args, **kw):
    """B.iterativa com o orçamento contínuo -> (resultado do 1º aceite, aceitos)"""
    capt = {}
    orc0, res0 = B.Orcamento, B._resultado

    def res(t_, orc, ordem, esb):
        capt["aceitos"] = list(orc.aceitos)
        capt["n"] = orc.n
        capt["estourou"] = orc.estourou
        return res0(t_, orc, ordem, esb)
    B.Orcamento, B._resultado = OrcamentoContinuo, res
    try:
        x = B.iterativa(*args, **kw)
    finally:
        B.Orcamento, B._resultado = orc0, res0
    return x, capt["aceitos"], {"execucoes": capt["n"], "prazo_estourado": capt["estourou"]}


def entradas_amb(t, n=N_AMB):
    sig = (tuple(t["assinatura"]["tipos"]), t["assinatura"]["ret"])
    return T17.entradas(random.Random("e27-amb|" + t["id"]), sig[0], n), sig


def grupos(t, progs, n=N_AMB):
    """agrupa programas pelo vetor de saídas nas entradas sem rótulo -> lista de grupos (listas de índices em `progs`),
    na ordem do 1º membro"""
    xs, sig = entradas_amb(t, n)
    chaves, out = {}, []
    for i, toks in enumerate(progs):
        try:
            a = D.analisar(toks, *sig)
            k = tuple(T.saida(a, x) for x in xs)
        except (ValueError, D.ErroExec):
            k = ("INVALIDO", i)
        if k not in chaves:
            chaves[k] = len(out); out.append([])
        out[chaves[k]].append(i)
    return out


def decidir(t, aceitos, regra, o):
    """aceitos = [(posição, toks)] na ordem da busca; -> (toks aceito ou None, n_grupos, execuções_sem_rotulo)"""
    cand = [toks for n, toks in aceitos if n <= o]
    if not cand:
        return None, 0, 0
    if regra is None or len(cand) == 1:
        return cand[0], 1, 0
    gs = grupos(t, cand)
    custo = len(cand) * N_AMB
    if len(gs) == 1:
        return cand[0], 1, custo
    if regra == "abs":
        return None, len(gs), custo
    if regra == "maj":
        g = max(gs, key=lambda g: (len(g), 0 in g))
        return cand[g[0]], len(gs), custo
    raise ValueError(regra)


def resultado_v(t, aceitos, regra, execucoes):
    """resultado por nível, no formato do E22 (aceitou, sucesso, execucoes), com a regra do V (None = sem V)"""
    res, cache = {}, {}
    for o in NIVEIS:
        toks, ng, custo = decidir(t, aceitos, regra, o)
        if toks is not None:
            k = tuple(toks)
            if k not in cache:
                cache[k] = B.correto(t, toks)
            suc = cache[k]
        else:
            suc = False
        n_o = [n for n, _ in aceitos if n <= o]
        res["b%d" % o] = {"aceitou": toks is not None, "sucesso": bool(toks is not None and suc),
                          "execucoes": min(execucoes, o), "aceitos": len(n_o), "grupos": ng, "exec_sem_rotulo": custo,
                          "abstencao": bool(n_o) and toks is None}
    return res


# ------------------------------------------------------------------ C1: calibração no dev consumido do E26
def cmd_calibrar(a):
    import torch
    from . import e25_fluxo as F
    from . import e26_cli as C
    from . import e27_diag_e26 as G
    torch.set_num_threads(2)
    os.makedirs(SAIDA, exist_ok=True)
    dst = os.path.join(SAIDA, "parte%d.json" % a.parte)
    if os.path.exists(dst):
        raise SystemExit("recusado: %s existe" % dst)
    ts, regs = G.tarefas()
    ts = ts[a.parte::a.partes][:a.limite or None]
    mods = C._carregar(["S"])
    out, t0 = [], time.time()
    for i, t in enumerate(ts):
        listas = {s: F.Fluxo(mods["G"]["S"][s], t) for s in C.SEMENTES}
        ex = B.Executor(t)
        rr = random.Random(B.B21.sem("e26-ordem", t["id"]))
        ords = {k: B.ordem_esbocos(t, ("pecas", mods["divp"][k]), rr) for k in (1, 2)}
        on, _bn = B.ordem_esbocos(t, ("nb", mods["nb18"]), rr)
        for v in listas.values():
            prep = []
            for o in [ords[1][0], ords[2][0], on]:
                for ch in B._esbocos(v, o, B.S_ESBOCOS, None):
                    if ch not in prep:
                        v.de4(ch); prep.append(ch)
        sis = {}
        for s in C.SEMENTES:
            vis = F.Vista(listas[s], "f4")
            pt = B.Pontuadores(vis)
            o1, b1 = ords[C.A[s]]
            ts0 = time.time()
            x, aceitos, info = iterativa_continua(vis, ex, pt, o1, b1, ("gen", mods["G"]["S"][s]), C.LAMBDA_H, C.M_H, C.R_H,
                                                  semente="SH4-S-s%d" % s)
            k = "SH4-S-s%d" % s
            sis[k] = {"b300": x["b300"], "aceitos": aceitos, "seg": round(time.time() - ts0, 2), **info,
                      "reproduz": x["b300"] == regs[t["id"]]["sistemas"][k]["b300"]}
        out.append({"id": t["id"], "celula": t["celula_e26"], "sistemas": sis})
        print("%d/%d %.0fs rss %d MB reproduz %s aceitos %s" % (
            i + 1, len(ts), time.time() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            all(v["reproduz"] for v in sis.values()), [len(v["aceitos"]) for v in sis.values()]), flush=True)
    json.dump({"versao": VERSAO, "parte": a.parte, "partes": a.partes, "segundos": round(time.time() - t0, 1),
               "rss_max_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "registros": out},
              open(dst, "w"), indent=1)


def tabela_c1(regs, dev):
    """por regra (None, abs, maj) e semente: aceitos, corretos, falsos, abstenções, acertos perdidos e falsos evitados @300"""
    out = {}
    for regra in (None,) + REGRAS:
        por = {}
        for r in regs:
            t = dev[r["id"]]
            for k, x in r["sistemas"].items():
                base = resultado_v(t, x["aceitos"], None, x["execucoes"])["b300"]
                v = resultado_v(t, x["aceitos"], regra, x["execucoes"])["b300"]
                d = por.setdefault(k, {"aceitos": 0, "corretos": 0, "falsos": 0, "abstencoes": 0, "acertos_perdidos": 0,
                                       "falsos_evitados": 0, "falsos_corrigidos": 0, "exec_sem_rotulo": 0, "ambiguas": 0})
                d["aceitos"] += v["aceitou"]; d["corretos"] += v["sucesso"]; d["falsos"] += v["aceitou"] and not v["sucesso"]
                d["abstencoes"] += v["abstencao"]; d["exec_sem_rotulo"] += v["exec_sem_rotulo"]
                d["ambiguas"] += v["grupos"] > 1
                d["acertos_perdidos"] += base["sucesso"] and not v["sucesso"]
                d["falsos_evitados"] += (base["aceitou"] and not base["sucesso"]) and not v["aceitou"]
                d["falsos_corrigidos"] += (base["aceitou"] and not base["sucesso"]) and v["sucesso"]
        tot = {kk: sum(d[kk] for d in por.values()) for kk in next(iter(por.values()))}
        for d in list(por.values()) + [tot]:
            d["fa_entre_aceitos"] = d["falsos"] / d["aceitos"] if d["aceitos"] else 0.0
        out["sem_v" if regra is None else regra] = {"total": tot, "por_semente": por}
    b = out["sem_v"]["total"]
    escolha, cands = None, []
    for regra in REGRAS:
        v = out[regra]["total"]
        red = 1 - v["fa_entre_aceitos"] / b["fa_entre_aceitos"] if b["fa_entre_aceitos"] else 0.0
        perda = v["acertos_perdidos"] / b["corretos"] if b["corretos"] else 0.0
        out[regra]["reducao_fa_rel"], out[regra]["perda_acertos_rel"] = red, perda
        out[regra]["passa"] = red >= C1_RED_MIN and perda <= C1_PERDA_MAX
        if out[regra]["passa"]:
            cands.append((red, regra))
    if cands:
        escolha = max(cands)[1]
    out["escolha"] = escolha
    return out


def cmd_c1(a):
    from . import e26_cli as C
    dev = {t["id"]: t for t in C.ler(os.path.join(C.DADOS, "dev_comb.jsonl"))}
    partes = sorted(glob.glob(os.path.join(SAIDA, "parte*.json")))
    regs = [r for f in partes for r in json.load(open(f))["registros"]]
    rep = sum(x["reproduz"] for r in regs for x in r["sistemas"].values())
    out = {"tarefas": len(regs), "reproducao_b300": "%d/%d" % (rep, sum(len(r["sistemas"]) for r in regs)),
           **tabela_c1(regs, dev)}
    dst = os.path.join(SAIDA, "c1.json")
    if os.path.exists(dst) and not a.forcar:
        raise SystemExit("recusado: %s existe" % dst)
    json.dump(out, open(dst, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(out, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("calibrar"); p.add_argument("--parte", type=int, default=0); p.add_argument("--partes", type=int, default=1)
    p.add_argument("--limite", type=int, default=0)
    p = sp.add_parser("c1"); p.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    {"calibrar": cmd_calibrar, "c1": cmd_c1}[a.cmd](a)


if __name__ == "__main__":
    main()

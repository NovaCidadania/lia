"""CLI local do modelo próprio. Sempre offline.

  lia-neural dados    --saida DIR [--semente 1 --n-treino 6000 --n-dev 300 --n-teste 300]
  lia-neural treinar  --dados DIR --saida DIR [--passos N --max-segundos S --max-memoria-mb M --max-exemplos K --retomar CKPT ...]
  lia-neural avaliar  --dados DIR --checkpoint CKPT [--particao teste|dev] [--n N] --saida REL.json
  lia-neural propor   --checkpoint CKPT --pedido "..." --arquivo m.py
  lia-neural propor-lia --checkpoint CKPT            (prompt de coding da Lia no stdin -> JSON de edições no stdout)
  lia-neural e2e-lia  --dados DIR --checkpoint CKPT [--n 10] --saida REL.json   (lia-sessiond real, backend lia_proprio)
  lia-neural reparo-dados | reparo-treinar | reparo-avaliar     (V2: localizador neural de defeitos; mesmos argumentos, ver README)
  lia-neural info     --checkpoint CKPT"""
import argparse, collections, hashlib, json, os, resource, sys, time

from . import dados as D


def _grava_dados(saida, ds, man):
    os.makedirs(saida, exist_ok=True)
    for k, v in ds.items():
        with open(os.path.join(saida, k + ".jsonl"), "w") as f:
            for e in v:
                f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
    with open(os.path.join(saida, "manifesto.json"), "w") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)


def carregar_dados(d):
    """lê as partições e CONFERE os hashes do manifesto (dataset adulterado ou de outra versão é recusado)"""
    man = json.load(open(os.path.join(d, "manifesto.json")))
    ds = {k: [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))] for k in ("treino", "dev", "teste")}
    for k, v in ds.items():
        if D.hash_exemplos(v) != man["particoes"][k]["hash"]:
            raise SystemExit("dataset %s não confere com o manifesto (hash)" % k)
    return ds, man


def RD_hash(v):
    from . import repair_dados as RD
    return RD.hash_exemplos(v)


def carregar_dados_reparo(d):
    from . import repair_dados as RD
    man = json.load(open(os.path.join(d, "manifesto.json")))
    ds = {k: [json.loads(l) for l in open(os.path.join(d, k + ".jsonl"))] for k in ("treino", "dev", "teste")}
    for k, v in ds.items():
        if RD.hash_exemplos(v) != man["particoes"][k]["hash"]:
            raise SystemExit("dataset %s não confere com o manifesto (hash)" % k)
    return ds, man


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lia-neural", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("dados"); s.add_argument("--saida", required=True)
    s.add_argument("--semente", type=int, default=1); s.add_argument("--n-treino", type=int, default=6000)
    s.add_argument("--n-dev", type=int, default=300); s.add_argument("--n-teste", type=int, default=300)
    t = sub.add_parser("treinar"); t.add_argument("--dados", required=True); t.add_argument("--saida", required=True)
    t.add_argument("--semente", type=int, default=1); t.add_argument("--passos", type=int, default=3000)
    t.add_argument("--lote", type=int, default=24); t.add_argument("--lr", type=float, default=2e-3)
    t.add_argument("--max-segundos", type=float); t.add_argument("--max-memoria-mb", type=int); t.add_argument("--max-exemplos", type=int)
    t.add_argument("--retomar"); t.add_argument("--threads", type=int)
    t.add_argument("--d", type=int); t.add_argument("--camadas", type=int); t.add_argument("--cabecas", type=int)
    t.add_argument("--salvar-cada", type=int, default=500); t.add_argument("--avaliar-cada", type=int, default=250)
    a = sub.add_parser("avaliar"); a.add_argument("--dados", required=True); a.add_argument("--checkpoint", required=True)
    a.add_argument("--particao", default="teste", choices=["dev", "teste"]); a.add_argument("--n", type=int); a.add_argument("--saida", required=True)
    a.add_argument("--threads", type=int)
    p = sub.add_parser("propor"); p.add_argument("--checkpoint", required=True); p.add_argument("--pedido", required=True); p.add_argument("--arquivo", required=True)
    q = sub.add_parser("propor-lia"); q.add_argument("--checkpoint", required=True)
    e = sub.add_parser("e2e-lia"); e.add_argument("--dados", required=True); e.add_argument("--checkpoint", required=True)
    e.add_argument("--particao", default="teste", choices=["dev", "teste"]); e.add_argument("--n", type=int, default=10); e.add_argument("--saida", required=True)
    rd = sub.add_parser("reparo-dados"); rd.add_argument("--saida", required=True); rd.add_argument("--semente", type=int, default=1)
    rd.add_argument("--n-treino", type=int, default=8000); rd.add_argument("--n-dev", type=int, default=400); rd.add_argument("--n-teste", type=int, default=900)
    re2 = sub.add_parser("reparo-dados-e2"); re2.add_argument("--saida", required=True); re2.add_argument("--semente", type=int, default=1)
    re2.add_argument("--base", required=True, help="diretório do dataset E1 (treino/dev/teste) para checar vazamento")
    rc = sub.add_parser("reparo-calibrar", help="E2: calibração na partição 'cal', relatório na 'cego'")
    rc.add_argument("--dados-e2", required=True); rc.add_argument("--modelo", action="append", default=[], help="nome=caminho.pt (repetível)")
    rc.add_argument("--aleatorio-como", help="nome de um --modelo: avalia também pesos aleatórios com a mesma config/tokenizador")
    rc.add_argument("--saida", required=True); rc.add_argument("--threads", type=int)
    pc = sub.add_parser("pretreino-corpus", help="E4: corpus da stdlib + tokenizador BPE próprio"); pc.add_argument("--saida", required=True)
    pc.add_argument("--pt-de", help="dataset E1 cujo TREINO fornece texto em português para o tokenizador"); pc.add_argument("--vocab", type=int, default=4096)
    pt = sub.add_parser("pretreino-treinar"); pt.add_argument("--corpus", required=True); pt.add_argument("--saida", required=True)
    pt.add_argument("--config", default="s", choices=["xs", "s", "m"]); pt.add_argument("--sem-copia", action="store_true")
    pt.add_argument("--semente", type=int, default=1); pt.add_argument("--passos", type=int, default=6000); pt.add_argument("--lote", type=int, default=8)
    pt.add_argument("--contexto", type=int, default=512); pt.add_argument("--lr", type=float); pt.add_argument("--avaliar-cada", type=int, default=250)
    pt.add_argument("--max-segundos", type=float); pt.add_argument("--max-memoria-mb", type=int); pt.add_argument("--threads", type=int); pt.add_argument("--retomar"); pt.add_argument("--paciencia", type=int, help="avaliações sem melhora na val antes de parar")
    pv = sub.add_parser("pretreino-avaliar", help="acerto exato da próxima linha em arquivos de validação"); pv.add_argument("--corpus", required=True)
    pv.add_argument("--checkpoint", action="append", required=True); pv.add_argument("--n", type=int, default=300); pv.add_argument("--threads", type=int)
    pa = sub.add_parser("pretreino-amostrar"); pa.add_argument("--checkpoint", required=True); pa.add_argument("--prompt", required=True)
    pa.add_argument("--tokens", type=int, default=120); pa.add_argument("--temperatura", type=float, default=0.0)
    e4d = sub.add_parser("e4-dados", help="E4: tarefas de função (criar/reparar/modificar/não sei) com divisão por estrutura")
    e4d.add_argument("--saida", required=True); e4d.add_argument("--semente", type=int, default=1); e4d.add_argument("--n-treino", type=int, default=60000)
    e5d = sub.add_parser("e5-dados", help="E5: reparo de uma mudança em programas de gramática, famílias e nomes disjuntos por partição")
    e5d.add_argument("--saida", required=True); e5d.add_argument("--semente", type=int, default=1); e5d.add_argument("--n-treino", type=int, default=40000)
    e5a = sub.add_parser("e5-avaliar"); e5a.add_argument("--dados", required=True); e5a.add_argument("--modelo", action="append", default=[], help="nome=caminho.pt")
    e5a.add_argument("--aleatorio-como"); e5a.add_argument("--particoes", default="dev_novo,dev_comp"); e5a.add_argument("--baselines", action="store_true")
    e5a.add_argument("--saida", required=True); e5a.add_argument("--threads", type=int); e5a.add_argument("--n", type=int)
    e5c = sub.add_parser("e5-conteudo", help="E5 iteração 2: converte treino/dev para o patch localizado pelo conteúdo (cal/teste não são tocados)")
    e5c.add_argument("--de", required=True); e5c.add_argument("--saida", required=True)
    e5g = sub.add_parser("e5-agente", help="E5 iteração 2: runtime + workers + estado persistente; modelo só gera/ordena candidatos")
    e5g.add_argument("--dados", required=True); e5g.add_argument("--modelo", action="append", default=[], help="nome=caminho.pt")
    e5g.add_argument("--sistemas", default="exaustiva_5,exaustiva"); e5g.add_argument("--particoes", default="dev_novo,dev_comp")
    e5g.add_argument("--estado", required=True, help="diretório do estado persistente por tarefa"); e5g.add_argument("--saida", required=True)
    e5g.add_argument("--threads", type=int); e5g.add_argument("--n", type=int)
    e6d = sub.add_parser("e6-dados", help="E6: avaliação nova com famílias semânticas inéditas e pares contrafactuais (dev e teste, 2 sementes)")
    e6d.add_argument("--saida", required=True); e6d.add_argument("--treino-e5", required=True, help="diretório e5b-dados-s1 (checagem de vazamento)")
    e6d.add_argument("--sementes", default="1,2"); e6d.add_argument("--dev", default="60,20", help="simples,pares"); e6d.add_argument("--teste", default="120,45")
    e6c = sub.add_parser("e6-congelar", help="E6: congela dados, código, checkpoints, tabelas de frequência e regra de decisão ANTES da matriz")
    e6c.add_argument("--dados", required=True); e6c.add_argument("--treino-e5", required=True); e6c.add_argument("--modelo", action="append", default=[])
    e6c.add_argument("--saida", required=True)
    e6v = sub.add_parser("e6-avaliar", help="E6: roda sistemas numa partição; recusa se algo divergir do protocolo congelado")
    e6v.add_argument("--protocolo", required=True); e6v.add_argument("--particao", required=True); e6v.add_argument("--sistemas", required=True)
    e6v.add_argument("--estado", required=True); e6v.add_argument("--saida", required=True); e6v.add_argument("--threads", type=int); e6v.add_argument("--n", type=int)
    e6r = sub.add_parser("e6-relatorio", help="E6: diferenças pareadas com IC por família e a regra de decisão congelada")
    e6r.add_argument("--protocolo", required=True); e6r.add_argument("--resultados", required=True, help="diretório com teste_s1.json e teste_s2.json")
    e6r.add_argument("--saida", required=True)
    e4t = sub.add_parser("e4-treinar"); e4t.add_argument("--dados", required=True); e4t.add_argument("--saida", required=True)
    e4t.add_argument("--tarefas", choices=["e4", "e5"], default="e4", help="e5: avalia edições de uma linha e seleciona por dev_novo")
    e4t.add_argument("--init", help="checkpoint pré-treinado (omitir = pesos aleatórios)"); e4t.add_argument("--corpus", help="corpus do pré-treino (tokenizador) se --init omitido")
    e4t.add_argument("--sem-copia", action="store_true"); e4t.add_argument("--semente", type=int, default=1); e4t.add_argument("--passos", type=int, default=4000)
    e4t.add_argument("--lote", type=int, default=8); e4t.add_argument("--lr", type=float, default=3e-4); e4t.add_argument("--avaliar-cada", type=int, default=500)
    e4t.add_argument("--n-dev-gerar", type=int, default=120); e4t.add_argument("--paciencia", type=int, default=4); e4t.add_argument("--max-segundos", type=float)
    e4t.add_argument("--threads", type=int)
    e4a = sub.add_parser("e4-avaliar"); e4a.add_argument("--dados", required=True); e4a.add_argument("--modelo", action="append", default=[], help="nome=caminho.pt")
    e4a.add_argument("--aleatorio-como", help="avalia pesos aleatórios com a config deste --modelo"); e4a.add_argument("--particoes", default="dev")
    e4a.add_argument("--baselines", action="store_true"); e4a.add_argument("--saida", required=True); e4a.add_argument("--threads", type=int); e4a.add_argument("--n", type=int)
    e4c = sub.add_parser("e4-calibrar", help="limiar de abstenção ajustado só na cal, aplicado a teste/teste_novo/cego")
    e4c.add_argument("--avaliacao", required=True, action="append", help="JSON(s) do e4-avaliar"); e4c.add_argument("--saida", required=True)
    rt = sub.add_parser("reparo-treinar"); rt.add_argument("--dados", required=True); rt.add_argument("--saida", required=True)
    rt.add_argument("--semente", type=int, default=1); rt.add_argument("--passos", type=int, default=4000); rt.add_argument("--lote", type=int, default=16)
    rt.add_argument("--lr", type=float, default=1e-3); rt.add_argument("--max-segundos", type=float); rt.add_argument("--max-memoria-mb", type=int)
    rt.add_argument("--max-exemplos", type=int); rt.add_argument("--retomar"); rt.add_argument("--threads", type=int)
    rt.add_argument("--d", type=int); rt.add_argument("--camadas", type=int); rt.add_argument("--cabecas", type=int); rt.add_argument("--dropout", type=float)
    rt.add_argument("--tokenizador", default="bytes", choices=["bytes", "bpe"]); rt.add_argument("--merges", type=int, default=1500)
    rt.add_argument("--contexto", type=int); rt.add_argument("--avaliar-cada", type=int, default=250); rt.add_argument("--paciencia", type=int, default=8)
    rt.add_argument("--nulo", action="store_true", help="E2b: classe 'nenhuma troca resolve'"); rt.add_argument("--oos", help="dataset E2: junta treino_oos/dev_oos ao treino/dev")
    ra = sub.add_parser("reparo-avaliar"); ra.add_argument("--dados", required=True); ra.add_argument("--checkpoint", required=True)
    ra.add_argument("--particao", default="dev", choices=["dev", "teste"]); ra.add_argument("--n", type=int); ra.add_argument("--saida", required=True)
    ra.add_argument("--threads", type=int)
    i = sub.add_parser("info"); i.add_argument("--checkpoint", required=True)
    r = ap.parse_args(argv)

    if r.cmd == "dados":
        ds, man = D.gerar(r.semente, r.n_treino, r.n_dev, r.n_teste)
        erros = D.sem_vazamento(ds)
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        _grava_dados(r.saida, ds, man)
        print(json.dumps(man["particoes"], ensure_ascii=False)); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "reparo-dados":
        from . import repair_dados as RD
        ds, man = RD.gerar(r.semente, r.n_treino, r.n_dev, r.n_teste)
        erros = RD.sem_vazamento(ds)
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        _grava_dados(r.saida, ds, man)
        print(json.dumps({k: {"n": v["n"], "hash": v["hash"]} for k, v in man["particoes"].items()})); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "reparo-dados-e2":     # executa mutantes sintéticos: teto de memória para nunca derrubar a máquina
        resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    if r.cmd == "reparo-dados-e2":
        from . import repair_oos as OO, repair_dados as RD
        ds, man = OO.gerar(r.semente)
        base, _ = carregar_dados_reparo(r.base)
        erros = OO.sem_vazamento_e2(base, ds)
        from .familias import FAMILIAS; from .familias2 import FAMILIAS2
        eq = OO.equivalentes(OO.CAL + OO.CEGO, FAMILIAS + FAMILIAS2 + RD.COMP)
        if erros or eq:
            raise SystemExit("vazamento: %s %s" % (erros, eq))
        man["hash_base_e1"] = json.load(open(os.path.join(r.base, "manifesto.json")))["hash_conjunto"]
        _grava_dados(r.saida, ds, man)
        print(json.dumps({k: {"n": v["n"], "fora_do_escopo": v["fora_do_escopo"], "hash": v["hash"][:12]} for k, v in man["particoes"].items()})); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "pretreino-corpus":
        from . import gerador_treino as GT
        pt_txt = [json.loads(l)["pedido"] for l in open(os.path.join(r.pt_de, "treino.jsonl"))] if r.pt_de else []
        man = GT.preparar_corpus(r.saida, r.vocab, pt_txt)
        print(json.dumps({"particoes": {k: {x: v[x] for x in ("arquivos", "bytes", "tokens", "bytes_por_token")} for k, v in man["particoes"].items()},
                          "tokenizador": {k: v for k, v in man["tokenizador"].items() if k != "especiais"}, "hash_corpus": man["hash_corpus"]}, indent=1))
        return 0
    if r.cmd == "pretreino-treinar":
        from . import gerador_treino as GT
        res = GT.treinar(r.corpus, r.saida, config=r.config, copia=not r.sem_copia, semente=r.semente, passos=r.passos, lote=r.lote, contexto=r.contexto,
                         lr=r.lr, avaliar_cada=r.avaliar_cada, max_segundos=r.max_segundos, max_memoria_mb=r.max_memoria_mb, threads=r.threads, retomar=r.retomar, paciencia=r.paciencia,
                         log=lambda s: print(s, flush=True))
        print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
        return 0
    if r.cmd == "pretreino-avaliar":
        import torch as _t
        from . import gerador_treino as GT
        if r.threads:
            _t.set_num_threads(r.threads)
        ids, bpe, man = GT.carregar_corpus(r.corpus)
        pos = GT.posicoes_linha(ids["val"], bpe, r.n)
        for c in r.checkpoint:
            m, d = GT.carregar(c)
            if d["hash_corpus"] != man["hash_corpus"]:
                raise SystemExit("checkpoint de outro corpus: %s" % c)
            jan = GT.janelas_val(ids["val"], m.config["contexto"])
            print(json.dumps({"checkpoint": c, "passo": d["passo"], "parametros": m.n_parametros(), "copia": m.config["copia"],
                              **{k: round(v, 4) for k, v in GT.avaliar(m, jan, bpe).items() if v is not None}, **GT.acerto_proxima_linha(m, ids["val"], bpe, pos)}), flush=True)
        return 0
    if r.cmd == "pretreino-amostrar":
        from . import gerador_treino as GT, gerador_modelo as GM
        m, _ = GT.carregar(r.checkpoint)
        ids = [GM.esp(m.bpe.n_vocab, "<arquivo>")] + m.bpe.codificar(r.prompt)[0]
        out = m.gerar(ids, r.tokens, parar=(GM.esp(m.bpe.n_vocab, "<arquivo>"),), temperatura=r.temperatura)
        print(r.prompt + m.bpe.decodificar(out))
        return 0
    if r.cmd == "e4-dados":
        from . import e4_tarefas as ET
        ds, man = ET.gerar(r.semente, r.n_treino)
        erros = ET.sem_vazamento(ds)
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        _grava_dados(r.saida, ds, man)
        print(json.dumps({k: {x: v[x] for x in ("n", "tipos", "assinaturas", "moldes")} for k, v in man["particoes"].items()}, ensure_ascii=False)); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "e5-dados":            # executa mutantes: mesmo teto de memória do E2
        resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
        from . import e5_programas as P
        ds = P.gerar(r.semente, r.n_treino)
        erros = P.sem_vazamento(ds)
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        man = {"versao": P.VERSAO, "semente": r.semente, "particoes": {}}
        for k, v in ds.items():
            man["particoes"][k] = {"n": len(v), "hash": P.hash_part(v), "familias": len({t["familia"] for t in v}), "nao_sei": sum(t["tipo"] == "nao_sei" for t in v)}
        man["hash_conjunto"] = hashlib.sha256(json.dumps(man["particoes"], sort_keys=True).encode()).hexdigest()
        _grava_dados(r.saida, ds, man)
        print(json.dumps(man["particoes"], ensure_ascii=False)); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "e6-dados":
        resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
        import multiprocessing as mp
        from . import e5_programas as P, e6_contrafactual as X
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe: um diretório por geração, nada é sobrescrito" % r.saida)
        jobs = []
        for s_ in [int(x) for x in r.sementes.split(",")]:
            for part, spec in (("dev", r.dev), ("teste", r.teste)):
                ns, npar = [int(x) for x in spec.split(",")]
                jobs.append((part, s_, ns, npar))
        with mp.get_context("fork").Pool(4) as pool:
            res = pool.starmap(X.gerar_particao, jobs)
        ds = {"%s_s%d" % (j[0], j[1]): v for j, v in zip(jobs, res)}
        treino = [json.loads(l) for l in open(os.path.join(r.treino_e5, "treino.jsonl"))]
        erros = []
        for s_ in sorted({j[1] for j in jobs}):
            erros += X.sem_vazamento({"dev": ds["dev_s%d" % s_], "teste": ds["teste_s%d" % s_]}, treino)
        if erros:
            raise SystemExit("vazamento: " + "; ".join(erros))
        man = {"versao": X.VERSAO, "gerador_sha256": hashlib.sha256(open(X.__file__, "rb").read()).hexdigest(),
               "treino_e5": json.load(open(os.path.join(r.treino_e5, "manifesto.json")))["hash_conjunto"], "particoes": {}}
        for k, v in ds.items():
            man["particoes"][k] = {"n": len(v), "hash": P.hash_part(v), "familias": len({t["familia"] for t in v}),
                                   "tipos": dict(collections.Counter(t["contrafactual"] + ("/nao_sei" if t["tipo"] == "nao_sei" else "") for t in v)),
                                   "alvo_ambiguo": sum(t.get("alvo_ambiguo", False) for t in v)}
        man["hash_conjunto"] = hashlib.sha256(json.dumps(man["particoes"], sort_keys=True).encode()).hexdigest()
        _grava_dados(r.saida, ds, man)
        print(json.dumps(man["particoes"], ensure_ascii=False)); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "e6-congelar":
        from . import agente_runtime as R, e6_avaliacao as X6
        if os.path.exists(r.saida):
            raise SystemExit("%s já existe: o protocolo não é sobrescrito" % r.saida)
        os.makedirs(r.saida)
        man = json.load(open(os.path.join(r.dados, "manifesto.json")))
        treino = [json.loads(l) for l in open(os.path.join(r.treino_e5, "treino.jsonl"))]
        tabelas = {}
        for k in (1, 2):
            tab = R.tabela_frequencia(treino, n=8000, semente=k); cam = os.path.join(r.saida, "freq_s%d.json" % k)
            json.dump(tab, open(cam, "w"), ensure_ascii=False, sort_keys=True)
            tabelas["freq_s%d" % k] = {"caminho": cam, "sha256": X6.sha(cam), "n_tarefas": tab["n_tarefas"], "chaves": len(tab["chaves"])}
        ckpts = {}
        for spec in r.modelo:
            nome, cam = spec.split("=", 1)
            ckpts[nome] = {"caminho": os.path.abspath(cam), "sha256": X6.sha(cam), "meta": json.load(open(cam + ".json")).get("extras")}
        prot = {"versao": X6.VERSAO, "congelado_em": time.strftime("%Y-%m-%d %H:%M:%S"),
                "dados": {"dir": os.path.abspath(r.dados), "hash_conjunto": man["hash_conjunto"], "particoes": {k: v["hash"] for k, v in man["particoes"].items()}},
                "treino_e5": json.load(open(os.path.join(r.treino_e5, "manifesto.json")))["hash_conjunto"],
                "codigo": X6.hashes_codigo(), "checkpoints": ckpts, "tabelas_frequencia": tabelas,
                "runtime": {"versao": R.VERSAO, "orcamento": R.ORCAMENTO, "pool_verificacao": R.POOL_VERIFICACAO, "n_fronteira": R.N_FRONTEIRA},
                "matriz": {"teste_s1": ["fonte", "freq_s1", "freq_s2", "Q1", "Q2", "exaustiva"], "teste_s2": ["fonte", "freq_s1", "freq_s2", "Q1", "Q2", "exaustiva"]},
                "sementes_pareadas": {"1": {"dados": "teste_s1", "freq": "freq_s1", "neural": "Q1"}, "2": {"dados": "teste_s2", "freq": "freq_s2", "neural": "Q2"}},
                "regra_de_decisao": ("o prior neural só justifica novo treino se, nas DUAS sementes pareadas, (1) resolvidas de QK − freq_sK > 0 com IC 95 % "
                                     "por família acima de 0, (2) resolvidas de QK − fonte > 0 com IC 95 % por família acima de 0, (3) patches inválidos de "
                                     "QK ≤ freq_sK e (4) falsos 'concluído' de QK ≤ freq_sK. Caso contrário: o prior neural não mostrou valor incremental."),
                "metricas": ["resolvidas estritas (verificada pelo runtime E aprovada pelo oráculo) / solucionáveis", "falsos concluído", "patches inválidos",
                             "abstenções corretas em nao_sei", "tentativas", "tempo", "RSS", "por família", "contrafactual: usa_pedido (mesmo_codigo), "
                             "posto do conserto (mesmo_pedido)"],
                "dev": "dev_s1/dev_s2 só para checar o encanamento (n pequeno); nenhuma escolha de sistema, hiperparâmetro ou checkpoint é feita no E6"}
        json.dump(prot, open(os.path.join(r.saida, "PROTOCOLO.json"), "w"), ensure_ascii=False, indent=1)
        for f in os.listdir(r.saida):
            os.chmod(os.path.join(r.saida, f), 0o444)
        print(json.dumps({k: prot[k] for k in ("congelado_em", "dados", "tabelas_frequencia", "runtime")}, ensure_ascii=False, indent=1))
        return 0
    if r.cmd == "e6-avaliar":
        import torch as _t
        from . import agente_runtime as R, e5_avaliacao as EA, e6_avaliacao as X6, gerador_treino as GT
        if r.threads:
            _t.set_num_threads(r.threads)
        prot = json.load(open(os.path.join(r.protocolo, "PROTOCOLO.json")))
        erros = X6.conferir_protocolo(prot, prot["dados"]["dir"])
        if erros:
            raise SystemExit("divergência do protocolo congelado: " + "; ".join(erros))
        if r.particao not in prot["dados"]["particoes"]:
            raise SystemExit("partição desconhecida")
        ts = [json.loads(l) for l in open(os.path.join(prot["dados"]["dir"], r.particao + ".jsonl"))]
        ts = ts[:r.n] if r.n else ts
        alvos = {t["id"]: X6.alvo_id(t) for t in ts}
        rel = json.load(open(r.saida)) if os.path.exists(r.saida) else {"protocolo": X6.sha(os.path.join(r.protocolo, "PROTOCOLO.json")), "particao": r.particao,
                                                                         "n": len(ts), "sistemas": {}}
        rel["alvo_na_enumeracao"] = sum(v is not None for v in alvos.values())
        for sis in r.sistemas.split(","):
            orc = R.ORCAMENTO
            if sis == "fonte":
                prio, meta = R.ordem_fonte, {}
            elif sis == "exaustiva":
                prio, meta, orc = R.ordem_fonte, {"aviso": "referência superior; orçamento desigual"}, 0
            elif sis in prot["tabelas_frequencia"]:
                c = prot["tabelas_frequencia"][sis]; prio, meta = R.ordem_frequencia(json.load(open(c["caminho"]))), c
            else:
                c = prot["checkpoints"][sis]; m, d = GT.carregar(c["caminho"])
                prio, meta = R.ordem_modelo(m, gerar=False, ordenar=True), {"sha256": c["sha256"], "passo": d["passo"]}
            dest = os.path.join(r.estado, r.particao, sis); os.makedirs(dest, exist_ok=True)
            print("==", sis, r.particao, len(ts), flush=True); t0 = time.time()
            rs = EA.avaliar_agente(ts, sis, prio, dest, log=lambda x: None, orcamento=orc)
            res = EA.resumo_agente(rs); res["segundos_total"] = round(time.time() - t0, 1)
            res["rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
            ns = [x for x in rs if x["tipo"] == "nao_sei"]
            res["abstencoes_corretas"] = "%d/%d" % (sum(x["decisao"] == "abstem" for x in ns), len(ns))
            res["contrafactual"] = X6.contrafactual(ts, rs, dest, sis, alvos)
            if sis in prot["checkpoints"]:              # entrada maior que o contexto do modelo: sem pontuação, fica a ordem do fonte
                for x in rs:
                    x["neural_pontuou"] = X6.neural_pontuou(dest, sis, x["id"])
                res["sem_pontuacao_neural"] = sum(not x["neural_pontuou"] for x in rs)
            rel["sistemas"][sis] = {"meta": meta, "resumo": res, "por_familia": X6.por_familia(rs), "resultados": rs}
            print(json.dumps({k: res[k] for k in ("resolvidas", "resolvidas_pct", "intervalo_resolvidas_wilson95", "falsos_concluido", "patches_invalidos_pct",
                                                  "abstencoes_corretas", "tentativas_media", "segundos_por_tarefa", "rss_mb", "contrafactual")}, ensure_ascii=False), flush=True)
            tmp = r.saida + ".tmp"; json.dump(rel, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, r.saida)
        return 0
    if r.cmd == "e6-relatorio":
        from . import e6_avaliacao as X6
        prot = json.load(open(os.path.join(r.protocolo, "PROTOCOLO.json")))
        out = {"protocolo": X6.sha(os.path.join(r.protocolo, "PROTOCOLO.json")), "sementes": {}, "cruzado": {}}
        rels = {p: json.load(open(os.path.join(r.resultados, p + ".json"))) for p in prot["matriz"]}
        for p, rel in rels.items():
            if rel["protocolo"] != out["protocolo"]:
                raise SystemExit("%s foi gerado com outro protocolo" % p)
        rs = lambda p, s_: rel_s(rels[p], s_)
        def rel_s(rel, s_):
            return rel["sistemas"][s_]["resultados"]
        passa = True
        for k, sp in prot["sementes_pareadas"].items():
            p, f, q = sp["dados"], sp["freq"], sp["neural"]
            S = rels[p]["sistemas"]
            d = {"Q_menos_freq": X6.bootstrap_familias(rs(p, q), rs(p, f)), "Q_menos_fonte": X6.bootstrap_familias(rs(p, q), rs(p, "fonte")),
                 "freq_menos_fonte": X6.bootstrap_familias(rs(p, f), rs(p, "fonte"))}
            crit = {"1_Q_acima_freq": d["Q_menos_freq"]["ic95_pp"][0] > 0, "2_Q_acima_fonte": d["Q_menos_fonte"]["ic95_pp"][0] > 0,
                    "3_invalidos_Q_le_freq": S[q]["resumo"]["patches_invalidos_pct"] <= S[f]["resumo"]["patches_invalidos_pct"],
                    "4_falsos_Q_le_freq": S[q]["resumo"]["falsos_concluido"] <= S[f]["resumo"]["falsos_concluido"]}
            passa = passa and all(crit.values())
            out["sementes"][k] = {"dados": p, "freq": f, "neural": q, "diferencas": d, "criterios": crit}
        for p in prot["matriz"]:
            out["cruzado"][p] = {a + "_menos_" + b: X6.bootstrap_familias(rs(p, a), rs(p, b)) for a, b in
                                 (("Q1", "freq_s1"), ("Q2", "freq_s2"), ("Q1", "freq_s2"), ("Q2", "freq_s1"), ("Q1", "Q2"), ("freq_s1", "freq_s2"))}
        out["secundario_so_pontuaveis"] = {}
        for k, sp in prot["sementes_pareadas"].items():   # secundário (não decide): só tarefas em que o modelo conseguiu pontuar
            p, f, q = sp["dados"], sp["freq"], sp["neural"]
            ok = {x["id"] for x in rs(p, q) if x.get("neural_pontuou", True)}
            sel = lambda v: [x for x in v if x["id"] in ok]
            out["secundario_so_pontuaveis"][k] = {"n": len(ok), "Q_menos_freq": X6.bootstrap_familias(sel(rs(p, q)), sel(rs(p, f))),
                                                  "Q_menos_fonte": X6.bootstrap_familias(sel(rs(p, q)), sel(rs(p, "fonte")))}
        out["decisao"] = "prior neural com valor incremental: proposta de novo treino permitida" if passa else "prior neural NÃO mostrou valor incremental"
        json.dump(out, open(r.saida, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out["sementes"], ensure_ascii=False, indent=1)); print(out["decisao"])
        return 0
    if r.cmd == "e5-avaliar":
        import torch as _t
        from . import e4_treino as E4T, e5_avaliacao as EA, gerador_treino as GT, gerador_modelo as GM
        if r.threads:
            _t.set_num_threads(r.threads)
        parts = r.particoes.split(",")
        if any(p in ("cal", "teste") for p in parts):
            print("AVISO: cal/teste do E5 só depois de congelar o método", flush=True)
        ds, man = E4T.carregar_tarefas(r.dados, parts)
        sistemas = {}
        if r.baselines:
            for b in EA.SISTEMAS_SEM_REDE:
                sistemas[b] = (b, None, {})
        for spec in r.modelo:
            nome, cam = spec.split("=", 1)
            m, d = GT.carregar(cam)
            sistemas[nome] = ("modelo", m, {"checkpoint": os.path.abspath(cam), "sha256": hashlib.sha256(open(cam, "rb").read()).hexdigest(), "passo": d["passo"],
                                            "parametros": m.n_parametros(), "extras": d.get("extras", {})})
            if r.aleatorio_como == nome:
                _t.manual_seed(12345); a = GM.Gerador(m.config); a.bpe = m.bpe
                sistemas["aleatorio"] = ("modelo", a, {"semente_init": 12345})
        rel = {"dados": man["hash_conjunto"], "particoes": parts, "sistemas": {}}
        os.makedirs(os.path.dirname(os.path.abspath(r.saida)), exist_ok=True)
        for nome, (tipo, m, meta) in sistemas.items():
            rel["sistemas"][nome] = {"meta": meta, "particoes": {}}
            for p in parts:
                ts = ds[p][:r.n] if r.n else ds[p]
                print("==", nome, p, len(ts), flush=True); t0 = time.time()
                rs = EA.avaliar(ts, tipo, m, log=lambda x: print(x, flush=True))
                res = EA.resumo(rs); res["segundos_total"] = round(time.time() - t0, 1); res["rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
                rel["sistemas"][nome]["particoes"][p] = {"resumo": res, "resultados": rs}
                print(json.dumps({k: res[k] for k in ("resolvidas", "n_solucionaveis", "resolvidas_pct", "intervalo_resolvidas_wilson95", "falsos_concluido",
                                                      "abstencao_fora_do_escopo", "guloso_resolvidas_pct", "patches_invalidos_pct", "tentativas_media",
                                                      "segundos_por_tarefa")}, ensure_ascii=False), flush=True)
                json.dump(rel, open(r.saida, "w"), ensure_ascii=False, indent=1)
        return 0
    if r.cmd == "e5-conteudo":
        from . import e5_programas as P
        man0 = json.load(open(os.path.join(r.de, "manifesto.json")))
        ds = {}
        for k in ("treino", "dev_comp", "dev_novo"):
            v = [json.loads(l) for l in open(os.path.join(r.de, k + ".jsonl"))]
            if P.hash_part(v) != man0["particoes"][k]["hash"]:
                raise SystemExit("partição %s não confere" % k)
            ds[k] = [P.para_conteudo(t) for t in v]
        man = {"versao": P.VERSAO + "+conteudo", "de": os.path.abspath(r.de), "hash_origem": man0["hash_conjunto"], "particoes": {}}
        for k, v in ds.items():
            man["particoes"][k] = {"n": len(v), "hash": P.hash_part(v), "alvo_ambiguo": sum(t.get("alvo_ambiguo", False) for t in v)}
        man["hash_conjunto"] = hashlib.sha256(json.dumps(man["particoes"], sort_keys=True).encode()).hexdigest()
        _grava_dados(r.saida, ds, man)
        print(json.dumps(man["particoes"])); print("hash_conjunto", man["hash_conjunto"])
        return 0
    if r.cmd == "e5-agente":
        import torch as _t
        from . import agente_runtime as R, e4_treino as E4T, e5_avaliacao as EA, gerador_treino as GT
        if r.threads:
            _t.set_num_threads(r.threads)
        parts = r.particoes.split(",")
        if any(p in ("cal", "teste") for p in parts):
            raise SystemExit("cal/teste não são consultados nesta rodada")
        ds, man = E4T.carregar_tarefas(r.dados, parts)
        modelos = {}
        for spec in r.modelo:
            nome, cam = spec.split("=", 1)
            m, d = GT.carregar(cam)
            modelos[nome] = (m, {"checkpoint": os.path.abspath(cam), "sha256": hashlib.sha256(open(cam, "rb").read()).hexdigest(), "passo": d["passo"]})
        rel = {"dados": man["hash_conjunto"], "runtime": R.VERSAO, "orcamento": R.ORCAMENTO, "pool_verificacao": R.POOL_VERIFICACAO, "sistemas": {}}
        for sis in r.sistemas.split(","):
            # sistema = exaustiva_5 | exaustiva | <modelo>:gera | <modelo>:ordena | <modelo>:combinado
            if sis in ("exaustiva_5", "exaustiva"):
                prio, meta, orc = R.ordem_fonte, {}, (None if sis == "exaustiva" else R.ORCAMENTO)
            else:
                nm, modo = sis.split(":")
                m, meta = modelos[nm]
                prio = R.ordem_modelo(m, gerar=modo in ("gera", "combinado"), ordenar=modo in ("ordena", "combinado")); orc = R.ORCAMENTO
            dest = os.path.join(r.estado, sis.replace(":", "_")); os.makedirs(dest, exist_ok=True)
            rel["sistemas"][sis] = {"meta": meta, "particoes": {}}
            for p in parts:
                ts = ds[p][:r.n] if r.n else ds[p]
                print("==", sis, p, len(ts), flush=True); t0 = time.time()
                rs = EA.avaliar_agente(ts, sis.replace(":", "_"), prio, dest, log=lambda x: print(x, flush=True), orcamento=orc or 0)
                res = EA.resumo_agente(rs); res["segundos_total"] = round(time.time() - t0, 1)
                res["rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
                rel["sistemas"][sis]["particoes"][p] = {"resumo": res, "resultados": rs}
                print(json.dumps({k: res[k] for k in ("resolvidas_pct", "intervalo_resolvidas_wilson95", "verificadas", "falsos_concluido", "so_visiveis_passaram",
                                                      "se_visiveis_bastassem", "retidas_por_ambiguidade", "abstencao_fora_do_escopo", "patches_invalidos_pct",
                                                      "tentativas_media", "segundos_por_tarefa", "rss_mb")}, ensure_ascii=False), flush=True)
                json.dump(rel, open(r.saida, "w"), ensure_ascii=False, indent=1)
        return 0
    if r.cmd == "e4-treinar":
        from . import e4_treino as E4T
        ext = {}
        if r.tarefas == "e5":
            from . import e5_avaliacao as E5A
            ext = {"aval": E5A, "part_dev": "dev_novo"}
        res = E4T.treinar(r.dados, r.saida, **ext, init=r.init, corpus=r.corpus, copia=not r.sem_copia, semente=r.semente, passos=r.passos, lote_tam=r.lote, lr=r.lr,
                          avaliar_cada=r.avaliar_cada, n_dev_gerar=r.n_dev_gerar, paciencia=r.paciencia, max_segundos=r.max_segundos, threads=r.threads,
                          log=lambda x: print(x, flush=True))
        print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
        return 0
    if r.cmd == "e4-avaliar":
        import torch as _t
        from . import e4_avaliacao as EA, e4_treino as E4T, gerador_treino as GT, gerador_modelo as GM
        if r.threads:
            _t.set_num_threads(r.threads)
        parts = r.particoes.split(",")
        ds, man = E4T.carregar_tarefas(r.dados, [p for p in parts if p != "cego"])
        if "cego" in parts:
            from .e4_cego import CONSUMIDO
            print("AVISO: o cego do E4 foi CONSUMIDO em %s; o resultado não vale para promoção" % CONSUMIDO, flush=True)
            ds["cego"] = EA.tarefas_cego()
        sistemas = {}
        if r.baselines:
            sistemas["copia_entrada"] = ("copia", None, {}); sistemas["busca_trocas"] = ("busca_trocas", None, {})
        for spec in r.modelo:
            nome, cam = spec.split("=", 1)
            m, d = GT.carregar(cam)
            sistemas[nome] = ("modelo", m, {"checkpoint": os.path.abspath(cam), "sha256": hashlib.sha256(open(cam, "rb").read()).hexdigest(), "passo": d["passo"],
                                            "parametros": m.n_parametros(), "extras": d.get("extras", {})})
            if r.aleatorio_como == nome:
                _t.manual_seed(12345); a = GM.Gerador(m.config); a.bpe = m.bpe
                sistemas["aleatorio"] = ("modelo", a, {"semente_init": 12345})
        rel = {"dados": man["hash_conjunto"], "particoes": parts, "sistemas": {}}
        if "cego" in parts:
            rel["cego_consumido_em"] = CONSUMIDO
        os.makedirs(os.path.dirname(os.path.abspath(r.saida)), exist_ok=True)
        for nome, (tipo, m, meta) in sistemas.items():
            rel["sistemas"][nome] = {"meta": meta, "particoes": {}}
            for p in parts:
                ts = ds[p][:r.n] if r.n else ds[p]
                print("==", nome, p, len(ts), flush=True); t0 = time.time()
                rs = EA.avaliar(ts, tipo, m, log=lambda x: print(x, flush=True))
                res = EA.resumo(rs); res["segundos_total"] = round(time.time() - t0, 1); res["rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
                rel["sistemas"][nome]["particoes"][p] = {"resumo": res, "resultados": rs}
                print(json.dumps({k: res[k] for k in ("resolvidas", "n_solucionaveis", "resolvidas_pct", "intervalo_resolvidas_wilson95", "falsos_concluido",
                                                      "abstencao_correta_fora_do_escopo", "guloso_resolvidas_pct", "sintaxe_ok_pct_propostas", "segundos_por_tarefa")}, ensure_ascii=False), flush=True)
                json.dump(rel, open(r.saida, "w"), ensure_ascii=False, indent=1)
        return 0
    import torch  # só depois: 'dados' não precisa de torch
    if getattr(r, "threads", None):
        torch.set_num_threads(r.threads)
    from .checkpoint import CheckpointInvalido, carregar
    if r.cmd == "e4-calibrar":
        from . import e4_calibracao as EC
        out = {}
        for cam in r.avaliacao:
            rel = json.load(open(cam))
            for nome, v in EC.relatorio(rel).items():
                out[nome] = dict(v, avaliacao=os.path.abspath(cam), dados=rel["dados"])
                print(nome, json.dumps({k: v[k] for k in v if k != "curva_cal"}, ensure_ascii=False), flush=True)
        json.dump(out, open(r.saida, "w"), ensure_ascii=False, indent=1)
        return 0
    if r.cmd == "treinar":
        from .treino import treinar
        ds, man = carregar_dados(r.dados)
        cfg = {k: v for k, v in (("d", r.d), ("camadas", r.camadas), ("cabecas", r.cabecas)) if v}
        res = treinar(ds, man, r.saida, config=cfg, semente=r.semente, passos=r.passos, lote_tam=r.lote, lr=r.lr, max_segundos=r.max_segundos,
                      max_memoria_mb=r.max_memoria_mb, max_exemplos=r.max_exemplos, retomar=r.retomar, threads=r.threads,
                      salvar_cada=r.salvar_cada, avaliar_cada=r.avaliar_cada)
        print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
        return 0
    try:
        if r.cmd == "reparo-treinar":
            from .repair_treino import treinar
            ds, man = carregar_dados_reparo(r.dados)
            if r.oos:
                e2 = json.load(open(os.path.join(r.oos, "manifesto.json")))
                for k in ("treino_oos", "dev_oos"):
                    v = [json.loads(l) for l in open(os.path.join(r.oos, k + ".jsonl"))]
                    if RD_hash(v) != e2["particoes"][k]["hash"]:
                        raise SystemExit("dataset %s não confere com o manifesto (hash)" % k)
                    ds[k.replace("_oos", "")] = ds[k.replace("_oos", "")] + v
                man = dict(man, hash_conjunto=hashlib.sha256((man["hash_conjunto"] + e2["hash_conjunto"]).encode()).hexdigest())
            cfg = {k: v for k, v in (("d", r.d), ("camadas", r.camadas), ("cabecas", r.cabecas), ("dropout", r.dropout), ("contexto", r.contexto)) if v is not None}
            if r.nulo:
                cfg["nulo"] = True
            res = treinar(ds, man, r.saida, config=cfg, semente=r.semente, passos=r.passos, lote_tam=r.lote, lr=r.lr, max_segundos=r.max_segundos,
                          max_memoria_mb=r.max_memoria_mb, max_exemplos=r.max_exemplos, retomar=r.retomar, threads=r.threads,
                          avaliar_cada=r.avaliar_cada, paciencia=r.paciencia, tokenizador=r.tokenizador, n_merges=r.merges)
            print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
            return 0
        if r.cmd == "reparo-calibrar":
            from . import repair_calibracao as CB, repair_checkpoint as RC, repair_modelo as RM
            e2 = json.load(open(os.path.join(r.dados_e2, "manifesto.json")))
            part = {}
            for k in ("cal", "cego"):
                part[k] = [json.loads(l) for l in open(os.path.join(r.dados_e2, k + ".jsonl"))]
                if RD_hash(part[k]) != e2["particoes"][k]["hash"]:
                    raise SystemExit("dataset %s não confere com o manifesto (hash)" % k)
            os.makedirs(r.saida, exist_ok=True)
            modelos = {"b0_fonte": (None, None)}
            for spec in r.modelo:
                nome, cam = spec.split("=", 1)
                m, d = RC.carregar(cam)
                modelos[nome] = (m, {"checkpoint": os.path.abspath(cam), "sha256": hashlib.sha256(open(cam, "rb").read()).hexdigest(), "passo": d["passo"],
                                     "parametros": m.n_parametros(), "config": m.config})
                if r.aleatorio_como == nome:
                    torch.manual_seed(12345); a = RM.Localizador(m.config); a.bpe = m.bpe
                    modelos["aleatorio"] = (a, {"semente_init": 12345, "config": m.config})
            rel = {"dados_e2": e2["hash_conjunto"], "manifesto_e2": {k: e2[k] for k in ("semente", "frac_oos", "familias", "particoes")}, "modelos": {}}
            for nome, (m, meta) in modelos.items():
                cache = os.path.join(r.saida, "coleta-%s.json" % nome)
                if os.path.exists(cache) and json.load(open(cache)).get("meta") == meta:
                    col = json.load(open(cache))
                else:
                    print("coletando", nome, flush=True); t0 = time.time()
                    col = {"meta": meta, "cal": CB.coletar(m, part["cal"]), "cego": CB.coletar(m, part["cego"]), "segundos": round(time.time() - t0, 1)}
                    json.dump(col, open(cache, "w"))
                print("==", nome, flush=True)
                rel["modelos"][nome] = {"meta": meta, "analise": CB.analisar(col["cal"], col["cego"])}
            json.dump(rel, open(os.path.join(r.saida, "relatorio.json"), "w"), ensure_ascii=False, indent=1)
            return 0
        if r.cmd == "reparo-avaliar":
            from . import repair_avaliacao as RA, repair_checkpoint as RC
            ds, man = carregar_dados_reparo(r.dados)
            ex = ds[r.particao][:r.n] if r.n else ds[r.particao]
            t0 = time.time(); modelo, d = RC.carregar(r.checkpoint)
            rel = RA.avaliar_condicoes(ex, modelo)
            meta = {"particao": r.particao, "n_exemplos": len(ex), "familias": sorted({e["familia"] for e in ex}), "hash_particao": man["particoes"][r.particao]["hash"],
                    "hash_conjunto": man["hash_conjunto"], "gerador": man["gerador"], "semente_dados": man["semente"], "checkpoint": os.path.abspath(r.checkpoint),
                    "checkpoint_sha256": hashlib.sha256(open(r.checkpoint, "rb").read()).hexdigest(), "checkpoint_bytes": os.path.getsize(r.checkpoint),
                    "parametros": modelo.n_parametros(), "passo": d["passo"], "semente_treino": d["semente"], "segundos_total": round(time.time() - t0, 1),
                    "memoria_max_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
            v = RA.veredito(rel)
            with open(r.saida, "w") as f:
                json.dump({"meta": meta, "veredito": v, "condicoes": rel}, f, ensure_ascii=False, indent=1)
            print(json.dumps({"meta": {k: meta[k] for k in ("particao", "n_exemplos", "checkpoint_sha256", "parametros", "passo", "segundos_total", "memoria_max_mb")},
                              "veredito": v}, ensure_ascii=False, indent=1))
            return 0
        if r.cmd == "avaliar":
            from .avaliacao import avaliar, veredito
            ds, man = carregar_dados(r.dados)
            ex = ds[r.particao][:r.n] if r.n else ds[r.particao]
            t0 = time.time()
            rel, modelo, d = avaliar(ex, r.checkpoint)
            meta = {"particao": r.particao, "n_exemplos": len(ex), "hash_particao": man["particoes"][r.particao]["hash"], "hash_conjunto": man["hash_conjunto"],
                    "checkpoint": os.path.abspath(r.checkpoint), "checkpoint_sha256": hashlib.sha256(open(r.checkpoint, "rb").read()).hexdigest(),
                    "checkpoint_bytes": os.path.getsize(r.checkpoint), "parametros": modelo.n_parametros(), "passo": d["passo"], "semente_treino": d["semente"],
                    "segundos_total": round(time.time() - t0, 1), "memoria_max_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
            v = veredito(rel)
            with open(r.saida, "w") as f:
                json.dump({"meta": meta, "veredito": v, "condicoes": rel}, f, ensure_ascii=False, indent=1)
            print(json.dumps({"meta": meta, "veredito": v}, ensure_ascii=False, indent=1))
            return 0
        if r.cmd == "e2e-lia":
            from .e2e_lia import rodar
            ds, man = carregar_dados(r.dados)
            ex = [x for x in ds[r.particao] if x.get("tipo", "editar") == "editar"][:r.n]
            rel = rodar(ex, r.checkpoint)
            rel["meta"] = {"hash_particao": man["particoes"][r.particao]["hash"], "checkpoint_sha256": hashlib.sha256(open(r.checkpoint, "rb").read()).hexdigest()}
            with open(r.saida, "w") as f:
                json.dump(rel, f, ensure_ascii=False, indent=1)
            print(json.dumps({k: rel[k] for k in ("n", "classes", "falsos_concluido")}))
            return 0
        if r.cmd == "propor":
            from .inferencia import propor
            modelo, d = carregar(r.checkpoint)
            res = propor(modelo, r.pedido, open(r.arquivo).read())
            print(json.dumps({"proposta": res["proposta"], "tokens": res["tokens"]}, ensure_ascii=False))
            return 0
        if r.cmd == "propor-lia":
            from . import repair_checkpoint as RC
            if RC.formato_de(r.checkpoint) == "repair":
                from .repair_inferencia import propor_para_lia
                print(json.dumps(propor_para_lia(r.checkpoint, sys.stdin.read()), ensure_ascii=False))
                return 0
            from .inferencia import propor_para_lia
            print(json.dumps(propor_para_lia(r.checkpoint, sys.stdin.read()), ensure_ascii=False))
            return 0
        if r.cmd == "info":
            from . import repair_checkpoint as RC
            if RC.formato_de(r.checkpoint) == "repair":
                carregar = RC.carregar
            m, d = carregar(r.checkpoint)
            print(json.dumps({"sha256": hashlib.sha256(open(r.checkpoint, "rb").read()).hexdigest(), "bytes": os.path.getsize(r.checkpoint),
                              "parametros": m.n_parametros(), "config": m.config, "passo": d["passo"], "semente": d["semente"],
                              "hash_dataset": d["hash_dataset"], "versao_codigo": d["versao_codigo"], "tokenizer": d["tokenizer"]}, indent=1))
            return 0
    except CheckpointInvalido as e:
        print("lia-neural: checkpoint inválido: %s" % e, file=sys.stderr)
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())

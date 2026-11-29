"""E4/pré-treino: corpus de código-fonte da biblioteca padrão do Python instalada NESTA máquina (licença PSF-2.0; autorizado pelo
usuário em 2026-11-28). É dado de terceiros com licença permissiva — não é modelo de terceiros. Os cinco repositórios de avaliação do
usuário NUNCA entram aqui (só se lê o diretório da stdlib).
Exclui: testes (test/, tests/, idle_test), site-packages, tabelas geradas (encodings/, pydoc_data/, unicodedata), arquivos > 400 kB.
Divide POR ARQUIVO (3 % para validação, por hash do caminho → determinístico). Manifesto com sha256 de cada arquivo."""
import hashlib, json, os, sysconfig

VERSAO = "lia-corpus-stdlib/1"
EXCLUI_DIR = {"test", "tests", "idle_test", "site-packages", "encodings", "pydoc_data", "__pycache__", "lib-dynload", "config-3.14-x86_64-linux-gnu"}
EXCLUI_ARQ = {"unicodedata.py", "_pydecimal.py"}   # _pydecimal duplica decimal em boa parte
MAX_BYTES = 400_000
SEPARADOR = "\n# <arquivo>\n"


def raiz_stdlib():
    return sysconfig.get_paths()["stdlib"]


def listar(raiz=None):
    raiz = raiz or raiz_stdlib()
    out = []
    for d, sub, arqs in os.walk(raiz):
        sub[:] = sorted(s for s in sub if s not in EXCLUI_DIR)
        for a in sorted(arqs):
            if a.endswith(".py") and a not in EXCLUI_ARQ:
                out.append(os.path.join(d, a))
    return out


def construir(raiz=None, frac_val=0.03):
    raiz = raiz or raiz_stdlib()
    vistos, arqs = set(), {"treino": [], "val": []}
    textos = {"treino": [], "val": []}
    for c in listar(raiz):
        b = open(c, "rb").read()
        if len(b) > MAX_BYTES or len(b) < 200:
            continue
        try:
            t = b.decode("utf-8")
        except UnicodeDecodeError:
            continue
        h = hashlib.sha256(b).hexdigest()
        if h in vistos:
            continue
        vistos.add(h)
        rel = os.path.relpath(c, raiz)
        k = "val" if int(hashlib.sha256(rel.encode()).hexdigest(), 16) % 1000 < frac_val * 1000 else "treino"
        arqs[k].append({"arquivo": rel, "sha256": h, "bytes": len(b)}); textos[k].append(t)
    lic = next((os.path.join(raiz, n) for n in ("LICENSE.txt", "LICENSE") if os.path.isfile(os.path.join(raiz, n))), None)
    man = {"formato": VERSAO, "raiz": raiz, "licenca": "PSF-2.0 (Python Software Foundation License)", "arquivo_licenca": lic,
           "sha_licenca": hashlib.sha256(open(lic, "rb").read()).hexdigest() if lic else None,
           "particoes": {k: {"arquivos": len(v), "bytes": sum(x["bytes"] for x in v),
                             "hash": hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()} for k, v in arqs.items()},
           "arquivos": arqs}
    return {k: SEPARADOR.join(v) for k, v in textos.items()}, man


def vazamento_de_avaliacao(texto_corpus, familias, n_linhas=2):
    """famílias de avaliação (cal/cego) cujo corpo tem n linhas consecutivas idênticas (sem espaços) no corpus: deve ser vazio"""
    norm = set()
    linhas = [l.strip() for l in texto_corpus.split("\n")]
    for i in range(len(linhas) - n_linhas + 1):
        norm.add("\n".join(linhas[i:i + n_linhas]))
    achados = []
    for f in familias:
        corpo = [l.strip() for l in f["src"].split("\n")[1:] if l.strip() and not l.strip().startswith("return ")]
        for i in range(len(corpo) - n_linhas + 1):
            if "\n".join(corpo[i:i + n_linhas]) in norm:
                achados.append((f["id"], "\n".join(corpo[i:i + n_linhas]))); break
    return achados

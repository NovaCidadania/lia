"""E15 §4.1: harnesses dos repositórios reais. Cada worker tem uma worktree própria em ~/.lia/e15-wt/<repo>-w<N> (base fixa);
aplica o conteúdo editado de um arquivo, roda as suítes pedidas e devolve resultado por teste. O estado de trabalho dos repositórios
originais nunca é tocado (só `git worktree add`)."""
import glob, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, time
import xml.etree.ElementTree as ET

WT = os.path.expanduser("~/.lia/e15-wt")
_UNITY = os.path.expanduser("~/Unity/Hub/Editor/6000.3.24f1/Editor/Data")
PG_URL = "postgresql://postgres:1234@localhost:55432/leilao?schema=%s"

# --------------------------------------------------------------------------- definições
LIA_SUITES = {
    "teste-arvore": ["sessiond/arvore.c"],
    "teste-processo": ["projeto/processo.c"],
    "teste-coding-unit": ["projeto/arquivos.c", "sessiond/agente.c", "sessiond/coding.c", "sessiond/intencao_arquivos.c", "sessiond/roteador.c"],
    "teste-praticas": ["projeto/praticas.c"],
    "teste-arquivos": ["projeto/arquivos.c"],
    "teste-intencao-arquivos": ["sessiond/agente.c", "sessiond/intencao_arquivos.c", "sessiond/roteador.c"],
    "teste-roteador": ["sessiond/apresentacao.c", "sessiond/roteador.c"],
    "teste-agente": ["sessiond/agente.c", "sessiond/intencao_arquivos.c", "sessiond/roteador.c"],
    "teste-sintese-web": ["sessiond/apresentacao.c", "sessiond/sintese_web.c", "web/pesquisa.c"],
}
REPOS = {
    "lia": {"origem": "/home/zad/lia", "base": "0bcb59f", "lang": "c",
            "fontes": sorted({f for v in LIA_SUITES.values() for f in v})},
    "le": {"origem": "/home/zad/le/leilao_api", "base": "cb74f27", "lang": "ts", "fontes": None},
    "sweduc": {"origem": "/home/zad/sweduc", "base": "8b9b30faa", "lang": "php",
               "fontes": ["src/Academico/Boletim/SituacaoFinalDisciplina.php", "src/Academico/CalculoMediaService.php",
                          "src/Academico/Model/Matricula.php", "src/Academico/Model/Media.php", "src/Model/Financeiro/Titulo.php"]},
    "mk": {"origem": "/home/zad/mk", "base": "783d884", "lang": "cs", "fontes": None},
}
# arquivos-fonte que dependem de código nativo do Unity ou de UI não são alvos (os testes fora do editor não os exercitam)
MK_EXCLUI = re.compile(r"(Behaviour|Hud|UiKit|Diagnostic|Input|Camera|View|Renderer|Spawner|Bootstrap)\w*\.cs$")


def fontes(repo):
    r = REPOS[repo]
    if r["fontes"] is not None:
        return list(r["fontes"])
    base = worktree(repo, 0)
    if repo == "le":
        return sorted(os.path.relpath(f, base) for f in glob.glob(base + "/src/**/*.ts", recursive=True) if not f.endswith(".test.ts"))
    if repo == "mk":
        return sorted(os.path.relpath(f, base) for f in glob.glob(base + "/Assets/Scripts/Networking/**/*.cs", recursive=True)
                      if not MK_EXCLUI.search(f))
    raise KeyError(repo)


def suites_de(repo, rel):
    """suítes (unidades de execução) que exercitam o arquivo"""
    if repo == "lia":
        return sorted(s for s, fs in LIA_SUITES.items() if rel in fs)
    return ["*"]


def suites_todas(repo):
    return sorted(LIA_SUITES) if repo == "lia" else ["*"]


# --------------------------------------------------------------------------- worktrees
def _git(args, cwd, check=True):
    return subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, check=check)


def worktree(repo, n):
    """cria (uma vez) a worktree do worker n; devolve o caminho"""
    r = REPOS[repo]
    d = os.path.join(WT, "%s-w%d" % (repo, n))
    if not os.path.isdir(d):
        os.makedirs(WT, exist_ok=True)
        _git(["worktree", "add", "--detach", d, r["base"]], r["origem"])
        if repo == "le":
            os.symlink(os.path.join(r["origem"], "node_modules"), os.path.join(d, "node_modules"))
        elif repo == "sweduc":
            src_vendor = os.path.join(WT, "sweduc", "vendor")
            subprocess.run(["cp", "-al", src_vendor, os.path.join(d, "vendor")], check=True)
    return d


_DIRS_FONTE = {"lia": ["sessiond", "projeto", "web", "chat"], "le": ["src"], "sweduc": ["src"], "mk": ["Assets/Scripts", "Assets/Tests"]}


def resetar(repo, n):
    """desfaz qualquer edição deixada nas fontes da worktree (ex.: processo morto antes de restaurar)"""
    d = worktree(repo, n)
    _git(["checkout", "--"] + _DIRS_FONTE[repo], d, check=False)
    return d


def worktree_limpa(repo, n):
    d = worktree(repo, n)
    st = _git(["status", "--porcelain", "--untracked-files=no", "--"] + _DIRS_FONTE[repo], d).stdout.strip()
    return not st


# --------------------------------------------------------------------------- execução por repositório
_LIMITE_SAIDA = 4 << 20      # bytes lidos de stdout/stderr
_LIMITE_ARQUIVO = 64 << 20   # RLIMIT_FSIZE do filho: um mutante que imprime sem parar morre com SIGXFSZ


def _limites(mem_mb):
    def f():
        import resource
        resource.setrlimit(resource.RLIMIT_FSIZE, (_LIMITE_ARQUIVO, _LIMITE_ARQUIVO))
        if mem_mb:
            resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
    return f


_ATUAL = {"pgid": None}


def matar_filho_atual(*_):
    """handler de SIGTERM do worker: Pool.terminate() não pode deixar o grupo do teste em execução órfão"""
    if _ATUAL["pgid"]:
        try:
            os.killpg(_ATUAL["pgid"], signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    os._exit(0)


def instalar_sigterm():
    signal.signal(signal.SIGTERM, matar_filho_atual)


def _run(cmd, cwd, timeout, env=None, mem_mb=None):
    """Executa em sessão própria; ao fim (ou no tempo esgotado) mata o grupo inteiro, para não deixar binários de teste órfãos.
    Saída vai para arquivo temporário em disco e só os primeiros _LIMITE_SAIDA bytes são lidos."""
    t0 = time.time()
    with tempfile.TemporaryFile(dir=WT) as fo, tempfile.TemporaryFile(dir=WT) as fe:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=fo, stderr=fe, env=env, start_new_session=True, preexec_fn=_limites(mem_mb))
        _ATUAL["pgid"] = p.pid
        to = False
        try:
            rc = p.wait(timeout)
        except subprocess.TimeoutExpired:
            to, rc = True, -9
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        p.wait()
        _ATUAL["pgid"] = None

        def ler(f):
            f.seek(0)
            return f.read(_LIMITE_SAIDA).decode("utf8", "replace")
        return rc, ler(fo), ("" if to else ler(fe)), time.time() - t0, to


def _primeira(msg):
    for l in (msg or "").splitlines():
        l = l.strip()
        if l:
            return l[:200]
    return ""


def _lia(d, suites):
    res = {"compila": True, "testes": {}, "msgs": {}, "erro": None}
    for s in suites:
        rc, out, err, _, to = _run(["make", "-s", s], d, 60, mem_mb=2048)
        vistos = {}
        achou = False
        for l in out.splitlines():
            m = re.match(r"^(ok  |FALHA) (.*)$", l)
            if m:
                achou = True
                desc = m.group(2).strip()
                k = vistos.get(desc, 0); vistos[desc] = k + 1
                tid = "%s::%s%s" % (s, desc, "#%d" % k if k else "")
                res["testes"][tid] = m.group(1) == "ok  "
                if m.group(1) != "ok  ":
                    res["msgs"][tid] = desc[:200]
        if not achou:
            if "error:" in err or "Erro" in err and "make" in err and not out:
                res["compila"] = False
                res["erro"] = _primeira([l for l in err.splitlines() if "error" in l][0] if "error" in err else err)
            else:
                res["testes"]["%s::<execucao>" % s] = False
                res["msgs"]["%s::<execucao>" % s] = "tempo esgotado" if to else _primeira(err) or "falha na execução (rc=%d)" % rc
        elif rc != 0 and not re.search(r"\d+ testes, \d+ falhas", out):
            res["testes"]["%s::<execucao>" % s] = False
            res["msgs"]["%s::<execucao>" % s] = "abortou antes do fim (rc=%d)" % rc
    return res


def _le(d, n, arquivos_teste):
    out_json = os.path.join(d, ".e15-vitest.json")
    if os.path.exists(out_json):
        os.remove(out_json)
    env = dict(os.environ, TEST_DATABASE_URL=PG_URL % ("e15_w%d" % n), NO_COLOR="1")
    cmd = [os.path.join(d, "node_modules/.bin/vitest"), "run", "--reporter=json", "--outputFile=" + out_json] + (arquivos_teste or [])
    rc, out, err, _, to = _run(cmd, d, 240, env)
    res = {"compila": True, "testes": {}, "msgs": {}, "erro": None}
    if not os.path.exists(out_json):
        res["compila"] = False
        res["erro"] = "tempo esgotado" if to else _primeira(err[-800:])
        return res
    j = json.load(open(out_json))
    for tr in j.get("testResults", []):
        arq = os.path.relpath(tr["name"], d)
        if not tr.get("assertionResults"):
            res["testes"][arq + "::<arquivo>"] = False
            msg = _primeira(tr.get("message", ""))
            res["msgs"][arq + "::<arquivo>"] = msg
            if re.search(r"Transform failed|SyntaxError|Expected|Unexpected", msg):
                res["compila"] = False; res["erro"] = msg
        for a in tr.get("assertionResults", []):
            tid = arq + "::" + a["fullName"]
            res["testes"][tid] = a["status"] == "passed"
            if a["status"] != "passed":
                res["msgs"][tid] = _primeira("\n".join(a.get("failureMessages") or []))
    return res


def _sweduc(d, rel_editado, arquivos_teste):
    res = {"compila": True, "testes": {}, "msgs": {}, "erro": None}
    if rel_editado:
        rc, out, err, _, _ = _run(["php", "-l", rel_editado], d, 30)
        if rc != 0:
            res["compila"] = False; res["erro"] = _primeira(out + err)
            return res
    xmlp = os.path.join(d, ".e15-junit.xml")
    if os.path.exists(xmlp):
        os.remove(xmlp)
    rc, out, err, _, to = _run(["php", "-d", "error_reporting=24575", "-d", "display_errors=stderr", "vendor/bin/pest"] +
                               (arquivos_teste or ["tests/Unit"]) + ["--log-junit", xmlp], d, 120)
    try:
        raiz = ET.parse(xmlp).getroot() if os.path.exists(xmlp) else None
    except ET.ParseError:
        raiz = None
    if raiz is None:
        fatal = re.search(r"(PHP )?(Fatal error|Parse error): [^\n]*", out + err)
        if fatal:
            res["compila"] = False; res["erro"] = fatal.group(0)[:200]
        else:
            res["testes"]["<suite>"] = False; res["msgs"]["<suite>"] = "tempo esgotado" if to else _primeira(err[-600:] or out[-600:])
        return res
    for tc in raiz.iter("testcase"):
        arq = os.path.relpath(tc.get("file", "?"), d) if tc.get("file") else tc.get("class", "?")
        tid = arq + "::" + tc.get("name", "?")
        falha = next((c for c in tc if c.tag in ("failure", "error")), None)
        pulado = any(c.tag == "skipped" for c in tc)
        if pulado:
            continue
        res["testes"][tid] = falha is None
        if falha is not None:
            linhas = [l.strip() for l in (falha.get("message") or falha.text or "").splitlines() if l.strip() and "::" not in l.split(" ")[0]]
            res["msgs"][tid] = (linhas[0] if linhas else "")[:200]
    return res


def _mk_refs():
    import glob as g
    ref = g.glob(_UNITY + "/NetCoreRuntime/shared/Microsoft.NETCore.App/*/")[0]
    refs = ["-r:" + f for f in g.glob(ref + "*.dll") if "Native" not in f]
    refs += ["-r:" + f for f in g.glob(_UNITY + "/Managed/UnityEngine/*.dll")]
    refs += ["-r:" + f for f in g.glob("/home/zad/mk/Library/ScriptAssemblies/*.dll") if "Assembly-CSharp" not in os.path.basename(f) and "Tests" not in f]
    nunit = g.glob("/home/zad/mk/Library/PackageCache/com.unity.ext.nunit@*/net40/unity-custom/nunit.framework.dll")[0]
    return refs + ["-r:" + nunit], os.path.dirname(nunit)


RUNNER_CS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e15_mk_runner.cs")


def _mk(d):
    res = {"compila": True, "testes": {}, "msgs": {}, "erro": None}
    dn = _UNITY + "/NetCoreRuntime/dotnet"
    refs, nunit_dir = _mk_refs()
    build = os.path.join(d, ".e15-build"); os.makedirs(build, exist_ok=True)
    runner = os.path.join(WT, "mk-runner", "runner.dll")
    if not os.path.exists(runner):
        _compilar_runner(dn)
    srcs = [os.path.join(a, f) for base in ("Assets/Scripts/Networking", "Assets/Tests/Editor") for a, _, fs in os.walk(os.path.join(d, base))
            for f in fs if f.endswith(".cs")]
    dll = os.path.join(build, "mk.dll")
    rc, out, err, _, to = _run([dn, _UNITY + "/DotNetSdkRoslyn/csc.dll", "-nologo", "-target:library", "-out:" + dll, "-nostdlib",
                                "-langversion:latest", "-nowarn:1701,1702,CS0618"] + refs + srcs, d, 120)
    if rc != 0:
        res["compila"] = False
        res["erro"] = _primeira("\n".join(l for l in out.splitlines() if "error" in l))
        return res
    rc, out, err, _, to = _run([dn, runner, dll, _UNITY + "/Managed/UnityEngine", "/home/zad/mk/Library/ScriptAssemblies", nunit_dir], d, 120)
    for l in out.splitlines():
        m = re.match(r"^(PASS|FAIL) (\S+)(?: :: (.*))?$", l)
        if m:
            res["testes"][m.group(2)] = m.group(1) == "PASS"
            if m.group(1) == "FAIL":
                res["msgs"][m.group(2)] = (m.group(3) or "")[:200]
    if not res["testes"]:
        res["testes"]["<runner>"] = False; res["msgs"]["<runner>"] = "tempo esgotado" if to else _primeira(err)
    return res


def _compilar_runner(dn):
    import glob as g
    ref = g.glob(_UNITY + "/NetCoreRuntime/shared/Microsoft.NETCore.App/*/")[0]
    refs = ["-r:" + f for f in g.glob(ref + "*.dll") if "Native" not in f]
    od = os.path.join(WT, "mk-runner"); os.makedirs(od, exist_ok=True)
    subprocess.run([dn, _UNITY + "/DotNetSdkRoslyn/csc.dll", "-nologo", "-target:exe", "-out:" + od + "/runner.dll", "-nostdlib"] + refs + [RUNNER_CS],
                   check=True, capture_output=True)
    json.dump({"runtimeOptions": {"tfm": "net6.0", "framework": {"name": "Microsoft.NETCore.App", "version": os.path.basename(ref.rstrip("/"))},
                                  "rollForward": "LatestPatch"}}, open(od + "/runner.runtimeconfig.json", "w"))


# --------------------------------------------------------------------------- API
def executar(repo, n, rel, conteudo, suites, arquivos_teste=None):
    """escreve `conteudo` em `rel` na worktree do worker n (None = original), roda as suítes e restaura o arquivo.
    suites: lista de alvos (lia) ou ["*"]; arquivos_teste: subconjunto de arquivos de teste (le/sweduc) ou None (todos)"""
    d = worktree(repo, n)
    caminho = os.path.join(d, rel) if rel else None
    original = open(caminho, encoding="utf8").read() if caminho else None
    t0 = time.time()
    try:
        if caminho and conteudo is not None and conteudo != original:
            with open(caminho, "w", encoding="utf8") as f:
                f.write(conteudo)
        if repo == "lia":
            res = _lia(d, suites)
        elif repo == "le":
            res = _le(d, n, arquivos_teste)
        elif repo == "sweduc":
            res = _sweduc(d, rel if conteudo is not None else None, arquivos_teste)
        elif repo == "mk":
            res = _mk(d)
        else:
            raise KeyError(repo)
    finally:
        if caminho and conteudo is not None and conteudo != original:
            with open(caminho, "w", encoding="utf8") as f:
                f.write(original)
    res["segundos"] = round(time.time() - t0, 3)
    return res


def arquivos_teste_de(repo, ids):
    """arquivos (le/sweduc) ou classes (mk) que contêm os testes `ids` — o conjunto visível"""
    if repo in ("le", "sweduc"):
        return sorted({i.split("::")[0] for i in ids if "::" in i and not i.startswith("<")})
    if repo == "lia":
        return sorted({i.split("::")[0] for i in ids})
    if repo == "mk":
        return sorted({".".join(i.split("(")[0].split(".")[:-1]) for i in ids})
    raise KeyError(repo)


def filtrar_visiveis(repo, res, visiveis):
    """restringe o resultado ao conjunto visível (mk roda tudo e filtra por classe)"""
    if repo != "mk":
        return res
    r = dict(res)
    r["testes"] = {k: v for k, v in res["testes"].items() if ".".join(k.split("(")[0].split(".")[:-1]) in visiveis}
    r["msgs"] = {k: v for k, v in res["msgs"].items() if k in r["testes"]}
    return r


def validar_patch(repo, rel, novo):
    """git apply --check do diff (original → novo) numa worktree limpa; devolve (ok, diff)"""
    from .e15_lexer import diff
    d = worktree(repo, 99)
    orig = open(os.path.join(d, rel), encoding="utf8").read()
    df = diff(orig, novo, rel)
    if not df:
        return False, ""
    with tempfile.NamedTemporaryFile("w", suffix=".diff", delete=False) as f:
        f.write(df); p = f.name
    ok = _git(["apply", "--check", p], d, check=False).returncode == 0
    os.remove(p)
    return ok, df


def h(s):
    return hashlib.sha256(s.encode()).hexdigest()


if __name__ == "__main__":
    repo = sys.argv[1]
    r = executar(repo, 0, None, None, suites_todas(repo))
    print(repo, r["compila"], sum(r["testes"].values()), "/", len(r["testes"]), r["segundos"], r["erro"])

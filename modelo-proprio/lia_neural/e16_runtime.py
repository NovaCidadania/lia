"""E16 §5: runtime de patch. O modelo só PROPÕE uma operação de edição tipada; o runtime:
  - confina leitura/escrita a um workspace isolado (cópia descartável, nunca o repositório de trabalho);
  - converte a operação num unified diff, registra o diff ANTES de aplicar, e aplica com `git apply` (checagem antes);
  - separa as etapas: patch aplica → compila → testes visíveis passam → tarefa verificada (testes independentes, só o runtime);
  - executa tudo em subprocesso com tempo, CPU, memória, tamanho de arquivo e saída limitados, em grupo de processos próprio
    que é morto inteiro ao fim (nada fica órfão);
  - nunca aceita "terminei" do modelo: só a execução conclui;
  - grava uma trilha JSONL reprodutível (hash do contexto, operação, diff, comandos, resultados).
Planejamento e progresso (orçamento, tentativas, melhor resultado) ficam aqui, fora do modelo."""
import difflib, hashlib, json, os, shutil, signal, subprocess, sys, tempfile, time

VERSAO = "lia-e16-runtime/1"
RAIZ_WS = os.path.expanduser("~/.lia/e16-ws")
LIMITE_SAIDA = 1 << 20          # bytes lidos de stdout/stderr
LIMITE_ARQUIVO = 16 << 20       # RLIMIT_FSIZE
MEM_MB = 1024                   # RLIMIT_AS do teste
CPU_S = 20                      # RLIMIT_CPU do teste
TEMPO_S = 30                    # tempo de parede por comando
TEMPO_TESTE = 2.0               # alarme por teste dentro do executor

_GIT_ENV = {"GIT_AUTHOR_NAME": "e16", "GIT_AUTHOR_EMAIL": "e16@local", "GIT_COMMITTER_NAME": "e16", "GIT_COMMITTER_EMAIL": "e16@local",
            "GIT_CONFIG_NOSYSTEM": "1", "HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}


class ForaDoWorkspace(Exception):
    pass


# ------------------------------------------------------------------ subprocesso limitado
def _limites(mem_mb, cpu_s):
    def f():
        import resource
        resource.setrlimit(resource.RLIMIT_FSIZE, (LIMITE_ARQUIVO, LIMITE_ARQUIVO))
        if mem_mb:
            resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
        if cpu_s:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return f


_ATUAL = {"pgid": None}


def _sigterm(*_):
    if _ATUAL["pgid"]:
        try:
            os.killpg(_ATUAL["pgid"], signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    os._exit(143)


def instalar_sigterm():
    signal.signal(signal.SIGTERM, _sigterm)


def rodar(cmd, cwd, timeout=TEMPO_S, mem_mb=MEM_MB, cpu_s=CPU_S, env=None):
    """-> dict(cmd, rc, saida, erro, segundos, tempo_esgotado). Sessão própria; o grupo inteiro morre ao fim."""
    t0 = time.time()
    os.makedirs(RAIZ_WS, exist_ok=True)
    with tempfile.TemporaryFile(dir=RAIZ_WS) as fo, tempfile.TemporaryFile(dir=RAIZ_WS) as fe:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, env=env if env is not None else dict(_GIT_ENV),
                             start_new_session=True, preexec_fn=_limites(mem_mb, cpu_s))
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
            return f.read(LIMITE_SAIDA).decode("utf8", "replace")
        return {"cmd": [os.path.basename(cmd[0])] + list(cmd[1:]), "rc": rc, "saida": ler(fo), "erro": ler(fe),
                "segundos": round(time.time() - t0, 3), "tempo_esgotado": to}


# ------------------------------------------------------------------ workspace isolado
class Workspace:
    """Cópia descartável com git próprio (base = commit inicial). Caminhos relativos, sem '..', sem links, sempre dentro da raiz."""

    def __init__(self, arquivos, rotulo="ws"):
        os.makedirs(RAIZ_WS, exist_ok=True)
        self.raiz = os.path.realpath(tempfile.mkdtemp(prefix=rotulo.replace("|", "_").replace("/", "_")[:40] + "-", dir=RAIZ_WS))
        for rel, txt in arquivos.items():
            c = self.caminho(rel)
            os.makedirs(os.path.dirname(c), exist_ok=True)
            with open(c, "w") as f:
                f.write(txt)
        for args in (["init", "-q", "-b", "base"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            r = rodar(["/usr/bin/git"] + args, self.raiz, timeout=20, mem_mb=0, cpu_s=0)
            if r["rc"] != 0:
                raise RuntimeError("git %s falhou: %s" % (args[0], r["erro"][:200]))

    def caminho(self, rel):
        if not rel or os.path.isabs(rel) or "\\" in rel or any(p in ("", ".", "..") for p in rel.split("/")) or rel.startswith(".git"):
            raise ForaDoWorkspace(rel)
        c = os.path.realpath(os.path.join(self.raiz, rel))
        if not c.startswith(self.raiz + os.sep):
            raise ForaDoWorkspace(rel)
        # nenhum componente pode ser link
        p = self.raiz
        for parte in rel.split("/"):
            p = os.path.join(p, parte)
            if os.path.islink(p):
                raise ForaDoWorkspace(rel)
        return c

    def ler(self, rel):
        return open(self.caminho(rel)).read()

    def arvore(self):
        out = []
        for d, sub, arqs in os.walk(self.raiz):
            sub[:] = sorted(s for s in sub if s != ".git")
            for a in sorted(arqs):
                out.append(os.path.relpath(os.path.join(d, a), self.raiz))
        return out

    def reverter(self):
        """desfaz o patch corrente (volta à base) — cada tentativa parte do mesmo estado"""
        for args in (["checkout", "-q", "--", "."], ["clean", "-qfdx"]):
            rodar(["/usr/bin/git"] + args, self.raiz, timeout=20, mem_mb=0, cpu_s=0)

    def remover(self):
        shutil.rmtree(self.raiz, ignore_errors=True)


# ------------------------------------------------------------------ operação tipada → diff → aplicação
def validar_op(op):
    """op = {arquivo, ini, fim, antigo, novo}: substitui as linhas ini..fim (1-based, inclusivas) cujo texto atual é `antigo`."""
    if not isinstance(op, dict) or set(op) != {"arquivo", "ini", "fim", "antigo", "novo"}:
        return "op_malformada"
    if not (isinstance(op["ini"], int) and isinstance(op["fim"], int) and 1 <= op["ini"] <= op["fim"] + 1):
        return "intervalo_invalido"
    if not isinstance(op["novo"], str) or not isinstance(op["antigo"], str):
        return "texto_invalido"
    if "\x00" in op["novo"]:
        return "texto_invalido"
    return None


def diff_de(ws, op):
    """-> (diff unificado, None) ou (None, motivo). O contexto exigido é o texto `antigo`: se o arquivo não tem esse texto nas linhas
    indicadas, o patch não é gerado (não há aplicação "aproximada")."""
    m = validar_op(op)
    if m:
        return None, m
    try:
        atual = ws.ler(op["arquivo"])
    except ForaDoWorkspace:
        return None, "fora_do_workspace"
    except FileNotFoundError:
        return None, "arquivo_inexistente"
    linhas = atual.splitlines(keepends=True)
    ini, fim = op["ini"], op["fim"]
    if fim > len(linhas):
        return None, "intervalo_invalido"
    if "".join(linhas[ini - 1:fim]) != op["antigo"]:
        return None, "contexto_nao_confere"
    novo = op["novo"]
    if novo and not novo.endswith("\n"):
        novo += "\n"
    depois = linhas[:ini - 1] + novo.splitlines(keepends=True) + linhas[fim:]
    if depois == linhas:
        return None, "patch_vazio"
    if linhas and not linhas[-1].endswith("\n"):
        return None, "arquivo_sem_fim_de_linha"
    d = "".join(difflib.unified_diff(linhas, depois, "a/" + op["arquivo"], "b/" + op["arquivo"], n=3))
    return d, None


def aplicar(ws, diff):
    """git apply --check e depois git apply, dentro do workspace -> (ok, resultado do comando)"""
    p = os.path.join(ws.raiz, ".git", "e16.patch")
    with open(p, "w") as f:
        f.write(diff)
    r = rodar(["/usr/bin/git", "apply", "--check", "--whitespace=nowarn", p], ws.raiz, timeout=20, mem_mb=0, cpu_s=0)
    if r["rc"] != 0:
        return False, r
    r = rodar(["/usr/bin/git", "apply", "--whitespace=nowarn", p], ws.raiz, timeout=20, mem_mb=0, cpu_s=0)
    return r["rc"] == 0, r


# ------------------------------------------------------------------ compilação e testes (Python)
_EXECUTOR = r'''
import io, json, math, signal, sys
alvo, testes_json = sys.argv[1], sys.argv[2]
dados = json.load(open(testes_json))
class _T(Exception):
    pass
def _alarme(*a):
    raise _T()
signal.signal(signal.SIGALRM, _alarme)
def __e15_eq(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
        except Exception:
            return False
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) == type(b) and len(a) == len(b) and all(__e15_eq(x, y) for x, y in zip(a, b))
    return type(a) == type(b) and a == b if not (isinstance(a, bool) or isinstance(b, bool)) else a is b
real = sys.stdout
ns = {"__e15_eq": __e15_eq, "__name__": "__e16__"}
out = []
sys.stdout = io.StringIO()
try:
    signal.setitimer(signal.ITIMER_REAL, dados["timeout"] * 2)
    exec(dados.get("setup", ""), ns)
    exec(compile(open(alvo).read(), alvo, "exec"), ns)
    signal.setitimer(signal.ITIMER_REAL, 0)
    erro_carga = None
except BaseException as ex:
    signal.setitimer(signal.ITIMER_REAL, 0)
    erro_carga = "carga: " + type(ex).__name__ + ": " + str(ex)[:120]
for t in dados["testes"]:
    if erro_carga:
        out.append([False, erro_carga]); continue
    try:
        signal.setitimer(signal.ITIMER_REAL, dados["timeout"])
        exec(t, dict(ns))
        signal.setitimer(signal.ITIMER_REAL, 0)
        out.append([True, ""])
    except _T:
        out.append([False, "tempo esgotado"])
    except BaseException as ex:
        signal.setitimer(signal.ITIMER_REAL, 0)
        out.append([False, (type(ex).__name__ + ": " + str(ex))[:160].split("\n")[0]])
    sys.stdout = io.StringIO()
sys.stdout = real
real.write("\n@@E16@@" + json.dumps(out))
'''


def compilar(ws, rel):
    r = rodar([sys.executable, "-I", "-c", "import sys,ast;ast.parse(open(sys.argv[1]).read(),sys.argv[1])", ws.caminho(rel)], ws.raiz,
              timeout=20, cpu_s=10)
    return r["rc"] == 0, r


def testar(ws, rel, testes, setup=""):
    """roda cada teste (instrução Python) com o módulo `rel` carregado; executor e testes ficam FORA do workspace -> ([(ok,msg)], cmd)"""
    d = tempfile.mkdtemp(dir=RAIZ_WS, prefix="exec-")
    try:
        ex, tj = os.path.join(d, "executor.py"), os.path.join(d, "testes.json")
        open(ex, "w").write(_EXECUTOR)
        json.dump({"testes": testes, "setup": setup, "timeout": TEMPO_TESTE}, open(tj, "w"))
        lim = min(TEMPO_S + len(testes) * TEMPO_TESTE, 120)
        r = rodar([sys.executable, "-I", ex, ws.caminho(rel), tj], ws.raiz, timeout=lim, cpu_s=int(lim))
        k = r["saida"].rfind("\n@@E16@@")
        if k < 0:
            motivo = "tempo esgotado" if r["tempo_esgotado"] else "executor falhou (rc=%s)" % r["rc"]
            return [(False, motivo)] * len(testes), r
        return [(bool(a), b) for a, b in json.loads(r["saida"][k + 8:])], r
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ trilha e episódio
def sha(s):
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


class Trilha:
    def __init__(self, caminho=None):
        self.eventos, self.caminho = [], caminho

    def registrar(self, **ev):
        ev["t"] = round(time.time(), 3)
        self.eventos.append(ev)
        if self.caminho:
            with open(self.caminho, "a") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def _cmd(r):
    return {k: r[k] for k in ("cmd", "rc", "segundos", "tempo_esgotado")}


def episodio(tarefa, propositor, orcamento=10, max_propostas=None, trilha=None):
    """Um episódio: o propositor recebe o contexto (com o feedback da última tentativa executada) e devolve uma lista de ops
    candidatas em ordem; o runtime guarda a fila e só chama o propositor de novo quando o feedback muda ou a fila acaba; tira a
    próxima op ainda não tentada, gera o diff, registra, aplica, compila e roda os VISÍVEIS.
    Cada execução de testes custa 1 do orçamento. Quando todos os visíveis passam, para e roda os testes INDEPENDENTES uma vez:
    só aí a tarefa pode ser declarada verificada. O propositor nunca declara sucesso.
    tarefa: {id, arquivos{rel:texto}, alvo (rel), visiveis[], independentes[], setup, pedido, extra...}"""
    max_propostas = max_propostas or 3 * orcamento
    trilha = trilha or Trilha()
    ws = Workspace(tarefa["arquivos"], tarefa["id"])
    m = {"id": tarefa["id"], "cluster": tarefa.get("cluster", tarefa["id"]), "propostas": 0, "execucoes": 0, "aplicou": 0, "compilou": 0,
         "visiveis_ok": False, "verificada": False, "regressoes": 0, "falso_concluido": False, "motivos_rejeicao": {}, "segundos_modelo": 0.0,
         "segundos_execucao": 0.0, "diff_final": None, "chamadas_modelo": 0}
    try:
        base_vis, _ = testar(ws, tarefa["alvo"], tarefa["visiveis"], tarefa.get("setup", ""))
        feedback = {"tentativa": None, "erro": _primeiro_erro(base_vis), "falhas": sum(not o for o, _ in base_vis), "n": len(base_vis)}
        trilha.registrar(ev="inicio", tarefa=tarefa["id"], contexto_sha=sha(json.dumps(tarefa["arquivos"], sort_keys=True)),
                         base_visiveis=[o for o, _ in base_vis])
        tentadas, fila, fila_de, vazias = set(), [], None, 0
        while m["execucoes"] < orcamento and m["propostas"] < max_propostas:
            versao = json.dumps(feedback, sort_keys=True)
            if fila_de != versao or not fila:
                t0 = time.time()
                ops = propositor(tarefa, ws, feedback)
                m["segundos_modelo"] += time.time() - t0
                m["chamadas_modelo"] += 1
                fila = [o for o in ops if json.dumps(o, sort_keys=True) not in tentadas]
                fila_de = versao
                if not fila:
                    vazias += 1
                    if vazias >= 3:       # 3 chamadas seguidas sem nada novo: o propositor esgotou
                        break
                    continue
                vazias = 0
            op = fila.pop(0)
            tentadas.add(json.dumps(op, sort_keys=True))
            m["propostas"] += 1
            diff, mot = diff_de(ws, op)
            trilha.registrar(ev="proposta", op=op, diff=diff, rejeicao=mot)
            if mot:
                m["motivos_rejeicao"][mot] = m["motivos_rejeicao"].get(mot, 0) + 1
                continue
            ok, r = aplicar(ws, diff)
            trilha.registrar(ev="aplicar", ok=ok, cmd=_cmd(r))
            if not ok:
                m["motivos_rejeicao"]["nao_aplica"] = m["motivos_rejeicao"].get("nao_aplica", 0) + 1
                ws.reverter(); continue
            m["aplicou"] += 1
            t1 = time.time()
            comp, rc = compilar(ws, tarefa["alvo"])
            m["execucoes"] += 1
            if not comp:
                m["segundos_execucao"] += time.time() - t1
                erro = (rc["erro"].strip().splitlines() or ["erro de sintaxe"])[-1][:160]
                trilha.registrar(ev="compilar", ok=False, cmd=_cmd(rc), erro=erro)
                feedback = {"tentativa": op, "erro": "não compila: " + erro, "falhas": len(tarefa["visiveis"]), "n": len(tarefa["visiveis"])}
                ws.reverter(); continue
            m["compilou"] += 1
            vis, rv = testar(ws, tarefa["alvo"], tarefa["visiveis"], tarefa.get("setup", ""))
            m["segundos_execucao"] += time.time() - t1
            trilha.registrar(ev="visiveis", res=[o for o, _ in vis], cmd=_cmd(rv))
            if all(o for o, _ in vis):
                m["visiveis_ok"] = True
                ind, ri = testar(ws, tarefa["alvo"], tarefa["independentes"], tarefa.get("setup", ""))
                ok_ind = all(o for o, _ in ind)
                m["verificada"] = ok_ind
                m["falso_concluido"] = False   # o runtime só declara "verificada" depois dos independentes
                m["visiveis_ok_independente_falha"] = not ok_ind
                if tarefa.get("base_independentes") is not None:
                    m["regressoes"] = sum(1 for b, (o, _) in zip(tarefa["base_independentes"], ind) if b and not o)
                m["diff_final"] = diff
                trilha.registrar(ev="verificacao", independentes_ok=ok_ind, n=len(ind), falhas=sum(not o for o, _ in ind), cmd=_cmd(ri))
                break
            feedback = {"tentativa": op, "erro": _primeiro_erro(vis), "falhas": sum(not o for o, _ in vis), "n": len(vis)}
            ws.reverter()
        trilha.registrar(ev="fim", verificada=m["verificada"], execucoes=m["execucoes"], propostas=m["propostas"])
        return m
    finally:
        ws.remover()


def _primeiro_erro(res):
    for o, msg in res:
        if not o:
            return msg or "AssertionError"
    return ""

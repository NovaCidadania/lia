"""E29 (docs/avaliacao/E29_resource_budget.md): roda um job dentro de um cgroup com limite RÍGIDO de memória.

O monitor do E28 lia VmRSS do processo principal a cada 1 s: um pico entre duas leituras, ou a memória de um subprocesso,
passava sem parada. Aqui o limite é do kernel: `systemd-run --user --scope -p MemoryMax=<limite> -p MemorySwapMax=0`.
Qualquer processo do job (filhos incluídos) que leve o grupo acima do limite é morto pelo OOM do cgroup, mesmo num pico
curto (OOMPolicy=continue: só o processo culpado morre; o job é marcado MORTO_POR_MEMORIA e sai com 3). A cada INTERVALO s (≤ 5 s pedido) registra memory.peak do grupo (pico real de todos os processos) e o VmHWM do processo principal.
No fim grava uma linha em LOG com pico do grupo, rc e se houve oom_kill.

  python -m lia_neural.e29_limite [--limite-mb 3000] [--nome X] -- <comando ...>
"""
import argparse, os, subprocess, sys, time

LIMITE_MB = 3000
INTERVALO = 1.0
LOG = os.path.expanduser(os.environ.get("LIA_E29_LOG") or "~/.lia/modelo-proprio/e29/logs/limite.log")
CG = "/sys/fs/cgroup/user.slice/user-%d.slice/user@%d.service/app.slice/%s.scope"


def _ler(p):
    try:
        return open(p).read()
    except OSError:
        return None


def _eventos(d):
    s = _ler(os.path.join(d, "memory.events")) or ""
    return {k: int(v) for k, v in (x.split() for x in s.splitlines() if x.strip())}


def _vmhwm(pid):
    s = _ler("/proc/%d/status" % pid) or ""
    for x in s.splitlines():
        if x.startswith("VmHWM:"):
            return int(x.split()[1]) // 1024
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite-mb", type=int, default=LIMITE_MB)
    ap.add_argument("--nome", default="job")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if not cmd:
        raise SystemExit("uso: e29_limite [--limite-mb N] [--nome X] -- comando ...")
    unidade = "e29-%s-%d-%d" % ("".join(c if c.isalnum() else "_" for c in a.nome), os.getpid(), int(time.time()))
    uid = os.getuid()
    d = CG % (uid, uid, unidade)
    t0 = time.time()
    fim = "/tmp/%s.pico" % unidade
    emb = ['sh', '-c', '"$@"; rc=$?; g="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)"; '
           'cat "$g/memory.peak" "$g/memory.events" > %s 2>/dev/null; exit $rc' % fim,
           "sh"] + cmd                 # pico exato e eventos de OOM gravados pelo próprio grupo no fim (OOMPolicy=continue)
    p = subprocess.Popen(["systemd-run", "--user", "--scope", "-q", "--unit=" + unidade, "-p", "MemoryMax=%dM" % a.limite_mb,
                          "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue", "--"] + emb)
    pico = hwm = 0
    ev = {}
    while p.poll() is None:
        x = _ler(os.path.join(d, "memory.peak"))
        if x:
            pico = max(pico, int(x) // (1024 * 1024))
            ev = _eventos(d) or ev
        for pid in _pids(d):
            hwm = max(hwm, _vmhwm(pid))
        time.sleep(INTERVALO)
    rc = p.wait()
    x = _ler(fim)
    if x and x.strip():
        ls = x.splitlines()
        pico = max(pico, int(ls[0]) // (1024 * 1024))
        ev = {k: int(v) for k, v in (y.split() for y in ls[1:] if y.strip())} or ev
        os.unlink(fim)
    morto = ev.get("oom_kill", 0) > 0 or ev.get("oom_group_kill", 0) > 0
    linha = "%s MEDIDO %.0f s pico_grupo %d MB vmhwm %d MB limite %d MB rc %d%s :: %s" % (
        time.strftime("%Y-%m-%d %H:%M:%S"), time.time() - t0, pico, hwm, a.limite_mb, rc,
        " MORTO_POR_MEMORIA" if morto else "", " ".join(cmd))
    print(linha, file=sys.stderr, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(linha + "\n")
    sys.exit(3 if morto else rc)


def _pids(d):
    s = _ler(os.path.join(d, "cgroup.procs")) or ""
    return [int(x) for x in s.split()]


if __name__ == "__main__":
    main()

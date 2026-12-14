"""E28 (docs/avaliacao/E28_resource_budget.md): roda um job e o MATA se o RSS passar do limite registrado.

Lê VmRSS de /proc/<pid>/status a cada INTERVALO s (o E27 mostrou que a trava interna a cada 250 passos não vê picos
transitórios). No fim imprime o pico (VmHWM do último status lido e ru_maxrss do filho) e grava uma linha em LOG.

  python -m lia_neural.e28_monitor [--limite-mb 3000] -- <comando ...>
"""
import argparse, os, resource, signal, subprocess, sys, time

LIMITE_MB = 3000
INTERVALO = 1.0
LOG = os.path.expanduser("~/.lia/modelo-proprio/e28/logs/monitor.log")


def _status(pid):
    out = {}
    try:
        for x in open("/proc/%d/status" % pid):
            if x.startswith(("VmRSS:", "VmHWM:")):
                k, v = x.split(":")
                out[k] = int(v.split()[0]) // 1024
    except OSError:
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite-mb", type=int, default=LIMITE_MB)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if not cmd:
        raise SystemExit("uso: e28_monitor [--limite-mb N] -- comando ...")
    t0 = time.time()
    p = subprocess.Popen(cmd)
    pico, morto = 0, False
    while p.poll() is None:
        st = _status(p.pid)
        pico = max(pico, st.get("VmHWM", 0), st.get("VmRSS", 0))
        if st.get("VmRSS", 0) > a.limite_mb:
            morto = True
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
            break
        time.sleep(INTERVALO)
    rc = p.wait()
    pico = max(pico, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024)
    linha = "%s MEDIDO %.0f s pico %d MB rc %d%s :: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), time.time() - t0, pico, rc,
                                                        " MORTO_POR_MEMORIA" if morto else "", " ".join(cmd))
    print(linha, file=sys.stderr, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(linha + "\n")
    sys.exit(3 if morto else rc)


if __name__ == "__main__":
    main()

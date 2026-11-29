"""Tokenizador próprio para código + português: pré-tokenização léxica (identificadores, números, operadores compostos, espaços/indentação)
seguida de BPE treinado SÓ no corpus de treino do projeto, com base = 256 bytes (byte fallback: qualquer texto UTF-8 é representável).
Cada token carrega o offset em caracteres, para apontar o token de código que uma troca atômica altera."""
import hashlib, json, re
from collections import Counter

PRE = re.compile(r"[A-Za-zÀ-ÿ_]\w*|\d+|==|!=|<=|>=|\+=|-=|\*=|//|\n[ \t]*|[ \t]+|[^\s\w]|\s|\w+", re.U)   # \w+ no fim: letras fora de À-ÿ não somem


def pretokens(texto):
    return [(m.group(), m.start()) for m in PRE.finditer(texto)]


class BPE:
    def __init__(self, merges=None):
        self.merges = [tuple(m) for m in (merges or [])]
        self.rank = {m: i for i, m in enumerate(self.merges)}
        self.vocab_base = 256 + len(self.merges)
        self._cache = {}

    @property
    def n_vocab(self):
        return self.vocab_base

    @classmethod
    def treinar(cls, textos, n_merges=1500, min_freq=2):
        cont = Counter()
        for t in textos:
            for w, _ in pretokens(t):
                cont[w] += 1
        palavras = {w: list(w.encode("utf-8")) for w in cont}
        merges = []
        for _ in range(n_merges):
            pares = Counter()
            for w, seq in palavras.items():
                for a, b in zip(seq, seq[1:]):
                    pares[(a, b)] += cont[w]
            if not pares:
                break
            (par, f) = max(pares.items(), key=lambda kv: (kv[1], -kv[0][0], -kv[0][1]))
            if f < min_freq:
                break
            novo = 256 + len(merges); merges.append(par)
            for w, seq in palavras.items():
                i, out = 0, []
                while i < len(seq):
                    if i + 1 < len(seq) and (seq[i], seq[i + 1]) == par:
                        out.append(novo); i += 2
                    else:
                        out.append(seq[i]); i += 1
                palavras[w] = out
        return cls(merges)

    @classmethod
    def treinar_rapido(cls, textos, n_merges=3800, min_freq=2):
        """Mesmo algoritmo e mesmo desempate de `treinar` (par mais frequente; empate → menores ids), mas incremental:
        só as palavras que contêm o par fundido são reescritas e as contagens de pares são atualizadas por delta (heap com invalidação)."""
        import heapq
        cont = Counter()
        for t in textos:
            for w, _ in pretokens(t):
                cont[w] += 1
        pal = [list(w.encode("utf-8")) for w in cont]; fq = list(cont.values())
        pares, onde = Counter(), {}
        for k, seq in enumerate(pal):
            for p in zip(seq, seq[1:]):
                pares[p] += fq[k]; onde.setdefault(p, set()).add(k)
        heap = [(-f, a, b) for (a, b), f in pares.items()]; heapq.heapify(heap)
        merges = []
        while len(merges) < n_merges and heap:
            f, a, b = heapq.heappop(heap); f = -f
            if pares.get((a, b), 0) != f or f == 0:
                continue                      # entrada velha
            if f < min_freq:
                break
            novo = 256 + len(merges); merges.append((a, b)); mud = Counter()
            for k in onde.pop((a, b), ()):
                seq = pal[k]
                for p in zip(seq, seq[1:]):
                    mud[p] -= fq[k]
                i, out = 0, []
                while i < len(seq):
                    if i + 1 < len(seq) and seq[i] == a and seq[i + 1] == b:
                        out.append(novo); i += 2
                    else:
                        out.append(seq[i]); i += 1
                pal[k] = out
                for p in zip(out, out[1:]):
                    mud[p] += fq[k]; onde.setdefault(p, set()).add(k)
            for p, d in mud.items():
                if d:
                    pares[p] += d
                    if pares[p] > 0:
                        heapq.heappush(heap, (-pares[p], p[0], p[1]))
            pares.pop((a, b), None)
        return cls(merges)

    def _palavra(self, w):
        r = self._cache.get(w)
        if r is None:
            seq = list(w.encode("utf-8"))
            while len(seq) > 1:
                melhor = min(((self.rank.get(p, 1 << 30), i) for i, p in enumerate(zip(seq, seq[1:]))), default=None)
                if melhor is None or melhor[0] == 1 << 30:
                    break
                i = melhor[1]; seq[i:i + 2] = [256 + melhor[0]]
            r = self._cache[w] = tuple(seq)
        return r

    def codificar(self, texto):
        """-> (ids, offsets) com offset = (início, fim) em caracteres do PRÉ-TOKEN a que o token pertence."""
        ids, offs = [], []
        for w, ini in pretokens(texto):
            for t in self._palavra(w):
                ids.append(t); offs.append((ini, ini + len(w)))
        return ids, offs

    def bytes_de(self, t):
        if not hasattr(self, "_bytes"):
            self._bytes = [bytes([i]) for i in range(256)]
            for a, b in self.merges:
                self._bytes.append(self._bytes[a] + self._bytes[b])
        return self._bytes[t] if t < len(self._bytes) else b""

    def decodificar(self, ids):
        """ids (só tokens de texto; especiais >= n_vocab são ignorados) -> texto (bytes inválidos viram U+FFFD)"""
        return b"".join(self.bytes_de(t) for t in ids if t < self.n_vocab).decode("utf-8", "replace")

    def identidade(self):
        return hashlib.sha256(("lia-bpe/1;" + json.dumps(self.merges)).encode()).hexdigest()

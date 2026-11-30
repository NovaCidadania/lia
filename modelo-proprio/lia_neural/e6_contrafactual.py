"""E6: avaliação NOVA e pré-registrada do priorizador de reparo (ordem de fonte × prior de frequência × prior neural × exaustiva).

Por que: no E5 iteração 2 o controle de frequência (30,4 %) superou o prior neural (25,7 % / 24,0 %), mas foi desenhado DEPOIS de ver o
dev_novo. Este conjunto é gerado e congelado antes de o prior de frequência entrar no repositório, e mede também se a ordenação usa o
PEDIDO e o CÓDIGO (pares contrafactuais).

Construção:
  * programas = gramática do E5 + pelo menos UMA construção semântica nova (dicionário de contagem, máximo/mínimo manual, compreensão
    de lista, fatia, bandeira booleana, atribuição em tupla). Toda família do E6 contém uma construção que o treino do E5 nunca viu,
    então as famílias são disjuntas do treino por construção (não só por nome);
  * famílias divididas em dev (50 %) e teste (50 %) por hash com sal próprio ("e6|familia|"); nomes vêm só dos conjuntos de nomes que
    o E5 NÃO usou no treino nem no dev_novo, divididos de novo entre dev e teste;
  * três tipos de item: `simples` (uma mudança, como no E5; 8 % fora do escopo = duas mudanças), e PARES:
      - `mesmo_codigo`: o MESMO código com defeito e as MESMAS entradas visíveis, mas pedidos com saídas esperadas diferentes, que
        exigem consertos diferentes (dois programas de referência a uma mudança do mesmo código);
      - `mesmo_pedido`: o MESMO texto de pedido (entradas, esperados e o que "hoje dá"), mas códigos diferentes, cada um com o defeito
        numa linha diferente (o conserto certo muda com o código);
  * os priors são treinados SÓ no treino do E5 (`e5b-dados-s1/treino`); o E6 não tem treino próprio."""
import hashlib, json, random, re

from . import e4_sandbox as SB, e5_programas as P

VERSAO = "lia-e6-contrafactual/1"
NOVAS = ("dicionario", "maximo_manual", "compreensao", "fatia", "bandeira", "tupla")
PARTES = (("dev", 50), ("teste", 50))


def particao(chave):
    return "dev" if P._h("e6|" + chave, 100) < 50 else "teste"


def nome_ok(n, part):
    """nomes que o E5 não usou no treino nem no dev_novo (pools 'cal'/'teste' do E5), divididos entre dev e teste do E6"""
    return P.particao("nome|" + n) in ("cal", "teste") and particao("nome|" + n) == part


class Prog6(P.Prog):
    def nome(self):
        while True:
            n = "".join(self.r.choice(P.CONSOANTES) + self.r.choice(P.VOGAIS) for _ in range(2 if self.r.random() < 0.7 else 1))
            if len(n) >= 3 and n not in self.nomes and n not in P.PROIBIDOS and nome_ok(n, self.part):
                self.nomes.add(n); return n

    def nova(self, k):
        """bloco de nível 1 com uma construção nova; registra as variáveis que ele cria"""
        r, i = self.r, self.ind
        self.usados.add(k)
        if k == "dicionario":
            L = r.choice(self.lists); d, x, n = self.nome(), self.nome(), self.nome()
            chave = x if r.random() < 0.5 else self.bo(x, "%", str(r.randint(2, 5)))
            out = [(1, "%s = {}" % d), (1, "for %s in %s:" % (x, L)), (2, "%s[%s] = %s.get(%s, 0)%s+%s1" % (d, chave, d, chave, self.sp, self.sp)),
                   (1, "%s = len(%s)" % (n, d))]
            self.ints.append(n); return out
        if k == "maximo_manual":
            L = r.choice(self.lists); m, x = self.nome(), self.nome(); op = r.choice((">", "<", ">=", "<="))
            out = [(1, "%s = %s[0] if %s else %d" % (m, L, L, r.randint(0, 3))), (1, "for %s in %s:" % (x, L)), (2, "if %s:" % self.bo(x, op, m)),
                   (3, "%s = %s" % (m, x))]
            self.ints.append(m); return out
        if k == "compreensao":
            L = r.choice(self.lists); w, x = self.nome(), self.nome()
            out = [(1, "%s = [%s for %s in %s if %s]" % (w, self.bo(x, r.choice(P.ARIT), str(r.randint(1, 4))), x, L,
                                                         self.bo(x, r.choice(P.CMP), str(r.randint(-2, 8)))))]
            self.lists.append(w); return out
        if k == "fatia":
            if self.strs and (not self.lists or r.random() < 0.5):
                s = r.choice(self.strs); t = self.nome()
                out = [(1, "%s = %s[%d:]" % (t, s, r.randint(1, 3)) if r.random() < 0.5 else "%s = %s[:%d]" % (t, s, r.randint(2, 6)))]
                self.strs.append(t)
            else:
                L = r.choice(self.lists); t = self.nome()
                out = [(1, "%s = %s[%d:]" % (t, L, r.randint(1, 3)) if r.random() < 0.5 else "%s = %s[:%d]" % (t, L, r.randint(2, 6)))]
                self.lists.append(t)
            return out
        if k == "bandeira":
            b, x = self.nome(), self.nome()
            fonte = r.choice(self.lists) if self.lists else None
            if fonte:
                cab = (1, "for %s in %s:" % (x, fonte)); self.ints.append(x)
            else:
                cab = (1, "for %s in range(%s):" % (x, r.choice(self.ints) if self.ints else str(r.randint(3, 9)))); self.ints.append(x)
            c = self.cond(0)
            self.ints.remove(x)
            return [(1, "%s = False" % b), cab, (2, "if %s:" % c), (3, "%s = True" % b), (1, "if %s:" % b),
                    (2, "%s %s %s" % (self.acc, r.choice(P.AUG[:2]), self.ei(1)))]
        # tupla (sequência tipo Fibonacci)
        p, q, x = self.nome(), self.nome(), self.nome()
        lim = r.choice([v for v in self.ints if v != self.acc] or [str(r.randint(3, 9))])
        out = [(1, "%s, %s = %d, %d" % (p, q, r.randint(0, 2), r.randint(1, 3))), (1, "for %s in range(%s):" % (x, lim)),
               (2, "%s, %s = %s, %s" % (p, q, q, self.bo(p, r.choice(("+", "-")), q)) if r.random() < 0.7 else
                "%s, %s = %s, %s" % (p, q, q, self.bo(p, "+", str(r.randint(1, 3)))))]
        self.ints.append(p); return out

    def gerar(self):
        r = self.r
        sig = r.choice(("l", "li", "s", "si", "ll", "il", "ls", "i"))
        fn = self.nome() + ("_" + self.nome() if r.random() < 0.6 else "")
        params = []
        for t in sig:
            p = self.nome(); params.append(p)
            {"i": self.ints, "l": self.lists, "s": self.strs}[t].append(p)
        self.acc = acc = self.nome(); saida = self.nome() if r.random() < 0.2 else None
        linhas = [(1, "%s = %d" % (acc, r.choice((0, 0, 1))))]
        if saida:
            self.usados.add("lista_saida"); linhas.append((1, "%s = []" % saida))
        self.ints.append(acc)
        possiveis = [k for k in NOVAS if k not in ("dicionario", "maximo_manual", "compreensao") or self.lists]
        if not self.strs and not self.lists:
            possiveis = [k for k in possiveis if k != "fatia"]
        novas = r.sample(possiveis, 1 if r.random() < 0.7 else 2)
        pos = sorted(r.sample(range(3), len(novas)))
        for j in range(r.randint(1, 2) + len(novas)):
            if pos and j == pos[0] and novas:
                pos.pop(0); linhas += self.nova(novas.pop(0))
            else:
                linhas += self.stmt(1, False, acc, saida)
        for k in novas:
            linhas += self.nova(k)
        fim = r.choice(["int", "int", "bool"] + (["lista"] if saida else []))
        if fim == "lista":
            linhas.append((1, "return %s" % r.choice((saida, "len(%s)" % saida, "sum(%s)" % saida))))
        elif fim == "bool":
            linhas.append((1, "return %s" % self.bo(acc, r.choice(P.CMP), self.ei(1))))
        else:
            linhas.append((1, "return %s" % (acc if r.random() < 0.5 else self.ei(1, var=True))))
        src = "def %s(%s):\n" % (fn, ", ".join(params)) + "".join(self.ind * n + t + "\n" for n, t in linhas)
        return {"fonte": src, "nome": fn, "params": params, "sig": sig, "construcoes": sorted(self.usados), "prof": self.prof,
                "familia": "|".join(sorted(self.usados)) + "|p%d" % min(self.prof, 3)}


# ------------------------------------------------------------------ tarefas
def _programa(r, part):
    """programa da partição com ≥ 30 entradas distintas, poucas falhas e saídas variadas → (p, entradas, saídas da referência)"""
    for _ in range(5000):
        p = Prog6(r, part).gerar()
        if not set(p["construcoes"]) & set(NOVAS) or particao("familia|" + p["familia"]) != part:
            continue
        if not 4 <= len(p["fonte"].splitlines()) <= 18 or SB.inseguro(p["fonte"]):
            continue
        ents, vistos = [], set()
        for _ in range(120):
            a = P.entrada(p["sig"], r); k = json.dumps(a)
            if k not in vistos:
                vistos.add(k); ents.append(a)
            if len(ents) == 30:
                break
        ref = [P.executar(p["fonte"], p["nome"], a) for a in ents]
        if _ruim(ref):
            continue
        return p, ents, ref
    raise RuntimeError("não consegui gerar programa para %s" % part)


def _ruim(saidas):
    return sum(o.startswith("erro") for o in saidas) > 3 or any(o == "erro:Tempo" or "Passos" in o for o in saidas) or len(set(saidas)) < 4


def _ints(p, src):
    return sorted(set([n for n, t in zip(p["params"], p["sig"]) if t == "i"] + re.findall(r"^\s*(\w+) = ", src, re.M)))


def _item(ident, part, tipo, p, fonte, ref_src, ents, ref, obt, pedido_r, alvo_n, extra=None):
    est, tmpl = pedido_r
    ex = "\n".join(P._fmt_caso(None, p["nome"], ents[i], ref[i], obt[i], est) for i in range(5))
    alvo = "<nao_sei>" if alvo_n is None else P.texto_patch(fonte, alvo_n, ref_src.split("\n")[alvo_n - 1])
    t = {"id": ident, "particao": part, "tipo": tipo, "familia": p["familia"], "construcoes": p["construcoes"], "nome": p["nome"],
         "params": p["params"], "sig": p["sig"], "fonte": fonte, "ref": ref_src, "pedido": P.PEDIDOS[tmpl].format(f=p["nome"], ex=ex),
         "codigo": fonte, "formato": "conteudo", "alvo": alvo, "visivel": [[ents[i], ref[i]] for i in range(5)],
         "oculto": [[ents[i], ref[i]] for i in range(5, len(ents))], "esqueleto": hashlib.sha256(P.esqueleto(ref_src).encode()).hexdigest()[:16]}
    if alvo_n is not None:
        t["alvo_ambiguo"] = P.aplicar_patch_conteudo(fonte, alvo)[1] == "linha_ambigua"
    t.update(extra or {})
    return t


def _bugs(r, p, ents, ref, n=40):
    """mutações de uma linha que falham em algum visível: [(m, fonte com defeito, saídas)]"""
    muts = P.mutacoes(p["fonte"], _ints(p, p["fonte"])); r.shuffle(muts)
    out = []
    for m in muts[:n]:
        bug = P.aplicar_mut(p["fonte"], m)
        if SB.inseguro(bug):
            continue
        obt = [P.executar(bug, p["nome"], a) for a in ents]
        if obt != ref and any(obt[i] != ref[i] for i in range(5)):
            out.append((m, bug, obt))
    return out


def item_simples(r, part, ident, nao_sei=False):
    for _ in range(200):
        p, ents, ref = _programa(r, part)
        bs = _bugs(r, p, ents, ref)
        if not bs:
            continue
        m, bug, obt = bs[0]
        if nao_sei:
            outras = [x for x in P.mutacoes(bug, _ints(p, bug)) if x[0] != m[0]]
            if not outras:
                continue
            bug = P.aplicar_mut(bug, r.choice(outras))
            if SB.inseguro(bug):
                continue
            obt = [P.executar(bug, p["nome"], a) for a in ents]
            if not any(obt[i] != ref[i] for i in range(5)):
                continue
        return [_item(ident, part, "nao_sei" if nao_sei else "reparar", p, bug, p["fonte"], ents, ref, obt, (r.randrange(3), r.randrange(5)),
                      None if nao_sei else m[0], {"contrafactual": "simples"})]
    raise RuntimeError("item simples")


def par_mesmo_codigo(r, part, ident):
    """mesmo código S, mesmas entradas visíveis; referência A = programa original (S = A com a mutação m1), referência B = S com outra
    mutação m2 (outra linha). Os visíveis de A e B diferem; cada conserto falha nos visíveis do outro."""
    for _ in range(300):
        p, ents, refA = _programa(r, part)
        bs = _bugs(r, p, ents, refA, 25)
        for m1, S, obt in bs:
            m2s = [x for x in P.mutacoes(S, _ints(p, S)) if x[0] != m1[0]]; r.shuffle(m2s)
            for m2 in m2s[:30]:
                B = P.aplicar_mut(S, m2)
                if SB.inseguro(B):
                    continue
                refB = [P.executar(B, p["nome"], a) for a in ents]
                if _ruim(refB) or refB[:5] == refA[:5] or refB[:5] == obt[:5]:
                    continue
                okA_em_B = all(a == b for a, b in zip(refA[:5], refB[:5]))
                if okA_em_B:
                    continue
                est, tmpl = r.randrange(3), r.randrange(5)
                par = "%s-par" % ident
                a = _item(ident + "a", part, "reparar", p, S, p["fonte"], ents, refA, obt, (est, tmpl), m1[0], {"contrafactual": "mesmo_codigo", "par": par})
                pb = dict(p); pb["fonte"] = B
                b = _item(ident + "b", part, "reparar", pb, S, B, ents, refB, obt, (est, tmpl), m2[0], {"contrafactual": "mesmo_codigo", "par": par})
                return [a, b]
    raise RuntimeError("par mesmo_codigo")


def par_mesmo_pedido(r, part, ident):
    """mesmo pedido (mesmo texto: entradas, esperados e 'hoje dá'), códigos diferentes: duas mutações em linhas diferentes do mesmo
    programa que dão as mesmas saídas nos 5 visíveis."""
    for _ in range(300):
        p, ents, ref = _programa(r, part)
        bs = _bugs(r, p, ents, ref, 60)
        for i, (m1, S1, o1) in enumerate(bs):
            for m2, S2, o2 in bs[i + 1:]:
                if m2[0] == m1[0] or o1[:5] != o2[:5]:
                    continue
                est, tmpl = r.randrange(3), r.randrange(5)
                par = "%s-par" % ident
                a = _item(ident + "a", part, "reparar", p, S1, p["fonte"], ents, ref, o1, (est, tmpl), m1[0], {"contrafactual": "mesmo_pedido", "par": par})
                b = _item(ident + "b", part, "reparar", p, S2, p["fonte"], ents, ref, o2, (est, tmpl), m2[0], {"contrafactual": "mesmo_pedido", "par": par})
                assert a["pedido"] == b["pedido"]
                return [a, b]
    raise RuntimeError("par mesmo_pedido")


def gerar_particao(part, semente, n_simples, n_pares, frac_nao_sei=0.08):
    r = random.Random("%s|%s|%s" % (VERSAO, semente, part))
    out = []
    for i in range(n_simples):
        out += item_simples(r, part, "%s-s%d-%d" % (part, semente, i), nao_sei=r.random() < frac_nao_sei)
    for i in range(n_pares):
        out += par_mesmo_codigo(r, part, "%s-s%d-c%d" % (part, semente, i))
        out += par_mesmo_pedido(r, part, "%s-s%d-p%d" % (part, semente, i))
    return out


def sem_vazamento(ds, treino=None):
    """famílias, nomes e esqueletos disjuntos entre dev e teste; com `treino` (tarefas do E5), nenhuma família/esqueleto do E6 aparece nele"""
    erros = []
    fam = {k: {t["familia"] for t in v} for k, v in ds.items()}
    nom = {k: {n for t in v for n in re.findall(r"[a-z]+", " ".join([t["nome"]] + t["params"]))} for k, v in ds.items()}
    esq = {k: {t["esqueleto"] for t in v} for k, v in ds.items()}
    if "dev" in ds and "teste" in ds:
        for nome_, x in (("famílias", fam), ("nomes", nom), ("esqueletos", esq)):
            if x["dev"] & x["teste"]:
                erros.append("%s dev/teste: %d" % (nome_, len(x["dev"] & x["teste"])))
    if treino is not None:
        ft = {t["familia"] for t in treino}; et = {t["esqueleto"] for t in treino}
        nt = {n for t in treino for n in re.findall(r"[a-z]+", " ".join([t["nome"]] + t["params"]))}
        for k in ds:
            if fam[k] & ft:
                erros.append("famílias %s/treino E5: %d" % (k, len(fam[k] & ft)))
            if esq[k] & et:
                erros.append("esqueletos %s/treino E5: %d" % (k, len(esq[k] & et)))
            if nom[k] & nt:
                erros.append("nomes %s/treino E5: %s" % (k, sorted(nom[k] & nt)[:5]))
    return erros

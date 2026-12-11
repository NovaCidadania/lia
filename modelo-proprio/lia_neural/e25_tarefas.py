"""E25 (docs/avaliacao/E25.md §1): partições.

Pool (fonte do RFT e do controle SFT; nunca avaliado como resultado):
  * estruturas já consumidas: o treino novo do E24 (6), o dev_ood do E24 (7), o dev_ood do E23 (8) e as 9 famílias in-dist;
  * pool_val: as mesmas famílias, tarefas novas, só para o critério da 2ª rodada (rendimento por buraco) e a validação do treino.
Desenvolvimento (formas registradas no E23.md como teste, NUNCA geradas antes):
  * dev_in: as 9 famílias do val_in do E21, tarefas novas;
  * dev_ood: "guarda_acum" (a guarda lê o acumulador) e "upd_chamada" (a atualização do corpo contém ABS/MIN/MAX).
Holdout estrutural (formas registradas no E24.md como teste, NUNCA geradas antes; gerado só depois do congelamento):
  * teste_in: as 9 famílias in-dist, tarefas novas;
  * teste_ood: "pos_if_composta" e "ret_aninhado".
A referência só é lida pela geração, pela verificação do RFT (só no pool) e pelos diagnósticos marcados como tal.
"""
from . import e21_tarefas as F21
from . import e23_tarefas as F23
from . import e24_tarefas as F24

VERSAO = "lia-e25-tarefas/1"
FAM_IN = [(f, ()) for f in F21.FAM_VAL_IN]
FAM_POOL = list(F24.FAM_TREINO) + [x for x, _n in F24.FAM_DEV_OOD] + [x for x, _n in F23.FAM_DEV_OOD] + FAM_IN
FAM_DEV_IN = FAM_IN
FAM_DEV_OOD = [  # ((corpo, mods), formas), n — as 5 famílias do teste do E23 (nunca geradas)
    ((("acum", ("guarda",)), ("guarda_acum",)), 30),
    ((("acum", ("pre_var",)), ("upd_chamada",)), 30),
    ((("conta", ("guarda",)), ("guarda_acum",)), 25),
    ((("mapa", ("guarda",)), ("upd_chamada",)), 25),
    ((("conta", ()), ("upd_chamada",)), 25),
]
FAM_TESTE_IN = FAM_IN
FAM_TESTE_OOD = list(F24.FAM_TESTE_OOD)                 # pos_if_composta, ret_aninhado (nunca geradas)
FORMAS_DEV = ("guarda_acum", "upd_chamada")
FORMAS_TESTE = F24.HOLDOUT


def nome(f, formas=()):
    return F24.nome(f, formas)


criar = F24.criar
assinatura = F24.assinatura
tracos = F24.tracos

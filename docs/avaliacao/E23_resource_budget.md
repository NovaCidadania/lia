# E23 — orçamento de recursos (registrado antes de gerar dados)

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Nenhum treino nesta época: todos os modelos são checkpoints congelados do E18, do E20 e do E21.

## Limites

| recurso | limite | medido no smoke |
|---|---|---|
| jobs concorrentes | ≤ 2 | 2 |
| RAM por job | ≤ 2 GB | RSS máximo de 541 MB, com 1 ou 2 jobs |
| threads torch por job | 2 | 2 |
| prazo por sistema e tarefa | 60 s, contando a montagem do fluxo dos esboços visitados (regra do E22) | máximo de 34 s, sem estouro |
| execuções por sistema e tarefa | 300 (níveis 10/50/100/300) | — |
| candidatos por buraco | F2 ≤ 256 (E22) e F3 ≤ 1024 (E23) | 1024 |
| feixe por buraco | W = 64 (o do E22, inalterado) | — |
| enumeração C0 | 500 programas ou 20 s | — |

## Tempo

Smoke com 4 tarefas consumidas do dev_ood do E22, 2 jobs em paralelo:
- de 92 a 139 s por tarefa, somando a cobertura e todos os sistemas;
- montagem de F3 entre 32 e 70 s por tarefa, em 6 a 8 esboços.

Estimativa com 2 jobs:
- **dev:** 135 + 150 tarefas ≈ 4 a 5 h;
- **teste:** 135 + 180 tarefas ≈ 4,5 a 5,5 h.

Antes de abrir o teste, as avaliações de dev são analisadas e congeladas. Nenhum treino roda em paralelo com qualquer avaliação.

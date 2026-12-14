# E28 — orçamento de recursos (registrado antes de rodar; imutável)

Este arquivo não muda depois do registro. O que for medido vai para `E28_medicoes.md`. Um desvio, se houver, entra num adendo ao fim, sem alterar o texto acima dele, e é registrado no `E28.md`.

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Sem modelos nem dados de terceiros.

| recurso | limite |
|---|---|
| RAM por job | **≤ 3 000 MB**, com parada real: todo job roda sob `e28_monitor`, que lê o VmRSS a cada 1 s e mata o job (código 3, `MORTO_POR_MEMORIA`) se passar |
| jobs concorrentes | ≤ 2 |
| threads torch por job | 2 |
| treino | nenhum nesta época |
| busca por sistema e tarefa | 300 execuções de programas completos nos exemplos visíveis e 60 s |
| semente/partição | sementes novas 28001 (dev) e 28003 (holdout) |

O limite de 3 GB vem do E27: os treinos chegaram a 2,5–2,7 GB (desvio D1 do E27) e as avaliações ficaram abaixo de 1 GB. Sem treino nesta época, a avaliação deve ficar bem abaixo do limite.

Nenhuma avaliação roda em paralelo com a suíte de testes.

## Projeção (antes de rodar)

Os tempos do smoke vêm de tarefas consumidas do E27.

- **C1 (calibração, dados consumidos do E27):** 136 tarefas × 3 sementes do SFT27 × 7 buscas, a ~90 s por tarefa. Total de ≈ 3,5 h de CPU, ≈ 1,7 h em 2 jobs.
- **Dev:** 176 tarefas (122 alvo + 54 retenção), com 6 listas F4 (BASE e SFT27 × 3) e 21 buscas por tarefa, a ~6–8 min por tarefa. Total de ≈ 9–12 h em 2 jobs.
- **Holdout:** 178 tarefas (124 alvo + 54 in-dist), ≈ 9–12 h em 2 jobs.

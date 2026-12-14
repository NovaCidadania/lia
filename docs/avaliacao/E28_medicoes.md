# E28 — medições de recursos e de execução

O orçamento registrado (`E28_resource_budget.md`) é imutável. Este arquivo guarda o que foi medido. O pico vem do `e28_monitor` (VmRSS/VmHWM a cada 1 s e `ru_maxrss` do filho), com uma linha por job em `~/.lia/modelo-proprio/e28/logs/monitor.log`.

## Fase 0 e preparação (antes do registro dos gates; dados consumidos do E27)

| etapa | medido | RSS máx. |
|---|---|---|
| `e28_diag_e27` (registros gravados, ordem DIV-P) | 4 s | 296 MB |
| `e28_sinal` (43 tarefas, 108 buracos fundos) | 699 s | 658 MB |
| smoke das buscas (8 tarefas consumidas, SFT27-s1) | 373 s | 602 MB |
| smoke do `calibrar` (2 tarefas consumidas, diretório temporário, descartado) | 194 s (80 / 103 s por tarefa) | 664 MB |
| suíte `teste_e28` | 31/31 | — |

## Medições

| etapa | medido | RSS máx. (pico do monitor) |
|---|---|---|
| C1 `calibrar --parte 0 --partes 2` (68 tarefas × 3 sementes × 7 buscas) | 10 187 s (~150 s por tarefa) | 967 MB, rc 0 |
| C1 `calibrar --parte 1 --partes 2` (em paralelo, 2 jobs) | 10 224 s | 1 010 MB, rc 0 |
| `e28_cli c1` | 4 s | 101 MB, rc 0 |

O C1 levou 2,8 h contra 1,7 h projetadas no orçamento. O smoke de 2 tarefas subestimou o tempo por tarefa (80–103 s medidos, cerca de 150 s reais). Nenhum job passou de 3 GB, e nenhum foi morto pelo monitor (as linhas `MORTO_POR_MEMORIA` em `monitor.log` são do teste da suíte). A época parou no C1, e nenhuma outra etapa foi rodada.


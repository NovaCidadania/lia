# E30 — orçamento de recursos (registrado antes de qualquer dado do E30; imutável)

As medições ficam em `E30_medicoes.md`.

## Limite e monitoramento

- Todo job roda sob `e29_limite`, com cgroup `MemoryMax` e `MemorySwapMax=0`. É um limite do kernel: o job que passar morre, e o job sai com 3 e marca `MORTO_POR_MEMORIA`.
- O pico do grupo (`memory.peak`) e o VmHWM do processo principal são lidos a cada 1 s (o pedido era ≤ 5 s). Ficam no log `~/.lia/modelo-proprio/e30/logs/limite.log` (`LIA_E29_LOG`).

## Fase 1 (G1): só avaliação

| item | valor |
|---|---|
| limite por job | 4 000 MB |
| jobs simultâneos | ≤ 2, com 2 threads cada |
| treino em paralelo | nenhum |
| medido no E29 (mesmo código de avaliação, 9 geradores) | pico de grupo 646–796 MB, VmHWM ≤ 987 MB |
| projeção `teste_alvo` (126 tarefas, 6 geradores, 2 partes) | ~8–9 h |
| projeção `teste_in` (54 tarefas, 2 partes) | ~4 h |

Se um job for morto: parar, registrar o desvio e rodar de novo só aquele job, sozinho, com 6 000 MB.

## Fases 2 e 3 (registradas depois do G1, antes dos dados delas)

| item | valor |
|---|---|
| treino de 2,28 M | 4 000 MB por job, ≤ 2 jobs |
| treino de ~10 M | até 6 000 MB, 1 job por vez |
| avaliação em paralelo com treino | nunca |

A vazão e o pico de cada tamanho serão medidos num smoke e registrados no adendo da fase 2, antes de fixar os passos.

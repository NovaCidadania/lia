# E29 — orçamento de recursos (registrado antes de rodar; imutável)

Este arquivo não muda depois do registro. O que for medido vai para `E29_medicoes.md`. Um desvio, se houver, entra num adendo ao fim, sem alterar o texto acima dele, e é registrado no `E29.md`.

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Sem modelos nem dados de terceiros.

| recurso | limite |
|---|---|
| RAM por job | **≤ 3 000 MB, limite rígido do kernel**: todo job roda sob `e29_limite`, dentro de um cgroup próprio (`systemd-run --user --scope -p MemoryMax=3000M -p MemorySwapMax=0 -p OOMPolicy=continue`). Qualquer processo do job, filhos incluídos, que leve o grupo acima do limite é morto pelo OOM do cgroup, mesmo num pico curto. O job sai com código 3 e é marcado `MORTO_POR_MEMORIA` |
| medição | `memory.peak` do grupo (todos os processos) e VmHWM dos processos, lidos a cada 1 s (o pedido era ≤ 5 s). O pico final exato é gravado pelo próprio grupo ao terminar. Uma linha por job vai para `~/.lia/modelo-proprio/e29/logs/limite.log` |
| jobs concorrentes | ≤ 2 |
| threads torch por job | 2 |
| treino | 6 continuações (CE29 e RK29 × 3 sementes), 2 000 passos cada |
| busca por sistema e tarefa | SH4, 300 execuções de programas completos nos exemplos visíveis e 60 s |
| sementes | 29000 (currículo), 29001 (dev), 29003 (holdout), 29999 (piloto de viabilidade, descartado) |

**Por que 3 GB.** Os treinos do E27 chegaram a 2,5–2,7 GB (desvio D1 do E27). No smoke do E29, com os 52 955 exemplos reais de replay, 30 passos chegaram a 1 909 MB (CE) e 1 876 MB (CE + ranking) de pico do grupo.

**Se um job for morto por memória.** A época para. O motivo é registrado como desvio, e só aquele job roda de novo, sozinho (1 job), com limite de 5 000 MB, como você autorizou ("4–5 GB com 1 job por vez"). Nada mais muda.

**Por que o monitor do E28 foi trocado.** Ele lia o VmRSS do processo principal a cada 1 s e só matava se essa leitura passasse do limite. Um pico entre duas leituras, ou a memória de um subprocesso, passava sem parada. O `e29_limite` foi validado na suíte com um pico curto no processo principal (morto), um pico num subprocesso (morto e marcado) e um job normal (pico medido, rc 0).

Nenhum treino roda junto com avaliação ou com a suíte de testes, e nenhuma avaliação roda junto com a suíte.

## Projeção (antes de rodar)

Os tempos vêm dos smokes do E29 em tarefas do `cur_val` do E27 (dado de treino) e das avaliações do E27.

| etapa | trabalho | tempo |
|---|---|---|
| dados (`dados_cur`, `c0`, com piloto) | 750 tarefas de currículo + 66 de `cur_val29` + piloto de 12 grupos | < 1 h |
| rótulos | 750 tarefas × 3 geradores × ~14 s | ≈ 8,7 h de CPU, ≈ 4,4 h em 2 jobs |
| treino CE29 | 3 × 2 000 passos × 0,8 s | ≈ 27 min cada |
| treino RK29 | 3 × 2 000 passos × 4,0 s | ≈ 2,2 h cada |
| treinos (2 jobs) | 6 treinos | ≈ 4 h |
| `diag_cur` | 20 tarefas × 9 geradores | ≈ 1 h |
| dev | 174 tarefas (120 alvo + 54 retenção), 9 listas F4 (BASE, CE29, RK29 × 3) + A0, centro, N0, C0, posição oracle só no alvo; ~11–13 min por tarefa (E27: 13 min com 9 listas) | ≈ 16–19 h em 2 jobs |
| holdout | 180 tarefas (126 alvo + 54 in-dist) | ≈ 17–20 h em 2 jobs |

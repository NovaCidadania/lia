# E30 — medições de recursos e de execução

O orçamento (`E30_resource_budget.md`) é imutável; aqui fica o que foi medido. O pico é o `memory.peak` do cgroup de cada job (`e29_limite`), e o log é `~/.lia/modelo-proprio/e30/logs/limite.log`.

## Fase 1 (G1)

| job | medido | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| suíte `teste_e30` | 18/18 | — | — | — |
| `congelar_g1` | 32 arquivos com hash | 62 MB | — | 0 |
| `dados_g1` | `teste_alvo` 126 (sha 25c63cc1…), `teste_in` 54 (sha 0aff87fd…), 26 s | 451 MB | 457 MB | 0 |
| smoke de `avaliar` (1 tarefa consumida do `teste_alvo` do E27, `.smoke1`, fora da análise) | 573 s: preparação das F4 398 s, oráculo 88 s | 534 MB | 605 MB | 0 |
| `avaliar teste_alvo` parte 0 (63 tarefas) | 34 684 s (9,6 h) | 739 MB | 754 MB | 0 |
| `avaliar teste_alvo` parte 1 (63 tarefas) | 32 761 s (9,1 h) | 655 MB | 682 MB | 0 |
| `avaliar teste_in` parte 0 (27 tarefas) | 8 647 s (2,4 h) | 672 MB | 648 MB | 0 |
| `avaliar teste_in` parte 1 (27 tarefas) | 8 800 s (2,4 h) | 703 MB | 684 MB | 0 |
| `analisar_g1` (uma vez) | 16 s | 15 MB | 27 MB | 0 |

**Duplicatas.** Contra todo o dado anterior (E18–E29, treino e avaliação), as duplicatas por tokens são 0/126 e 0/54. Contra o treino, também 0 (`duplicatas_com_treino`). O campo `duplicatas_com_qualquer_anterior` do manifesto (126/54) está errado por defeito do diagnóstico, não dos dados: ele compara com o conjunto `vistos`, onde `_gerar` já inclui as tarefas recém-geradas. A recontagem com um `_vistos()` novo, feito antes da gravação, dá 0/0. O manifesto é somente leitura e fica como está.

Os jobs rodaram 2 em paralelo, cada um com 2 threads. Nenhum foi morto pelo cgroup e nenhum gerou Traceback. O total foi de ~12 h de relógio, dentro da projeção do orçamento (teste_alvo ~8–9 h por parte em paralelo, teste_in ~4 h). Cada tarefa do `teste_alvo` levou ~520–550 s. O pico máximo da fase 1 foi de 754 MB por job, abaixo de 1/5 do limite de 4 000 MB.

## Fases 2 e 3 — piloto e smokes (antes de qualquer dado)

| job | medido | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| piloto de viabilidade (68 células × 200 tentativas, semente 30999, nada gravado) | 464 s; 2 752 aceitas; entrada sem corte máx. 265 tokens (corte em 348); programa máx. 67 tokens | 154 MB | 232 MB | 0 |
| vazão Z2M, 2 threads, 200 passos (sem micro-lotes) | 1,391 passos/s | 2 262 MB | 2 351 MB | 0 |
| vazão Z10M, 2 threads, 200 passos (sem micro-lotes) | 0,334 passos/s | 5 344 MB | 5 425 MB | 0 |
| vazão Z10M, 4 threads, 200 passos (sem micro-lotes) | 0,445 passos/s | 5 491 MB | 5 573 MB | 0 |
| vazão Z10M, 4 threads, 150 passos (2 micro-lotes) | 0,436 passos/s | 3 428 MB | 3 512 MB | 0 |
| vazão Z2M, 2 threads, 200 passos (2 micro-lotes) | 1,376 passos/s | 1 608 MB | 1 698 MB | 0 |
| smoke da busca estendida (2 tarefas do piloto, semente 30997; cabeça laço2 de smoke, 2 épocas; BASE e CE29) | 116 s e 185 s por tarefa; a tarefa `seq` é achada pelo BASE e pelo CE29; na `anin`, o equivalente está coberto na F4, mas não foi achado | 1 108 MB | 1 197 MB | 0 |

O pico de 5,5 GB do Z10M sem micro-lotes ficou perto do limite de 6 GB. Por isso o treino do zero usa 2 micro-lotes (§4.5), com o mesmo gradiente.

## Fase 2 — dados, cabeça laço2, CE30 e dev2

| job | medido | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| `dados2` (cur30 3 800, cur_val30 228, dev2 72; duplicatas 0/0/0) | 1 518 s | 233 MB | 281 MB | 0 |
| `laco --semente 1` (27 526 exemplos: `-` 24 126, `seq` 2 600, `anin` 800; 6 épocas, 2 586 passos) | 3 852 s | 1 832 MB | 1 917 MB | 0 |
| `laco --semente 2` (em paralelo com a s1) | 3 862 s | 1 860 MB | 1 944 MB | 0 |
| `treinar CE30 s1` (de CE29-s1, 2 000 passos, 59 885 exemplos) | 2 123 s | 2 548 MB | 2 634 MB | 0 |
| `treinar CE30 s2` (em paralelo com a s1) | 2 130 s | 2 548 MB | 2 634 MB | 0 |
| `treinar CE30 s3` | 1 829 s | 2 544 MB | 2 627 MB | 0 |
| `avaliar dev2` parte 0 (36 tarefas; BASE, CE30 e controles) | 23 893 s (6,6 h) | 701 MB | 745 MB | 0 |
| `avaliar dev2` parte 1 (36 tarefas) | 25 233 s (7,0 h) | 703 MB | 762 MB | 0 |
| `analisar_dev` | 3 s | 14 MB | 24 MB | 0 |

Nenhum job foi morto pelo cgroup e nenhum gerou Traceback. Os logs têm só dois avisos do PyTorch: NumPy ausente e conversão de tensor com `requires_grad` para escalar no log de perda. Nenhum dos dois afeta o treino. O pico máximo da fase 2 foi de 2 634 MB (CE30), abaixo do limite de 4 000 MB. A avaliação nunca rodou junto com treino. Uma tarefa do dev2 levou em média ~690 s (faixa de 340 a 1 110 s).

**Hashes dos pesos do CE30 (sha256[:16]):** s1 074abb9cadbdbb0b, s2 d54591e359de0973, s3 d867d970d220eb00.

**Validação no fim do treino (perda de CE):**

| semente | `val_id_e18` | `cur_val30` |
|---|---|---|
| s1 | 0,0735 | 0,0781 |
| s2 | 0,0802 | 0,0757 |
| s3 | 0,0746 | 0,0767 |

No passo 0, a s1 tinha `val_id_e18` 0,0878 e `cur_val30` 2,0043.

**G3** foi lançado por volta das 17:44 de 16/12/2026, depois do fim da avaliação do dev2. O Z10M roda s1 → s3 com 4 threads e limite de 6 000 MB. O Z2M roda s1 → s3 em paralelo, com 2 threads e limite de 4 000 MB. Nenhuma avaliação roda junto.

**Desvio de tempo no G3 (só tempo, não resultado; registrado conforme a nota do usuário).** Os passos, os dados, a ordem dos lotes e os limites de memória seguem como registrado. Na primeira hora, a vazão real ficou bem abaixo dos smokes:

| braço | vazão real (passos/s) | smoke (passos/s) |
|---|---|---|
| Z10M | ~0,22 | 0,436 |
| Z2M | ~0,63–0,70 | 1,376 |

Há duas causas:
- disputa de CPU entre os dois treinos (6 threads em 4 núcleos), que no smoke rodaram sozinhos;
- outros programas do usuário rodando ao mesmo tempo: builds Gradle/Java e navegadores, com carga média de ~5,5.

Projeção nesse ritmo:
- Z10M: ~19 h por semente, ~2–2,5 dias para as três;
- Z2M: ~6 h por semente.

## G3 — treinos do zero (parcial)

| job | medido | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| `treinar Z2M s1` (15 000 passos, 2 threads, em paralelo com Z10M s1) | 22 496 s (6,2 h) | 1 879 MB | 1 900 MB | 0 |
| `treinar Z2M s2` | 21 335 s (5,9 h) | 2 005 MB | 1 939 MB | 0 |
| `treinar Z2M s3` | 22 920 s (6,4 h) | 1 883 MB | 1 947 MB | 0 |
| `treinar Z10M s1` (15 000 passos, 4 threads) | 59 331 s (16,5 h) | 3 840 MB | 3 849 MB | 0 |
| `treinar Z10M s2` | **interrompido** perto do passo 11 000–12 000, depois de 11 h 03 min | 3,7 GB (pico do escopo systemd) | — | sem rc |

**Interrupção do Z10M s2 (17/12/2026, ~21:16).** O treino não foi morto pelo cgroup do `e29_limite`: o pico foi de 3,7 GB, contra um limite de 6 000 MB. Quem parou o job foi o Claude Code, que encerra a shell de fundo da sessão quando a memória do sistema fica criticamente baixa com a sessão ociosa. Com a shell foi junto o escopo do treino.

Nessa hora, outros programas da máquina ocupavam a maior parte da RAM, e o swap chegou a 9 GB:
- clickhouse-server;
- Chrome;
- Teams;
- Firefox.

Não há checkpoint intermediário, porque o `do_zero` só grava no fim. A s2 precisa ser refeita do zero, e a s3 ainda não começou. A última validação registrada foi no passo 11 000, com `cur_val30` 0,0655 e `val_id_e18` 0,0859.

Para o G4 ("nenhum job morto"), isso é uma morte por pressão externa de memória, não por estouro do orçamento do job. Fica registrado como desvio, e a decisão de como contar cabe ao usuário. Nada foi reiniciado sem autorização.

**Retomada (18/12/2026, 05:01; o usuário escolheu a opção 1, refazer como registrado).**
- **Arquivamento:** o diretório e o log parciais da s2 foram renomeados para `Z10M-s2.interrompido/` e `z10m-2.interrompido.log`. Não entram na análise.
- **Lançamento:** Z10M s2 (do zero) e s3 rodam um por vez, com 4 threads e limite de 6 000 MB, pelo mesmo `e29_limite`. O job é um serviço `systemd --user` (`e30-g3b.service`, script copiado em `~/.lia/modelo-proprio/e30/f2/e30_g3b.sh`), fora da sessão do Claude Code, para não ser encerrado junto com a shell.
- **Conferência:** a nova s2 tem os mesmos 59 979 exemplos do Z2M s2 e da tentativa interrompida, e a mesma perda no passo 0 (`val_id_e18` 4,3077, `cur_val30` 4,2522). Ou seja, mesma inicialização, mesmos dados e mesma ordem.

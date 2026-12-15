# E29 — medições de recursos e de execução

O orçamento registrado (`E29_resource_budget.md`) é imutável. Este arquivo guarda o que foi medido. O pico é o `memory.peak` do cgroup de cada job (`e29_limite`), com uma linha por job em `~/.lia/modelo-proprio/e29/logs/limite.log`.

## Preparação (antes do registro; só dado de treino do E27)

| etapa | medido | pico do grupo |
|---|---|---|
| piloto de rótulos (6 tarefas `cur_val` do E27, SFT27-s1) | F4 do esboço da referência 5–12 s, rótulo 0,6–1,6 s por tarefa | 739 MB (RSS) |
| smoke de rótulos + escores + 10 passos só de ranking (8 tarefas) | 13,6 s por tarefa; 3,0 s por passo de ranking (4 buracos) | 1 171 MB |
| smoke de treino CE, 30 passos, 52 955 exemplos de replay | 0,81 s por passo | 1 909 MB |
| smoke de treino CE + ranking, 30 passos, 2 820 itens | 3,95 s por passo | 1 876 MB |
| `e29_limite` (validação) | pico num subprocesso: morto e marcado; pico no processo principal: morto (rc 137 → 3); job normal: pico 104 MB, rc 0 | — |
| suíte `teste_e29` | 35/35 | — |

## Medições

### Fase 1 — rótulos (2 jobs por vez, 3000 MB cada, 2 threads)

| job | tempo | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| rótulos s1 parte 0 / 1 | 5 228 / 5 180 s | 537 / 560 MB | 748 / 768 MB | 0 / 0 |
| rótulos s2 parte 0 / 1 | 4 976 / 5 063 s | 556 / 552 MB | 768 / 763 MB | 0 / 0 |
| rótulos s3 parte 0 / 1 | 5 188 / 5 199 s | 561 / 709 MB | 772 / 917 MB | 0 / 0 |

Cerca de 14 s por tarefa (projeção: 13,6 s). Total da etapa: 4,3 h.

| semente | tarefas | puladas | buracos | com negativa | difíceis | referência fora das 128 | neg | amb (passa visíveis) | pos | desc (64 sim, 300 não) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 750 | 0 | 3 800 | 3 791 | 1 223 | 399 | 379 848 | 4 896 | 20 025 | 349 |
| 2 | 750 | 0 | 3 800 | 3 791 | 1 305 | 468 | 379 932 | 5 179 | 20 301 | 366 |
| 3 | 750 | 0 | 3 800 | 3 791 | 1 229 | 399 | 380 666 | 5 042 | 19 944 | 364 |

Nenhum item de ranking foi cortado (contexto, sem positiva permitida, sem negativa permitida, peças proibidas pelo autômato: 0 nas 3 sementes). Itens de ranking por semente: 3 791.

### Fase 1 — treinos (2 000 passos, 2 jobs por vez, 3000 MB cada)

| braço | tempo | s/passo | pico do grupo | VmHWM | rc |
|---|---|---|---|---|---|
| RK29-s1 | 10 374 s | ~5,0 | 2 633 MB | 2 823 MB | 0 |
| RK29-s2 | 10 248 s | ~4,9 | 2 593 MB | 2 785 MB | 0 |
| RK29-s3 | 9 173 s | ~4,4 | **3 000 MB** | **3 085 MB** | 0 |
| CE29-s1 | 2 033 s | ~1,0 | 2 627 MB | 2 832 MB | 0 |
| CE29-s2 | 2 029 s | ~1,0 | 2 583 MB | 2 747 MB | 0 |
| CE29-s3 | 2 065 s | ~1,0 | 2 598 MB | 2 802 MB | 0 |

RSS durante os passos: 1,6–1,9 GB. O pico acontece no fim (validação final e gravação). **Observação O1 (RK29-s3):** o grupo encostou no teto de 3 000 MB, e o VmHWM (RSS máximo do processo, que inclui páginas de bibliotecas compartilhadas) passou dele em 85 MB. O kernel não matou o job (sem `oom_kill` em `memory.events`, rc 0): o kernel recuperou memória no teto em vez de matar (presumivelmente cache de arquivo, que o `memory.peak` do cgroup conta; o `e29_limite` não registra o contador `max` de `memory.events`, então isso não foi medido). Registrado aqui, sem reexecução. Para a avaliação, que mede ~1 GB por job no E28, o teto segue em 3 000 MB.

Curvas de validação (perda média por token, CE; ranking no `rank_val` de 200 itens):

| braço | val_id_e18 0 → 1000 → 2000 | cur_val29_ref 0 → 1000 → 2000 | rank perda 0 → 2000 | rank top-1 0 → 2000 |
|---|---|---|---|---|
| RK29-s1 | 0,102 → 0,223 → 0,146 | 0,322 → 0,749 → 0,567 | 2,35 → 0,19 | 0,615 → 0,95 |
| RK29-s2 | 0,113 → 0,246 → 0,155 | 0,365 → 0,856 → 0,556 | 1,99 → 0,12 | 0,705 → 0,96 |
| RK29-s3 | 0,100 → 0,228 → 0,155 | 0,301 → 0,751 → 0,534 | 2,14 → 0,22 | 0,65 → 0,935 |
| CE29-s1 | 0,102 → 0,111 → 0,088 | 0,322 → 0,243 → 0,168 | — | — |
| CE29-s2 | 0,113 → 0,123 → 0,090 | 0,365 → 0,280 → 0,196 | — | — |
| CE29-s3 | 0,100 → 0,110 → 0,088 | 0,301 → 0,269 → 0,170 | — | — |

A perda de ranking (λ = 1, 4 buracos por passo) aprende a ordenar as peças no contexto da referência (top-1 0,62–0,71 → 0,94–0,96), mas sobe a CE da referência em relação ao ponto de partida (cur_val29_ref 0,30–0,37 → 0,53–0,57), enquanto o CE29 a reduz (→ 0,17–0,20). Isso é efeito do braço, não defeito: a perda de ranking desloca massa entre peças válidas sem ancorar a referência à probabilidade absoluta. O gate é ponta a ponta (G2 no dev); as curvas não decidem nada.

### Dados do dev, diagnóstico e smoke de avaliação

| job | tempo | pico do grupo | VmHWM | rc |
|---|---|---|---|---|
| `dados_dev` (dev_alvo 120, retencao 54; 0 duplicatas com o treino; 120/120 formas abstratas novas) | 91 s | 408 MB | 530 MB | 0 |
| `diag_cur` (20 tarefas `cur_val29` × 9 geradores) | 2 027 s | 508 MB | 712 MB | 0 |
| smoke de `avaliar` (2 tarefas consumidas do `teste_alvo` do E27, arquivo `.smoke2`, fora da análise) | 1 701 s | 639 MB | 801 MB | 0 |

No smoke, cada SH4 levou 10–15 s e gastou as 300 execuções reais que tinha (executor próprio por sistema). O custo por tarefa está na preparação das listas F4 do oráculo de cobertura (450–716 s) e no oráculo (100–150 s), não na busca.

**Diagnóstico de posição (`diag_cur`, só diagnóstico, oráculo em contexto guloso, 99 buracos de 20 tarefas de validação das células treinadas):**

| gerador | fora da lista F4 | top-1 | top-4 | top-20 | mediana da pior posição | cobertura equivalente (tarefas) |
|---|---|---|---|---|---|---|
| BASE-s1 / s2 / s3 | 6 / 7 / 9 | 65 / 60 / 58 | 70 / 69 / 67 | 81 / 76 / 79 | 64 / 229 / 193 | 14 / 14 / 11 |
| CE29-s1 / s2 / s3 | 3 / 2 / 2 | 67 / 62 / 67 | 76 / 77 / 79 | 87 / 88 / 86 | 28 / 17 / 23 | 17 / 18 / 18 |
| RK29-s1 / s2 / s3 | 13 / 12 / 11 | 59 / 59 / 62 | 69 / 69 / 69 | 76 / 73 / 74 | fora / fora / 202 | 9 / 10 / 11 |

O RK29 ordena melhor a lista **do BASE** em que foi treinado (`rank_val` top-1 0,94–0,96), mas na **sua própria** lista F4 a peça certa sai mais vezes da lista (2–3 no CE29 → 11–13) e a cobertura cai abaixo do BASE. Leitura (hipótese, não teste): a perda de ranking é fora de política. Ela reordena candidatos que o BASE propunha, enquanto a CE da referência sobe (seção anterior), e o feixe do próprio RK29 deixa de propor a peça certa. Isto não muda o protocolo: o gate é o G2 ponta a ponta no dev.

### Avaliação do dev (2 jobs por vez, 3000 MB cada)

| job | tarefas | tempo | pico do grupo | VmHWM | rc |
|---|---|---|---|---|---|
| dev_alvo parte 0 | 60 | 42 839 s (11,9 h) | 776 MB | 985 MB | 0 |
| dev_alvo parte 1 | 60 | 42 303 s (11,8 h) | 761 MB | 968 MB | 0 |
| retencao parte 0 | 27 | 14 794 s (4,1 h) | 646 MB | 844 MB | 0 |
| retencao parte 1 | 27 | 13 683 s (3,8 h) | 796 MB | 987 MB | 0 |
| analisar --fase dev | — | 32 s | 21 MB | 28 MB | 0 |

O dev levou 15,9 h de parede, dentro da projeção de 16–19 h. A SH4 levou ~11 s por sistema e tarefa em `dev_alvo` e ~7,5–8,3 s na retenção, com 300 execuções reais quando não aceita. O custo por tarefa ficou dominado pela preparação das F4 do oráculo de cobertura (9 geradores). Nenhum job foi morto pelo cgroup (G6). Maior pico de grupo da época: 3 000 MB (RK29-s3, observação O1). Maior pico em avaliação: 987 MB VmHWM.

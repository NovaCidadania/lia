# E26 — orçamento de recursos (registrado antes de gerar dados)

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Há braços de treino (RFT e controle SFT), autorizados pelo usuário.

## Limites

| recurso | limite |
|---|---|
| jobs concorrentes | ≤ 2 |
| RAM por job | ≤ 2 GB (o treino para sozinho se o RSS passar de 2 000 MB) |
| threads torch por job | 2 |
| treino | 2 000 passos fixos por braço e semente (segurança: 60 min) |
| amostragem RFT | k = 64 programas por tarefa (T = 1), verificação em 300 entradas novas; 1 rodada |
| verificador independente (C1) | 3 000 entradas novas por peça |
| prazo por sistema e tarefa | 60 s |
| execuções por sistema e tarefa | 300 (níveis 10/50/100/300), iguais para todos os sistemas |
| candidatos por buraco | F2 ≤ 256 (E22), F4 ≤ 1024 (E24) |
| enumeração C0 | 500 programas ou 20 s |

Nenhum treino roda em paralelo com amostragem, avaliação ou a suíte de testes. A amostragem conta como avaliação.

## Projeção (antes do smoke)

- amostragem: (1 620 + 162) tarefas × ~4,6 s × 3 sementes ≈ 6,8 h de job → ≈ 3,5 h em 2 jobs;
- treino: 6 braços × ~30 min ≈ 1,5 h em 2 jobs;
- dev: 203 tarefas com 7 listas F4 por tarefa (BASE + 3 S + 3 R) ≈ 700 s/tarefa → ≈ 20 h em 2 jobs;
- holdout: 162 tarefas, mesma configuração.

## Medições

Medido nesta máquina; preenchido depois do smoke e antes de avaliar o dev.

| etapa | medido | RSS máx. |
|---|---|---|
| amostragem curriculo (1 620 tarefas, 1 job) | s1 6 530 s, s2 6 481 s, s3 em 2 metades 3 164 + 3 190 s (~4,0 s/tarefa) | 574 MB |
| amostragem cur_val (162 tarefas) | 468–641 s | 536 MB |
| C1 (verificador independente, por semente) | poucos minutos | — |
| treino (2 000 passos, 2 jobs em paralelo) | 1 906–1 970 s por braço; motivo "passos" nos 6 | 1 594 MB |
| smoke (e25 dev_ood já consumido, 2 partes × 2 tarefas, 15 sistemas, 7 listas F4) | 322–398 s/tarefa (média ~354 s); a busca de cada sistema levou 0–11 s, e o resto do tempo foi a construção das listas | 553 MB |

O tempo total foi ≈ 3,0 h de amostragem em 2 jobs e ≈ 1,7 h de treino em 2 jobs.

**Projeção revista do dev:** 203 tarefas (140 dev_comb + 63 retencao) × ~354 s ÷ 2 jobs ≈ 10 h. A projeção anterior era de 20 h com ~700 s/tarefa. Todos os limites foram respeitados: ≤ 2 jobs, RSS < 2 GB e prazo de 60 s por sistema.

**Dev medido:** dev_comb levou 36 603 s e 37 297 s nas 2 partes, com média de ~528 s por tarefa no dev_comb, contra 354 s no smoke. A retencao levou 11 059 s e 10 275 s, com ~339 s por tarefa. No total foram ≈ 13,3 h de parede em 2 jobs, com RSS máximo de 686 MB. O holdout não foi gerado, porque a época para no C5.

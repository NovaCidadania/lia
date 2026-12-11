# E25 — orçamento de recursos (registrado antes de gerar dados)

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Há braços de treino (RFT e controle SFT), autorizados pelo usuário.

## Limites

| recurso | limite |
|---|---|
| jobs concorrentes | ≤ 2 |
| RAM por job | ≤ 2 GB (o treino para sozinho se o RSS passar de 2 000 MB) |
| threads torch por job | 2 |
| treino | 30 min por braço, rodada e semente, tempo fixo |
| amostragem RFT | k = 64 programas por tarefa (T = 1), verificação em 300 entradas novas |
| prazo por sistema e tarefa | 60 s |
| execuções por sistema e tarefa | 300 (níveis 10/50/100/300), iguais para todos os sistemas |
| candidatos por buraco | F2 ≤ 256 (E22), F4 ≤ 1024 (E24); F4n ≤ F4 |
| enumeração C0 | 500 programas ou 20 s |

Nenhum treino roda em paralelo com amostragem, avaliação ou a suíte de testes. A amostragem conta como avaliação.

## Medições

Medido antes de gerar o dev. Os valores de treino e amostragem vêm dos logs; o smoke rodou 2 + 2 tarefas do dev_ood **do E24** (já consumido), em 2 jobs, e não entra em análise nenhuma (arquivos `aval/*.smoke2.json`, filtrados por `analisar`).

| etapa | tempo | RSS máx. |
|---|---|---|
| amostragem RFT (k = 64, 2 sementes em paralelo) | pool 1 500 tarefas: 6 854–7 108 s (≈ 4,6 s/tarefa); pool_val 180: 823–828 s | 674 MB |
| treino R1 (s1/s2) | 30 min, 2 057 / 2 094 passos | 1 714 / 1 709 MB |
| treino S1 | 30 min, 2 039 / 2 063 passos | 1 507 / 1 403 MB |
| treino R2 | 30 min, 1 893 / 1 923 passos | 1 519 / 1 475 MB |
| treino S2 | 30 min, 1 866 / 1 940 passos | 1 276 / 1 511 MB |
| smoke de avaliação (19 sistemas por tarefa) | 534–697 s por tarefa: cobertura 57–74 s, preparo F4/F4n para 6 geradores 293–419 s, buscas SH4/SH4n 9–19 s cada, A0 8–14 s; nenhum prazo de 60 s estourado | 706 / 743 MB |

Projeção do dev (90 in + 135 ood = 225 tarefas, 2 jobs): ≈ 225 × 610 s / 2 ≈ 19 h. O custo é dominado pelo preparo das listas F4 (6 geradores × sementes), não pelas buscas; nada no protocolo muda por causa disso. Todos os jobs ficaram abaixo de 2 GB (pico 1 714 MB no treino R1).

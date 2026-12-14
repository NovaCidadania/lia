# E27 — medições de recursos e de execução

O orçamento registrado (`E27_resource_budget.md`) é imutável. Este arquivo guarda o que foi medido.

## Notas sobre o orçamento registrado

- A projeção do dev no orçamento diz "222 tarefas (72 + 60 + 90)". O tamanho registrado no `E27.md` §1, fixado antes de gerar qualquer dado, é **226** (dev_alvo 76: FA-B tem 2 tarefas em cada um dos 20 pares célula × variante). Os limites não mudam.

## Medições

| etapa | medido | RSS máx. |
|---|---|---|
| smoke do C1 (1 tarefa, 3 buscas S com continuação) | 206 s | 507 MB |
| C1 parte 0 (48 tarefas × 3 sementes, continuação até 8 aceitos) | 10 424 s (217 s/tarefa) | 633 MB |
| C1 parte 1 (47 tarefas × 3 sementes) | 10 541 s (224 s/tarefa) | 659 MB |
| dados_cur (curriculo 2 270, cur_ctl 2 376, cur_val 108) | 1 476 s | 266 MB |
| C0 | 9 s | 457 MB |
| treino SFT27-s1 (2 000 passos, em paralelo com Sctl-s1) | 2 139 s | **2 527 MB** (D1) |
| treino Sctl-s1 | 2 089 s | **2 532 MB** (D1) |
| treino SFT27-s2 | 2 486 s | **2 522 MB** (D1) |
| treino Sctl-s2 | 2 444 s | **2 527 MB** (D1) |
| treino SFT27-s3 (monitor externo a cada 5 s) | 2 313 s | **2 671 MB** (D1) |
| treino Sctl-s3 | 2 265 s | **2 658 MB** (D1) |
| swap durante o s3 | máx. 27 722 páginas/s em 1 amostra; 12 de 456 amostras > 1 000; sem thrashing sustentado | — |
| dados_dev (76 + 60 + 90) | 96 s | 449 MB |
| smoke da avaliação (2 tarefas do dev_comb do E26, 9 listas F4) | 1 320 s (792 / 514 s por tarefa; prep. F4 620 / 392 s) | 650 MB |
| avaliação dev_alvo parte 0 / parte 1 (38 + 38 tarefas, 9 listas F4) | 30 303 / 30 230 s | 974 / 861 MB |
| avaliação dev_ood parte 0 / parte 1 (30 + 30, 6 listas F4) | 11 218 / 11 482 s | 683 / 696 MB |
| avaliação retencao parte 0 / parte 1 (45 + 45, 6 listas F4) | 14 338 / 13 962 s | 762 / 693 MB |
| dados_teste (60 + 72) | 28 s | 446 MB |
| avaliação teste_alvo parte 0 / parte 1 (30 + 30, 6 listas F4) | 18 117 / 17 901 s | 755 / 734 MB |
| avaliação teste_in parte 0 / parte 1 (36 + 36, 6 listas F4) | 11 368 / 11 612 s | 691 / 739 MB |

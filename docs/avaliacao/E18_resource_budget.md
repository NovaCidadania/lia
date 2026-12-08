# E18: orçamento de recursos (pré-registrado antes de gerar dados ou treinar)

**Máquina:** Intel i7-4702MQ com 4 núcleos físicos e 8 threads, 15,5 GB de RAM, sem GPU, torch só para CPU.

| recurso | limite | como é garantido |
|---|---|---|
| jobs concorrentes | treino: **1, sozinho**. Avaliação: **≤ 2 jobs × 2 threads** (4 = núcleos físicos). Trilha B: 1 job | o driver `e18/piloto/rodar.py` serializa os treinos e só depois abre a fila de avaliações com 2 vagas |
| memória por job | **≤ 2 GB** | o treino aborta se o RSS passar de 2 000 MB; as avaliações registram `rss_max_mb` |
| oráculo (subprocesso) | RLIMIT_AS de 1 GB, 1 s por chamada, 60 s por lote, grupo de processos morto ao fim | `e16_runtime.rodar` e `e17_oraculo` |
| testes da trilha B (subprocesso) | RLIMIT_AS de 512 MB, 10 s de CPU, 30 s de parede | `e18_orquestrador.rodar_teste` |
| tempo por tarefa | **≤ 60 s** e ≤ 10 execuções. A enumeração ×50, só como referência, tem 500 execuções e 600 s | `e18_cli.episodio` |
| suítes de teste do projeto | **nunca em paralelo** com treino ou avaliação | ordem manual: testes antes de gerar dados e depois de todas as avaliações |
| treino | 40 min por semente, 2 sementes **em sequência** | `e18_cli treinar --minutos 40` |
| validade do treino | passos ≥ 0,8 × (passos/s medidos sozinho com os dados reais) × 2 400 s | `vazao.json` e mínimo registrado em E18.md §9.2 **antes** do treino. Abaixo disso, inconclusivo |

O E16 perdeu a validade por contenção de CPU. Por isso, nenhuma geração de dados, avaliação, suíte ou trilha B roda enquanto houver treino.

# E19 — orçamento de recursos (registrado antes dos dados)

Máquina: 4 núcleos, 15 GB de RAM, torch só com CPU.

| item | limite |
|---|---|
| memória por job | ≤ 2 GB de RSS (alvo ≤ 1 GB) |
| jobs simultâneos | ≤ 2, com ≤ 2 threads cada |
| tempo por tarefa | ≤ 60 s, para geração do pool + rótulo + pontuação de um pontuador |
| treino | **nenhum** na etapa 1 |
| suítes de teste | só com nada mais rodando |
| etapa 1 inteira | geração de pools (1 job) + 23 pontuações (≤ 2 jobs) + análise; previsão < 2 h |

**Custo contabilizado por pontuador:** segundos por tarefa, incluindo a inferência do modelo, e RSS máximo. A geração e o rótulo do pool são um custo comum, registrado no manifesto dos pools.

# E22 — orçamento de recursos (registrado antes dos dados)

Máquina: 4 núcleos, 15 GB de RAM, torch só com CPU, sem GPU. Sem treino nesta época: só avaliação de checkpoints congelados.

| item | limite / plano |
|---|---|
| memória por job | ≤ 2 GB de RSS. Smoke (6 tarefas consumidas do E21, 2 jobs simultâneos): 0,53–0,54 GB |
| jobs simultâneos | ≤ 2, com ≤ 2 threads cada |
| prazo por sistema e tarefa | **60 s**, aplicado no executor (inclui materializar o fluxo dos esboços que o sistema visita); estouro é registrado (`prazo_estourado`) e conta como falha do sistema |
| tempo por tarefa (todos os sistemas) | smoke com a grade de desenvolvimento: 32–43 s por tarefa (média ~37 s, 6 tarefas). No teste, só as variantes congeladas: menos que isso. Média e máximo reportados |
| orçamento de execuções | T = 300 execuções de programa completo nos visíveis por sistema e tarefa (sondagens incluídas); pontos de curva em 10, 50, 100 |
| avaliação dev | dev_in 135 + dev_ood 144 tarefas ≈ 279 × ~40 s ≈ 3,1 h de CPU; 2 jobs → ~1,6 h |
| avaliação teste | teste_in 135 + teste_ood 180 ≈ 315 tarefas; 2 jobs → ~1–1,5 h |
| suítes de teste | só com a máquina ociosa |
| encerramento | SIGTERM tratado (`e16_runtime.instalar_sigterm`) na avaliação; conferir que não sobram órfãos |

**Custos registrados por tarefa:** segundos por sistema, por cobertura e por diagnóstico; execuções até o aceite; esboços materializados; RSS máximo por job.

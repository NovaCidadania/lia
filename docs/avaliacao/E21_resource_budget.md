# E21 — orçamento de recursos (registrado antes dos dados)

Máquina: 4 núcleos, 15 GB de RAM, torch só com CPU, sem GPU.

| item | limite / plano |
|---|---|
| memória por job | ≤ 2 GB de RSS. Smoke: preparação 0,43 GB; treino da EXPR-net com lote de 6 tarefas 0,83 GB (lote 8 chegou a 1,5 GB e foi descartado); avaliação com todos os pontuadores carregados 0,54 GB |
| jobs simultâneos | ≤ 2, com ≤ 2 threads cada |
| tempo por tarefa (avaliação) | ≤ 60 s no total. Smoke na validação, com os 5 λ do CONT: 25–50 s (C0 ≤ 20 s incluído). No teste, com um λ só, menos que isso. O máximo é reportado |
| preparação dos buracos de treino | ~0,25 s por tarefa. Três conjuntos (e18 6000; e18_lac e div_lac a partir de 4300 tarefas-base, com gêmeos), em ≤ 2 partes simultâneas |
| treinos | DIV-P (2 sementes, protocolo do E20) e 6 EXPR-net (3 conjuntos × 2 sementes), ~42 min cada; ≤ 2 treinos simultâneos, **nunca com avaliação nem suíte de testes rodando** |
| suítes de teste | só com a máquina ociosa |
| encerramento | SIGTERM tratado (`e16_runtime.instalar_sigterm`) na preparação e na avaliação; verificar que não sobram órfãos antes de gerar os conjuntos completos |

**Custos registrados por tarefa:** segundos (modelos, componentes, C0, total), sondagens (execuções de programas parciais para o traço), execuções de programas completos, RSS máximo por job.

# E20 — orçamento de recursos (registrado antes dos dados)

Máquina: 4 núcleos, 15 GB de RAM, torch só com CPU, sem GPU.

| item | limite |
|---|---|
| memória por job | ≤ 2 GB de RSS. O smoke deu 1,38 GB com os 2 checkpoints do E18, os 2 pontuadores de peça e o NB carregados |
| jobs simultâneos | ≤ 2, com ≤ 2 threads cada |
| tempo por tarefa | ≤ 60 s no total. Smoke: fluxo ~3,3 s + LM ~4,3 s + rótulos < 1 s + C0 ≤ 20 s |
| treino do pontuador por peça | 6 épocas fixas por semente (sem seleção), s1 e s2 **em sequência e sozinhos**, sem nada mais rodando |
| suítes de teste | só com a máquina ociosa |
| encerramento | SIGTERM tratado (`e16_runtime.instalar_sigterm`); verificar que não sobram órfãos |

**Custos registrados por tarefa:** segundos do fluxo, da inferência do LM, da pontuação, dos rótulos e do C0; execuções; RSS máximo por job.

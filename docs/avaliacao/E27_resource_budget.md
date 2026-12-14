# E27 — orçamento de recursos (registrado antes de gerar dados; imutável)

Este arquivo não muda depois do registro. As medições ficam em `E27_medicoes.md`.

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU.

## Limites

| recurso | limite |
|---|---|
| jobs concorrentes | ≤ 2 |
| RAM por job | ≤ 2 GB (o treino para sozinho se o RSS passar de 2 000 MB) |
| threads torch por job | 2 |
| treino | 2 000 passos fixos por braço e semente (segurança: 60 min); 6 treinos (SFT27 e S-ctl × 3 sementes) |
| prazo por sistema e tarefa | 60 s (inclui a continuação da busca depois do 1º aceite) |
| execuções por sistema e tarefa | 300 nos visíveis (níveis 10/50/100/300), iguais para todos os sistemas |
| checagem V | ≤ 8 aceitos × 64 entradas sem rótulo por sistema e tarefa (contadas à parte) |
| candidatos por buraco | F2 ≤ 256 (E22), F4 ≤ 1024 (E24) |

Nenhum treino roda em paralelo com amostragem, avaliação ou a suíte de testes. Sem RFT, não há amostragem nesta época.

## Projeção (antes do smoke)

- C1 (calibração do V no dev do E26): 95 tarefas × ~3 buscas S com continuação ≈ 3–4 h em 2 jobs;
- treino: 6 treinos × ~32 min ≈ 1,7 h em 2 jobs;
- dev: 222 tarefas (72 + 60 + 90) com 9 listas F4 no dev_alvo (3 BASE, 3 SFT27, 3 S-ctl) e 6 nas demais, a ~450–600 s por tarefa ≈ 15–18 h em 2 jobs;
- holdout: 132 tarefas, mesma configuração sem S-ctl.

---

## Adendo: desvio D1, registrado durante os treinos com decisão do usuário (o texto acima não foi alterado)

O limite "≤ 2 GB por job" foi furado nos treinos. O pico real de RSS, medido por `ru_maxrss` do processo e por VmHWM, foi de 2 522 a 2 532 MB em SFT27 e Sctl, nas sementes s1 e s2. O RSS de regime ficou em 1 400–1 600 MB.

**Causa.** A trava do `e26_treino` ("para se o RSS passar de 2 000 MB") só lê o RSS a cada 250 passos e não vê o pico transitório. O código é o mesmo do E26, então o E26 provavelmente também passou de 2 GB sem registro.

**Efeito nos resultados.** Os pesos não dependem da memória, e os resultados do E26 e do E27 continuam válidos.

**Decisão do usuário.** Aceitar o desvio e rodar o s3 com o mesmo código e 2 jobs.

**Instrumentação daqui em diante.**
- Um monitor externo lê VmRSS e VmHWM de cada job e o swap in/out (vmstat) a cada 5 s.
- Swap acima de 5 000 páginas/s por 1 min conta como thrashing. Nesse caso, um job é parado e os treinos passam a rodar em sequência.
- A trava interna não passou a checar a cada passo. Com o pico estrutural de ~2,5 GB, ela abortaria o s3 e quebraria a paridade com s1/s2 e com o BASE.

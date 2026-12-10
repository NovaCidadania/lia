# E24 — orçamento de recursos (registrado antes do dev)

Máquina: CPU com 4 núcleos, 15 GB de RAM, torch só CPU. Há um braço de treino (continuação do gerador E18), autorizado pelo usuário.

## Limites

| recurso | limite |
|---|---|
| jobs concorrentes | ≤ 2 (treino s1 ∥ treino s2; depois avaliação parte 0 ∥ parte 1) |
| RAM por job | ≤ 2 GB (o treino para sozinho se o RSS passar de 2 000 MB) |
| threads torch por job | 2 |
| treino | 30 min por semente, tempo fixo |
| prazo por sistema e tarefa | 60 s (as amostras do SC e o feixe do BG ficam dentro; F4 dos esboços visitados é custo comum medido à parte) |
| execuções por sistema e tarefa | 300 (níveis 10/50/100/300) |
| candidatos por buraco | F2 ≤ 256 (E22), F4 ≤ 1024 |
| feixe por buraco (F2) | W = 64 (E22) |
| feixe de programa (BG) | W = 128 por esboço, 3 esboços |
| reranker (RR) | 900 programas |
| self-consistency (SC) | 64 amostras por esboço |
| enumeração C0 | 500 programas ou 20 s |

Nenhum treino roda em paralelo com avaliação ou com a suíte de testes.

## Medições

Medido antes do dev.

- **Treino** (2 jobs em paralelo, 2 threads cada): s1 fez 1835 passos e s2 fez 1843 em 30 min. O RSS ficou abaixo de 2 000 MB, porque o treino não parou pela memória.
- **Smoke** com 4 tarefas consumidas do dev_ood do E23 (`acum+guarda+pre_var@guarda_composta`), em 2 jobs de 2 tarefas:
  - tempo por tarefa: 217 s, 307 s, 226 s e 232 s (média ≈ 245 s);
  - RSS máximo: 865 MB e 758 MB;
  - custo comum medido à parte: F4 dos esboços visitados 70–123 s, cobertura 26–35 s;
  - tempo por sistema: o maior foi 16,7 s (A0-s1); todos usaram as 300 execuções e ficaram abaixo do prazo de 60 s.
- **Estimativa do dev**: 90 + 135 = 225 tarefas × ≈ 245 s ÷ 2 jobs ≈ 7,7 h. Cabe no orçamento, então nenhum parâmetro foi alterado.

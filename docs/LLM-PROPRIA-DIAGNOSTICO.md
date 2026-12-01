# LLM própria da Lia — diagnóstico técnico e plano de P&D (2026-11-26)

Objetivo (do usuário): uma LLM própria que programe **com precisão** (entender pedido e código, localizar, planejar, escrever/alterar, multi-função →
multi-arquivo, autocorrigir, validar por testes), preferindo **poucas tarefas certas** a muitas erradas. Restrições: nada de Llama/Qwen/pesos de terceiros/APIs
de LLM; hardware i7-4702MQ (4 núcleos/8 threads, AVX2), 16 GB RAM, 32 GB swap, GT 750M (sem CUDA útil → tudo em CPU); sem commit/push; os cinco repositórios
de teste **intactos** até haver evidência em tarefas inéditas. Baseline preservado: `~/.lia/modelo-proprio/BASELINE-run3-melhor.pt` (somente leitura, sha256
`3f364b07…da0b0984609da0e`; também em `rep-run3/melhor.pt`).

## 1. O que existe hoje e o que as medições dizem

| | V1 (gerador byte a byte) | V2 (localizador por bytes) |
|---|---|---|
| Saída | linha `procurar→substituir` em bytes | índice de uma troca atômica já enumerada por regra |
| Resultado | 0 % ocultos, 11 % das edições aplicam | 36,7 % ocultos, 18 falsos "concluído" (teste, 900) |
| Falha | memorizou 24 famílias; copiar texto exato é frágil | dev **pior que o acaso** (ver abaixo) |

**Dado novo desta auditoria** (`rep-s4`, perda do acaso = média de ln nº de candidatas): treino 2,86; dev 2,03; teste 2,29. No run4 (bytes, +600 famílias de
expressão) a perda de treino ficou em **2,65 (≈ acaso 2,86)** e a de dev em **2,49 → 2,73 → 3,15 (acima do acaso 2,03)**. Ou seja: **o modelo não aprendeu
nem o treino** e ainda ficou *mais confiante e mais errado* que um sorteio uniforme no dev. O diagnóstico "memorização por falta de diversidade" estava
incompleto: o gargalo é **otimização/representação**, não só dados. (O run3 do passo 250, que gerou os 36,7 %, é um modelo que aprendeu só vieses
simples — p.ex. "um `<` numa comparação com constante costuma ser o defeito" — e funciona nas famílias onde esse viés vale.)

### Gargalos fundamentais (hipóteses → como cada uma será testada)
1. **Representação por bytes**: 298 bytes/exemplo viram 298 posições; a rede gasta camadas aprendendo a ler `"valores"`, números e indentação antes de poder
   relacionar pedido e código. Custo: ~3 s/passo (lote 16). **E1** testa BPE próprio com byte fallback (≈ 2–3× menos posições, atenção ≈ 5–8× mais barata).
2. **Objetivo/cabeça**: o localizador só escolhe entre candidatas que a **regra** enumera; não escreve código, não planeja, não sabe abster-se. Serve ao nível 1
   da escada abaixo, **não** ao objetivo final. Para os níveis 2+ é preciso gerar código (decodificador) com cópia do contexto.
3. **Escala de dados/compute**: ~1 M parâmetros e ~10⁴ exemplos × poucos mil passos em CPU. Para linguagem+código real isso é duas a três ordens de grandeza
   abaixo do que modelos de código pequenos usam; **não dá para prometer** programação geral neste hardware. Dá para uma capacidade estreita e verificada.
4. **Verificação fraca no runtime**: 3 testes visíveis deixam passar edições erradas (falsos "concluído"). Isso é do runtime/protocolo, e é resolvido com
   testes mais fortes e **abstenção**, não com a rede.

### O Transformer atual é apropriado?
Transformer é apropriado; a **instância atual** (codificador de bytes + cabeça de escolha) só é apropriada para o nível 1. Para gerar edições precisaremos de
um decodificador (ou codificador-decodificador) sobre vocabulário de código com mecanismo de cópia (ponteiro) — e isso só vale a pena depois que E1 mostrar
que a representação permite *aprender* (treino abaixo do acaso e dev melhor que o acaso). Não vou aumentar parâmetros/camadas sem esse sinal.

## 2. Escada de capacidades (cada nível com dados e avaliação próprios; só avança se o holdout do nível anterior passar)

| Nível | Tarefa | Dados | Critério para avançar (holdout de famílias inéditas, teste cego novo) |
|---|---|---|---|
| 1 | corrigir operador/constante/expressão (1 troca) | `repair_dados` (+ famílias novas) | ocultos ≥ 70 %, **falsos "concluído" = 0**, > aleatório e > B0 |
| 2 | corrigir função completa (edição de 1–3 linhas) | defeitos compostos, trocas de variável, off-by-one em laço | idem |
| 3 | criar função a partir de especificação | especificação + testes ocultos; saída = função | pass@1 em testes ocultos |
| 4 | modificar funcionalidade existente | (código, pedido de mudança, código esperado) | testes ocultos + testes antigos continuam passando |
| 5 | vários trechos/funções | edições múltiplas ordenadas | idem + nenhuma regressão |
| 6 | vários arquivos | repositórios sintéticos pequenos com testes | idem |
| 7 | repositórios desconhecidos | **os cinco repositórios** (le, mk, ws, sf, sweduc) | só após 1–6 com evidência |

**Abstenção** (reconhecer que não sabe): saída "NÃO SEI" treinada com exemplos sem solução no escopo, e regra de runtime que só deixa o modelo concluir quando a
suíte **forte** passa; métrica obrigatória: *falsos "concluído"* e *taxa de abstenção correta*. Critério de avanço sempre exige falsos "concluído" = 0.

## 3. Regras de avaliação (herdadas e reforçadas)
Particionar por família/estrutura; hashes e sementes por partição; o **teste atual (14/18 famílias já vistas) está "queimado"**: o próximo teste cego precisa de
famílias novas escritas antes de treinar; decisões só por dev; reportar sempre treino, dev e teste, tempo, memória, tamanho do checkpoint; checkpoint e
resultados de cada experimento preservados em `~/.lia/modelo-proprio/`.

## 4. Experimentos
- **E0 (baseline, preservado)**: run3 `melhor.pt`, bytes, 1 253 889 parâmetros.
- **E1 (em execução)**: mesma tarefa, mesmos dados (`rep-s4`), mesmo modelo/hiperparâmetros, **só muda a representação**: BPE próprio (treinado no corpus de
  treino) com byte fallback, contexto 320 em vez de 640. Pergunta: com tokens de código o treino cai abaixo do acaso e o dev passa do acaso?

## 5. Resultado do E1 (decisão só por DEV; teste não tocado nesta etapa)

Mudança única: bytes → BPE próprio (1500 merges pedidos; treinado só no corpus de treino; 256 bytes de base = byte fallback), contexto 640 → 320.
Mesmos dados (`rep-s4`), mesma arquitetura (d=128, 5 camadas, 4 cabeças), mesma semente. Custo: **~0,62 s/passo contra ~1,7 s/passo** (≈ 2,7× mais rápido), pico 1,5 GB.
Também corrigi o treinador: antes ele promovia o checkpoint de menor *perda* de dev (que engana: a rede fica confiante nos erros) e sobrescrevia o estado
final; agora seleciona por **acurácia de dev**, mantém `ultimo.pt` (estado real) e `melhor.pt` (melhor dev) separados. Os testes cobrem BPE, offsets, round-trip e checkpoint.

Avaliação em **dev** (8 famílias inéditas, n=400; `~/.lia/modelo-proprio/dev-rep-e1b-bpe-melhor.pt.json`, `dev-BASELINE-run3-melhor.pt.json`), top-1 do runtime:

| Condição | ocultos aprovados | top-1 exato | recall@3 | falsos "concluído" |
|---|---|---|---|---|
| Aleatório (BPE) | 33,8 % | 28,5 % | 53,0 % | 0 |
| **E1b treinado (BPE, passo 4000)** | **49,8 %** | **47,2 %** | **70,2 %** | 0 |
| B0 (ordem de fonte) | 36,2 % | 36,2 % | 53,2 % | 0 |
| Baseline E0 (run3, bytes, passo 250) | 17,5 % | 14,8 % | 56,2 % | 0 |

E1b − aleatório = +16,0 pp (IC95 [10,8; 21,3]); E1b − B0 = +13,5 pp (IC95 [7,8; 19,0]); E1b − E0 = **+32 pp** no mesmo dev. Curva de dev (acurácia) do E1b: 26 → 24 → 34 → 38 → 34 → 35 → 40 → 42 → 37 → 40 → … → 47 % no passo 4000;
a execução anterior com a mesma configuração chegou a 46,5 % no passo 2500, mas oscilou ±10 pp entre pontos e execuções (dev pequeno: 8 famílias).

Leituras e cuidados:
- **A representação importa**: é o único fator mudado e a acurácia de dev quase dobrou; o treino agora cai abaixo do acaso (1,35 contra 2,86).
- **O E0 do "36,7 %" era sorte de partição**: no dev ele fica *abaixo* do B0 e sem diferença do aleatório. O número de teste daquele modelo não deve ser lido como capacidade.
- **Ainda longe do objetivo**: 50 % de ocultos no nível 1 (uma troca de token) com a suíte visível; precisamos de ≥ 70 % só para avançar de nível. A perda de dev (4,3) é pior que o acaso: o modelo é confiante e errado, e portanto **não pode decidir sozinho "concluído"** nem "não sei" por probabilidade — a abstenção precisa de calibração (próximo passo).
- Nada foi avaliado no teste; o teste atual está queimado e será substituído por um teste cego novo antes de qualquer afirmação de generalização.

## 6. Próximos experimentos (ordem)
(Revisado em 2026-11-28 depois do E2, ver §7–§9.) A prioridade passou a ser GERAÇÃO de código (E4), não localizar tokens.
1. ~~E2 – calibração/abstenção~~ — feito (§7).
2. E3 (variedade estrutural do localizador) — **absorvido pelo E4**: o E2 mostrou que o localizador não generaliza para famílias novas; investir mais nele não leva ao objetivo.
3. **E4 – gerador de funções (nível 2)** — proposta em §8, custo em §9. Aguarda avaliação do usuário antes de treinar.

## 7. E2 — calibração e abstenção (2026-11-28)

**Calibrar não é aprender a programar.** O E2 não altera o que o modelo sabe; mede se a confiança dele serve para decidir quando NÃO responder. Os números de capacidade abaixo (quanto o modelo acerta) são os mesmos com ou sem calibração.

### Protocolo (registrado antes de olhar o teste cego)
- **Dados novos** (`lia_neural/familias5.py`, gerados por `reparo-dados-e2`, semente 1, `hash_conjunto 325830fc…`): 8 famílias de **calibração** e 12 de **teste cego** com regras de negócio (frete, aprovação, faixas de imposto, desconto por quantidade, troco, pontuação, validação de tamanho…), escritas antes de qualquer treino/ajuste do E2. Disjuntas por id entre si e do E1; checagem automática de **equivalência semântica** (mesmo comportamento em 30 entradas sorteadas) contra todas as 845 famílias do E1: nenhum par. A família `dias_no_mes` não gerou exemplos (domínio de entrada com só 13 valores < 15 testes exigidos) — o cego tem **11 famílias**; não foi corrigido depois de ver resultados.
- **Fora do escopo** (~30 % de cal e cego): defeito que nenhuma troca atômica conserta (duas trocas, ou variável errada), verificado contra o oráculo. Resposta correta = abster-se.
- O gerador agora barra mutantes com crescimento explosivo (`total *= total` derrubou a máquina na 1ª tentativa); regerar o dataset `rep-s4` deu hashes idênticos.
- **Tudo que se ajusta usa só `cal`**: temperatura (NLL do alvo), combinador logístico (escolhido por leave-one-family-out), pontuador (menor AURC), decisão e limiar. Limiar = maior cobertura com **limite inferior de Wilson 95 % da precisão ≥ 95 %** e ≥ 20 aceitas; se não existir, o sistema **se abstém sempre** (não se força o resultado). `cego` só é medido.
- Acerto = testes ocultos aprovados. Decisões: `topo1` (só o modelo), `topo1+vis` (e a suíte visível passa), `laço+vis` (1ª das 5 melhores que passa a visível).
- Modelos: B0 (ordem de fonte), pesos aleatórios (mesma config do E1b), run3 (baseline bytes), E1b, e **E2b** = E1b + classe "nenhuma troca resolve" treinada com 3000 exemplos fora do escopo (`rep-e2b-nulo/melhor.pt`, passo 3250, sha `0303bc8e…`, 1 421 570 parâmetros, ~41 min). Checkpoints run3 (`3f364b07…`) e E1b (`a7a33b1e…`) conferidos intactos.
- Relatório completo: `~/.lia/modelo-proprio/e2/calib-e1/relatorio.json` (+ `coleta-*.json` com logits e julgamentos por exemplo). Gráfico: `docs/e2-risco-cobertura.svg`.

### Capacidade (antes de qualquer abstenção), dentro do escopo, testes ocultos aprovados no top-1

| | dev E1 (8 fam.) | cal (8 fam. novas) | **cego (11 fam. novas)** |
|---|---|---|---|
| B0 ordem de fonte | 36,2 % | 9,2 % | 7,3 % |
| pesos aleatórios | 33,8 % | 13,6 % | 13,6 % |
| run3 (baseline bytes) | 17,5 % | 21,8 % | 9,3 % |
| **E1b** | 49,8 % | 35,6 % | **18,4 %** |
| E2b (classe nula) | — | 32,9 % | 13,7 % |

**Este é o achado principal do E2:** o ganho do E1 não generaliza. Do dev para famílias de regras de negócio novas, o E1b cai de 49,8 % para 18,4 %, só +4,8 pp sobre pesos aleatórios. O localizador aprendeu padrões próximos das famílias de treino, não a relação pedido→comportamento.

### Calibração
- Temperatura (E1b): T = 6,25; NLL do alvo na cal 3,98 → 2,22. ECE da probabilidade do topo-1 (sem testes): cal 0,29 → 0,06, cego 0,51 → 0,12. O combinador logístico fica com ECE 0,04–0,05 na cal e 0,11–0,13 no cego.
- Ou seja: **as probabilidades podem ser calibradas** (o modelo passa a dizer "18 %" quando acerta ~18 %), **mas não discriminam**: AURC no cego 0,81–0,87 para `topo1`, quase igual aos pesos aleatórios (0,82–0,85). Nas 2 % de tarefas em que o E1b está mais confiante sem rodar testes, acerta 27 %; os pesos aleatórios, 35 %.

### Risco × cobertura e a meta de 95 %
- **Nenhum modelo e nenhuma decisão atinge a meta com garantia estatística na calibração** → a política pré-registrada é abster-se sempre: **cobertura 0 %, precisão indefinida, 0 tarefas resolvidas**. Esse é o resultado honesto.
- Descritivo (limiar por estimativa pontual ≥ 95 % na cal, sem garantia): o E1b com `laço+vis` e pontuação por margem aceita 20 de 1000 tarefas cegas (2 %) com 19 corretas (95 %); com p(T=1), 125 aceitas a 86,4 %. Amostra pequena demais para afirmar 95 %.
- Sem abstenção, no cego (1000 tarefas, 287 fora do escopo):

| decisão | modelo | aceitas | precisão | **falsos "concluído"** | resolvidas (de todas) | fora do escopo aceitas |
|---|---|---|---|---|---|---|
| `laço+vis` | B0 | 401 | 74,3 % | 103 | 29,8 % | 24 |
| `laço+vis` | aleatório | 352 | 75,0 % | 88 | 26,4 % | 19 |
| `laço+vis` | run3 | 423 | 80,1 % | 84 | 33,9 % | 19 |
| `laço+vis` | **E1b** | 416 | 81,5 % | **77** | 33,9 % | 16 |
| `laço+vis` | E2b | 390 | 74,9 % | 98 | 29,2 % | 19 |
| `topo1+vis` | E1b | 164 | 79,9 % | 33 | 13,1 % | 6 |
| `topo1` | E1b | 1000 | 13,1 % | — | 13,1 % | 287 |

- **Quem dá a precisão é a suíte visível, não o modelo**: com ela, pesos aleatórios chegam a 75–80 % e B0 a 74–84 %. E **3 testes visíveis não bastam**: entre 16 % e 26 % das aceitas são falsos "concluído" (conforme modelo e decisão). A regra atual do runtime ("visível passou ⇒ concluído") é fraca demais para a exigência de zero falso "concluído".
- Classe nula (E2b): detecta fora do escopo com AUROC 0,63 (fraco); escolhe "não sei" em 32 % dos fora do escopo e em 11 % dos solucionáveis, e piorou a capacidade no cego (18,4 → 13,7 %). **Não adotada.**

### Por família (cego, dentro do escopo, top-1 testes ocultos; última coluna = E1b `laço+vis` sem abstenção)

| família | B0 | aleatório | E1b | E2b | E1b laço+vis: corretas/aceitas |
|---|---|---|---|---|---|
| acima_da_media | 10 % | 19 % | 23 % | 38 % | 59/60 (98 %) |
| conta_ab | 3 % | 28 % | 16 % | 12 % | 17/23 (74 %) |
| desconto_por_quantidade | 0 % | 8 % | 5 % | 0 % | 14/16 (88 %) |
| imposto_faixas | 9 % | 0 % | 0 % | 0 % | 2/6 (33 %) |
| maior_sequencia | 0 % | 6 % | 38 % | 26 % | 34/36 (94 %) |
| mesma_paridade | 9 % | 18 % | 39 % | 31 % | 56/69 (81 %) |
| pontuacao_jogo | 0 % | 15 % | 3 % | 5 % | 33/37 (89 %) |
| repetidos_vizinhos | 0 % | 27 % | 27 % | 9 % | 29/40 (72 %) |
| tamanho_valido | 0 % | 9 % | 2 % | 2 % | 17/36 (47 %) |
| tem_duplicado | 34 % | 22 % | 33 % | 14 % | 47/57 (82 %) |
| troco_moedas | 6 % | 3 % | 12 % | 6 % | 31/36 (86 %) |

Regras de negócio com faixas e porcentagens (`imposto_faixas`, `desconto_por_quantidade`, `tamanho_valido`) ficam em 0–5 %: exatamente o tipo de raciocínio que queremos.

### Conclusões do E2
1. A abstenção está implementada e medida (temperatura, logística, Wilson, política que prefere não responder). Com o modelo atual ela **corretamente se recusa a declarar qualquer coisa** — não há confiança que mereça 95 %.
2. A confiança do localizador não separa acerto de erro em famílias novas; calibração não resolve falta de capacidade.
3. A segurança real veio da execução de testes. No E4 isso vira regra de projeto: geração → verificação por execução → só então qualquer afirmação, e o runtime deve relatar "passou em N testes visíveis", não "resolvido", enquanto a evidência for fraca.
4. Continuar refinando um classificador de trocas atômicas não leva a "programar". Próximo passo: gerador (§8).

## 8. Proposta para o E4 — gerador de funções (nível 2)

### Objetivo e tarefa
Entrada: pedido em português + código existente (vazio ou só a assinatura, para função nova). Saída: **a função completa** como sequência de tokens gerada pela rede. Nada de catálogo de transformações: a rede escreve o código, token por token.

### Decisões e justificativa
1. **Decoder autorregressivo (prefix-LM, decoder-only)** em vez de encoder-decoder: um único bloco de Transformer; atenção bidirecional no prefixo (pedido+código) e causal na saída. Mesma capacidade por parâmetro, código e cache mais simples, e o mesmo formato serve para multiarquivo depois (contexto concatenado). Encoder-decoder fica como ablação se a cópia de longa distância falhar.
2. **Mecanismo de cópia (pointer-generator)**: p(token) = g·p_vocab + (1−g)·Σ atenção sobre posições do prefixo com aquele token. Em modificação, 70–95 % da saída é cópia do código de entrada (nomes, assinatura, linhas que não mudam). Modelos pequenos treinados do zero aprendem a copiar devagar; um ponteiro explícito torna nomes nunca vistos copiáveis e preserva interfaces por construção. Ablação obrigatória: com e sem cópia.
3. **Saída = função inteira normalizada** (`ast.unparse` no alvo de treino): forma canônica reduz variância do alvo. Diffs/edit-scripts são mais curtos, mas não servem para função nova; ficam para o nível multi-trecho.
4. **Tokenizador**: BPE próprio de ~4096 com byte fallback (o E1 mostrou o ganho), pré-tokenizador neutro de linguagem (identificadores, números, operadores compostos, indentação como unidade), tokens especiais `<pedido> <codigo> <saida> <fim> <nao_sei> <lang:py>`. A tag de linguagem e o pré-tokenizador sem regra específica de Python permitem acrescentar JS/TS/C#/PHP retreinando o BPE no corpus maior.
5. **Abstenção nativa**: o alvo pode ser `<nao_sei>` (pedido contraditório, fora de alcance). Em inferência: amostrar N (8) candidatos + guloso; filtros determinísticos (sintaxe, assinatura preservada, testes visíveis); se nenhum passa, abster; confiança calibrada na partição `cal` como no E2.
6. **Dados (todos com verificação por execução)**: gerador de programas a partir de uma gramática de regras de negócio (limiares, faixas, descontos, validações com `raise ValueError`, laços com acumulador, retorno antecipado, texto, dicionários). Do mesmo AST saem o código, a descrição em português e os testes. Tarefas: (a) especificação → função; (b) reparo (defeitos no AST, inclusive multi-token e variável errada); (c) **modificação**: P → P′ com pedido derivado da diferença ("o desconto passa a valer a partir de 20 unidades"), testes do comportamento novo **e testes de regressão** onde P e P′ devem concordar; (d) `<nao_sei>`.
7. **Contra "reprodução de padrões sintéticos"**: holdout ESTRUTURAL (combinações da gramática nunca vistas no treino) + **conjunto cego escrito à mão antes do treino** (≥ 40 tarefas de regra de negócio com testes, no estilo de §7) — esta é a métrica principal. As partições cal/cego do E2 continuam proibidas para treino.
8. **Pré-treino**: com só dados sintéticos, um modelo de 6–16 M parâmetros aprende sintaxe estreita. Opção a decidir pelo usuário: pré-treinar como modelo de linguagem em código-fonte com licença permissiva disponível localmente (biblioteca padrão do Python, PSF, ~12 MB ≈ 3–4 M tokens). Não é modelo de terceiros, mas é **dado de terceiros**; até agora nada de terceiros foi usado, por isso não incluí sem autorização. Os cinco repositórios de avaliação **nunca** entram no treino.

### Critérios de sucesso do E4 (pré-registro)
- Métrica principal: **% de tarefas realmente resolvidas** no conjunto cego escrito à mão = testes ocultos do comportamento pedido **e** testes de regressão aprovados, assinatura preservada.
- Também: pass@1 guloso; resolvidas com amostragem+filtro; taxa de soluções incorretas aceitas (falsos "concluído", meta 0); abstenção correta; risco×cobertura; por família/estrutura. Sintaxe válida só como diagnóstico, nunca como sucesso.
- Baselines: pesos aleatórios; "copiar a entrada sem mudar" (para modificação/reparo); o localizador E1b + laço (onde aplicável).

## 9. Capacidade desta máquina e custo do primeiro gerador

Medido com `lia_neural/bench_capacidade.py` (decoder-only, vocab 4096, contexto 768, lote 8, 8 threads, fp32, pesos aleatórios; JSON em `~/.lia/modelo-proprio/e2/bench-*.json`). A GT 750M (Kepler GK107, compute 3.0, 2 GB) **não é suportada** pelo PyTorch atual: tudo é CPU.

| config | parâmetros | s/passo | tokens de treino/h | pico RAM | geração sem cache |
|---|---|---|---|---|---|
| xs d128 L4 | 1,4 M | 4,1 | 5,4 M | 2,1 GB | 71 tok/s |
| s d256 L6 | 6,0 M | 6,0 | 3,7 M | 3,5 GB | 30 tok/s |
| m d384 L8 | 16,1 M | 13,0 | 1,7 M | 6,2 GB | 12,5 tok/s |
| l d512 L8 | 27,7 M | 16,1 | 1,4 M | 7,9 GB | 8 tok/s |
| xl d640 L10 | 52,3 M | 29,4 | 0,75 M | 11,8 GB | 4,3 tok/s |
| xxl d768 L12 | 88,8 M | 103,5 | 0,21 M | 13,1 GB | 2,7 tok/s |

- **Maior que cabe**: ~50 M parâmetros (xl). O xxl já entra em pressão de memória (3,5× mais lento por passo que o xl).
- **Maior que se treina razoavelmente**: a ~20 tokens/parâmetro, xs precisa de ~5 h, s de ~33 h, m de ~8 dias, xl de ~2 meses. Na prática: **s (6 M) é o ponto de trabalho**, m (16 M) é o teto para uma rodada longa justificada por evidência, e xl só serve para inferência ou ajuste fino curto.
- **Primeiro gerador (G1)**: s, contexto 512, ~60 M tokens supervisionados (~200 mil tarefas de ~300 tokens) → **~16–20 h por rodada**. Ablações mínimas: xs com a mesma receita (~11 h) e s sem cópia (~16–20 h). Total ≈ **2–3 dias de CPU**, mais a geração e verificação dos dados (horas).
- Inferência: sem cache de KV, 8 amostras × 150 tokens no modelo s ≈ 40 s por tarefa. É preciso implementar o cache de KV antes da avaliação (estimo 5–10× mais rápido) e manter o cego em centenas de tarefas, não milhares.

## 10. E4 · fase 0 — pré-treino na biblioteca padrão do Python (autorizado pelo usuário em 2026-11-28)

**O que é e o que não é.** Modelo de linguagem causal próprio (pesos aleatórios no início) treinado no código-fonte da stdlib instalada (licença PSF-2.0). Ensina sintaxe, estilo e cópia de identificadores. **Perplexidade baixa não é "saber programar"**: a capacidade só será medida nas tarefas do E4 (gerar/modificar funções com testes) e no conjunto cego escrito à mão.

### Corpus e tokenizador (`lia_neural/corpus_stdlib.py`, `pretreino-corpus`)
- `/usr/lib/python3.14`, sem testes, site-packages, tabelas geradas (`encodings/`, `pydoc_data/`, `unicodedata`), `_pydecimal`, arquivos > 400 kB; deduplicado por sha256. Divisão **por arquivo** (hash do caminho): treino 502 arquivos / 9,31 MB / 3,39 M tokens; validação 10 arquivos / 0,36 MB / 0,13 M tokens. Manifesto com sha256 de cada arquivo e da licença; `hash_corpus 9c35ec43…`.
- Os cinco repositórios do usuário não são lidos (teste automático). Nenhuma das 20 famílias de calibração/cego tem 2 linhas consecutivas do corpo no corpus.
- BPE próprio de 4096 tokens (3832 merges + 8 especiais: `<pad> <arquivo> <pedido> <codigo> <saida> <fim> <nao_sei> <lang:py>`), treinado no treino da stdlib + 12 000 pedidos em português do treino do E1. Byte fallback, ~2,7 bytes/token. O treinador ficou incremental (mesmos merges que o de referência, verificado em teste); o pré-tokenizador não descarta mais letras fora de À-ÿ.

### Modelo (`lia_neural/gerador_modelo.py`)
Decoder-only pre-norm, embeddings amarrados, posição aprendida, contexto 512; máscara de prefixo bidirecional (vazia no pré-treino); cópia pointer-generator na perda e na geração; cache de K/V (geração com cache = recomputação, em teste).

### Piloto comparativo (mesmo orçamento: 1000 passos × 8 × 512 = 4,1 M tokens ≈ 1,2 época; mesmas 96 janelas de validação; semente 1)

| config | parâmetros | perda val (nats/token) | bits/byte val | tempo |
|---|---|---|---|---|
| xs + cópia | 1,4 M | 3,285 | 1,65 | 18 min |
| **s + cópia** | 6,0 M | **2,977** | **1,50** | 38 min |
| s sem cópia | 6,0 M | 3,571 | 1,80 | 39 min |

- A cópia vale −0,59 nats/token a custo de tempo igual; até o xs com cópia é melhor que o s sem cópia. **Cópia fica.**
- O s aprende mais por token que o xs. O m (16 M) não foi tentado: com 3,4 M tokens únicos o limite é dado, não compute; um modelo maior decoraria antes.
- Rodada longa: s + cópia, 8000 passos (~33 M tokens, ~10 épocas), cosseno, parada se a val não melhorar em 6 avaliações; `melhor.pt` = menor perda de val.

### Resultado da rodada longa (`~/.lia/modelo-proprio/pt-s-copia-r1/melhor.pt`, passo 8000, sha `19d2abd8…`, 6 050 561 parâmetros, 5,2 h, pico 2,3 GB)

| passo | épocas | perda treino | perda val | bits/byte val |
|---|---|---|---|---|
| 1000 | 1,2 | 3,03 | 2,84 | 1,43 |
| 2000 | 2,4 | 2,49 | 2,42 | 1,22 |
| 4000 | 4,8 | 2,12 | 2,15 | 1,08 |
| 6000 | 7,2 | 1,94 | 2,02 | 1,01 |
| 8000 | 9,7 | 1,86 | **1,97** | **0,99** |

- A validação (arquivos nunca vistos) melhorou até o fim e a distância treino/val é pequena (0,11 nats): ainda não decorou; mais passos dariam ganho pequeno (−0,02 nos últimos 1000).
- **Próxima linha exata** em 248 linhas de validação (contexto real, guloso): **2,4 %** (piloto s: 0 %); prefixo correto em média 12 % da linha. Acerta construções frequentes (`except ValueError:`, `encoding = "utf-8"` no lugar de `"locale"`), erra o resto.
- Amostras livres degeneram em repetição (`the n of the n of…`) e invertem lógica (`maior_de_dois` devolve `a` nos dois ramos). **O modelo aprendeu forma (indentação, docstrings, palavras-chave, cópia de nomes: g≈0,54), não semântica.** É o esperado para 6 M parâmetros e 3,4 M tokens; o pré-treino serve de inicialização para o ajuste nas tarefas do E4, não como resultado.
- Limite de dado: com 3,4 M tokens únicos, repetir mais épocas rende pouco. Aumentar o corpus (outras fontes permissivas) é a alavanca maior que aumentar o modelo; isso depende de nova autorização.

## 11. E4 · treino supervisionado em tarefas executáveis (2026-11-29) — portão de promoção NÃO atingido

### Dados e protocolo (`lia_neural/e4_tarefas.py`, `e4_cego.py`, `e4_sandbox.py`, `e4_avaliacao.py`, `e4_treino.py`, `e4_calibracao.py`)
- Tarefas sintéticas `criar` 35 % · `reparar` 30 % · `modificar` 30 % (comportamento novo + testes de **regressão**) · `nao_sei` 5 % (fora do escopo: só a abstenção é correta). Cada tarefa tem pedido em português, código de entrada, testes visíveis e ocultos; o oráculo executa a referência.
- Divisão **por estrutura**: a assinatura de composição (molde + escolhas estruturais canonizadas) é sorteada por hash em treino/dev/cal/teste; os moldes `vizinhos` e `digitos` existem **só** em `teste_novo`. Checagem automática: nenhuma assinatura nem alvo normalizado repetido entre partições. Conjunto `e4-dados-s1`, hash `0d94228e…73324a` (60 000 treino, 400 dev/cal/teste, 200 teste_novo).
- **Cego escrito à mão** (40 tarefas: 12 criar, 12 reparar, 10 modificar, 6 fora do escopo), fixado antes de qualquer treino do E4, nomes e regras de negócio que não existem nos moldes.
- **Regra do runtime para "concluído"**: código passa na lista branca da AST e roda em subprocesso isolado (`-I -S`, 400 MB, 20 s CPU, limite de linhas); mesma interface (nome e parâmetros); para reparar/modificar o código mudou e o diff é proporcional; **todos** os testes visíveis passam. "Resolvido" exige também os ocultos e a regressão — suíte visível verde sozinha não conta.
- Propostas: 1 gulosa + 4 amostras (T=0,8, top-40); escolhe o maior grupo de propostas concluídas idênticas; confiança = fração do grupo.
- Ajustes só no dev (lr 3e-4 vs 1e-4, 3000 passos: 31,7 % vs 21,7 % resolvidas gulosas em 120 tarefas de dev → lr 3e-4, 5000 passos). Melhor checkpoint por resolvidas no dev. Limiar de abstenção só na cal (Wilson inferior ≥ 95 % com ≥ 20 aceitos; senão abster sempre).

### Rodadas (config s, 6,05 M parâmetros; 4 em paralelo, 2 threads cada, ≈ 3,9 h cada, pico 2,1–2,2 GB)

| rodada | início | cópia | semente | melhor passo | dev guloso | sha256 `melhor.pt` |
|---|---|---|---|---|---|---|
| R1 | pré-treino stdlib (`19d2abd8…`) | sim | 1 | 5000 | 35,0 % | `177543fa…2a550bce` |
| R2 | pré-treino stdlib | sim | 2 | 4000 | 33,3 % | `909b1fbd…f42a4e5a` |
| R3 | aleatório | sim | 1 | 5000 | 34,2 % | `9f8ccb0c…95727e7d` |
| R4 | aleatório | não | 1 | 5000 | 30,8 % | `1d074bda…1009f666` |

A perda de dev **sobe** o tempo todo (1,1 → 2,2 nats) enquanto a de treino vai a 0,003: o modelo decora os moldes; a taxa de resolvidas sobe devagar mesmo assim.

### Resultado (resolvidas entre as solucionáveis, 5 propostas, antes do limiar; entre parênteses falsos "concluído")

| sistema | cal (379) | teste (374) | **teste_novo** (187, moldes novos) | **cego** (34) | fora do escopo abstido (cego) |
|---|---|---|---|---|---|
| cópia da entrada | 0 % | 0 % | 0 % | 0 % | 0/6 |
| busca de trocas (determinístico) | 28,2 % (11) | 26,2 % (8) | 24,6 % (12) | **17,6 %** (0) | 6/6 |
| pesos aleatórios | 0 % | 0 % | 0 % | 0 % | 6/6 |
| R1 pré-treino s1 | 57,8 % (10) | **48,9 %** [43,9–54,0] (17) | **0 %** (1) | **0 %** (0) | 6/6 |
| R2 pré-treino s2 | 52,2 % (4) | 42,2 % (20) | 0 % (3) | 0 % (0) | 6/6 |
| R3 aleatório + cópia | 62,0 % (25) | 40,6 % (22) | 0 % (1) | 0 % (0) | 6/6 |
| R4 aleatório sem cópia | 67,8 % (9) | 44,4 % (23) | 0 % (0) | 0 % (0) | 6/6 |

Tempo ≈ 1–1,4 s por tarefa (5 propostas + sandbox), RSS da avaliação ≈ 0,5 GB.

**Limiar calibrado na cal e aplicado sem mudança** (aceitos / falsos aceitos): R1 cal 96/0 → teste 33/**4** (precisão 88 %); R2 cal 202/4 → teste 178/**20**, teste_novo 2/**2**; R4 cal 239/5 → teste 146/**14**; R3, cópia e busca de trocas: nenhum limiar atinge o critério → abster sempre. A garantia de 95 % da cal **não se transfere** nem para o teste da mesma distribuição de moldes.

### Portão de promoção (para abrir os 5 repositórios)

| critério | situação |
|---|---|
| melhor que os baselines nas tarefas cegas | **não**: 0 % no cego e no teste_novo, contra 17,6 % / 24,6 % da busca de trocas |
| zero falso "concluído" no conjunto de promoção | trivial: 0 no cego porque nada é concluído; após o limiar, 4–20 falsos aceitos no teste |
| repetido em mais de uma semente | R1 e R2 se comportam igual (bom no conhecido, nulo no novo) — mas o que se repete é a falha |
| propostas que aplicam, compilam e passam | não fora dos moldes: no cego 62 % das propostas de R1 têm sintaxe válida, quase todas reprovadas por **interface** (nome/parâmetros trocados pelos de um molde de treino) |
| abstenção honesta fora do escopo | 6/6, mas sem mérito: abstém em tudo do cego |

**O portão não passou. Os repositórios /home/zad/le, mk, ws, sf e sweduc não foram abertos.**

### Conclusões
1. Dentro das estruturas conhecidas (composições novas de moldes do treino) o gerador aprende de verdade: 42–49 % no teste contra 26 % do melhor baseline e 0 % dos pesos aleatórios. Fora delas — moldes novos ou pedidos escritos à mão — **zero**. É reconhecimento de molde, não programação.
2. O pré-treino na stdlib acelera o início (dev 7,5 % vs 4,2 % no passo 250) mas não muda o resultado final (R1 48,9 % vs R3 40,6 % vs R4 44,4 %, intervalos sobrepostos). O mecanismo de cópia também não separa.
3. A seleção por dev **não podia** detectar isso: o dev tem só moldes conhecidos. Esse foi um defeito do protocolo — o critério de seleção media a coisa errada.
4. A calibração com confiança por consenso de amostras falha sob mudança de distribuição (cal → teste), como no E2.

### O que mudar antes de repetir (decidido sem olhar soluções do cego; novo cego obrigatório)
- **Dev com moldes reservados** (`dev_novo`): reservar moldes inteiros para seleção e ajuste, distintos dos de `teste_novo`; selecionar checkpoint e hiperparâmetros por resolvidas em `dev_novo`, não no dev de composições.
- **Dados**: muitos mais moldes com nomes, parâmetros e redação variados (o treino tem poucas famílias, e a perda de dev subindo mostra decoração); embaralhar nomes de função/parâmetros com mais força para que a cópia da assinatura do pedido seja obrigatória.
- **Objetivo**: perda auxiliar de cópia da assinatura e, nos reparos, gerar só a edição (diff) em vez da função inteira.
- **Geração**: forçar o cabeçalho `def nome(params):` a partir do pedido/código (restrição de decodificação), eliminando a falha de interface.
- Depois: novo `teste_novo` com outros moldes e **novo conjunto cego escrito à mão** — o cego de 2026-11-29 já foi usado e não pode servir de promoção.
- Limite honesto: com 6 M parâmetros e ~3 M tokens de pré-treino, mesmo com essas correções o esperado é generalização estreita; não há base para chamar o modelo de programador.

## 12. E5 · avaliação e dados corrigidos; piloto curto (pré-registro escrito antes de treinar, 2026-11-29)

### Evidência do E4 congelada
`~/.lia/modelo-proprio/e4-evidencia/CONGELADO.json` (sha `47f5fb9c…`): 58 arquivos (dados, checkpoints, avaliações, logs) com sha256; diretórios em modo somente leitura. O cego do E4 (`e4_cego.py`) está marcado **CONSUMIDO**: o `e4-avaliar` avisa e grava `cego_consumido_em`; não serve para promover modelo nenhum.

### O que mudou no desenho (`lia_neural/e5_programas.py`, `e5_avaliacao.py`)
- **Tarefa reduzida**: reparo de **uma** mudança atômica (comparação, operador, constante arbitrária 0–10, variável trocada, and/or, `not`). Fora do escopo (8 %): duas mudanças em linhas diferentes.
- **Sem moldes fixos**: programas gerados por uma gramática tipada (laços em lista/índice/range/texto, while, se/senão/elif, retorno antecipado, acumulador, lista de saída, break, atribuição), expressões e condições aleatórias, ordem dos operandos e estilo (indentação 2/4, espaços, parênteses) variados.
- **Partição por família estrutural**: família = conjunto de construções + profundidade; famílias inteiras em treino 70 / **dev_novo** 10 / cal 10 / teste 10. `dev_comp` = programas novos de famílias do treino (só para medir a distância memorização × transferência). Checado automaticamente: famílias, nomes, esqueletos canônicos (nomes/constantes/estilo removidos) e referências não se repetem entre partições.
- **Nomes e assinaturas** (função, parâmetros, variáveis) são pseudopalavras de conjuntos disjuntos por partição: o dev_novo só tem nomes que o treino nunca viu.
- **Interface do runtime**: o modelo emite só `N|nova linha`; a linha 1 (`def`) é intocável e a indentação vem da linha original. Falha de interface deixa de ser possível por construção.
- Testes: entradas sorteadas sem olhar o defeito; 5 visíveis (o runtime mostra a saída atual nos que falham) e 25 ocultos.
- **Seleção de checkpoint e hiperparâmetros só pelo dev_novo.** cal e teste do E5 não são abertos no piloto.

### Baselines no dev_novo (verificação de sanidade, 150 tarefas de um conjunto pequeno)
cópia 0 %; trocas do E2 (≤ 60) 24,1 % (15 falsos); **busca exaustiva** de mudanças atômicas 78,8 % (23 falsos, 35 tentativas em média); exaustiva com orçamento 5 = 24,1 % (7 falsos). Para defeitos de um token, enumerar + testes visíveis já resolve muito; o valor possível de um modelo é **ordenar** (acertar em poucas tentativas) e errar menos. Os 5 testes visíveis deixam passar muitos falsos "concluído" — a regra do runtime precisa de mais evidência que a suíte visível.

### Piloto (pré-registrado)
- Uma semente; duas configurações (config s com cópia; inicialização pré-treinada vs aleatória); lr 3e-4 (do E4); no máximo 50 min cada; seleção por resolvidas gulosas em 200 tarefas do dev_novo.
- Avaliação final do piloto: dev_novo (400) e dev_comp (300), 5 propostas, contra cópia, pesos aleatórios, trocas, exaustiva e exaustiva_5.
- **Critério para seguir para rodadas longas** (todos): (1) resolvidas no dev_novo com 5 propostas acima da exaustiva_5 com intervalos de Wilson 95 % **sem sobreposição**; (2) patches inválidos < 20 % das propostas; (3) falsos "concluído" no dev_novo não acima dos da exaustiva_5. Se falhar: parar e corrigir dados/objetivo/geração com base no dev_novo; não rodar horas.

### Resultado do piloto (2026-11-29) — critério NÃO atingido; rodadas longas não foram feitas
Conjunto `e5-dados-s1` (hash `5da63a03…`; treino 40 000 em 777 famílias; dev_novo 400 em 58 famílias que o treino não tem; dev_comp 300). P1 = pré-treino stdlib, 1200 passos; P2 = aleatório, 900 passos; ambos cortados pelo limite de 50 min (≈ 2,3 s/passo com 2 em paralelo; a taxa de aprendizado não chegou a decair). sha `melhor.pt`: P1 `bfc58a83…2ccafa`, P2 `1d3c1e80…7f09bb`.

| sistema | dev_novo resolvidas (362) | falsos "concluído" | patches inválidos | tentativas | dev_comp resolvidas (282) |
|---|---|---|---|---|---|
| cópia / pesos aleatórios | 0 % | 0 | 100 % | 1 / 5 | 0 % |
| trocas do E2 (≤ 60) | 26,2 % | 36 | 0 % | 14,9 | 27,3 % |
| busca exaustiva | **77,9 %** [73,3–81,9] | 60 | 0 % | 42,0 | 74,8 % |
| exaustiva, orçamento 5 | **20,2 %** [16,4–24,6] | 12 | 0 % | 4,5 | 21,6 % |
| P2 aleatório | 0,3 % | 0 | 96 % | 4,8 | 0,4 % |
| **P1 pré-treino** | **7,5 %** [5,2–10,6] | **3** | **47 %** | 4,8 | 10,3 % [7,3–14,4] |

Critério pré-registrado: (1) acima da exaustiva_5 sem sobreposição — **não** (7,5 % < 20,2 %); (2) patches inválidos < 20 % — **não** (47 %); (3) falsos ≤ exaustiva_5 — sim (3 vs 12). **Parado antes das rodadas longas.**

O que o piloto mostra:
- **Há transferência, mas o nível é baixo.** A distância entre famílias conhecidas e novas é pequena (dev_comp 10,3 % vs dev_novo 7,5 %, intervalos sobrepostos), ao contrário do E4 (48,9 % vs 0 %). A perda no dev_novo acompanha a de treino (0,99 vs 0,91) em vez de explodir.
- **O pré-treino importa aqui**: P2 (aleatório) não aprendeu o formato em 900 passos (96 % inválidos).
- **Quando conclui, o modelo quase sempre acerta** (27 resolvidas, 3 falsas: 90 %; exaustiva 82 %), mas conclui pouco.
- **Patches inválidos são quase todos de indentação/bloco** (`expected an indented block`, `unexpected indent`): o modelo escreve o conteúdo de uma linha com o NÚMERO de outra (ex.: troca um `if …:` por uma atribuição). O formato `N|linha` exige que o modelo conte linhas, o que um decoder pequeno faz mal.
- A busca exaustiva mostra que defeitos de um token são enumeráveis; o papel útil de um modelo pequeno aqui é ordenar candidatos, não competir sozinho.

**Defeito de métrica corrigido**: `resolvidas_dev` (seleção de checkpoint, E4 e E5) contava a abstenção correta nas tarefas fora do escopo como resolvida; um modelo que só abstém marcava 9,5 % no dev_novo (é o platô de P2). Agora conta só as solucionáveis. No E4 o efeito era um deslocamento de ~5 % igual para todas as rodadas; os relatórios finais (resumo) sempre contaram só as solucionáveis.

### Próxima iteração proposta (baseada só no dev_novo; não executada)
1. **Formato da edição sem número de linha**: o modelo copia a linha original e escreve a nova (`linha antiga` ⏎ `linha nova`); o runtime localiza a linha por conteúdo (precisa ser única) e mantém a indentação. Aproveita o mecanismo de cópia e elimina a classe dominante de patch inválido.
2. **Modelo como ordenador de candidatos**: pontuar as edições da busca exaustiva pela log-verossimilhança do modelo e testar na ordem; comparar com a exaustiva_5 no mesmo orçamento. É a forma de o modelo agregar valor sobre a enumeração.
3. **Mais evidência no runtime**: 5 testes visíveis deixam a exaustiva concluir 60 consertos falsos; gerar testes extras de propriedade/fronteira a partir da própria entrada antes de concluir.
4. Rodar o piloto de novo (≤ 50 min por configuração, lr com decaimento dentro do orçamento: ~1200 passos) e aplicar o mesmo critério pré-registrado.

## 13. E5 · iteração 2: runtime determinístico com workers; modelo só gera ou ordena (pré-registro, 2026-11-29, antes de avaliar)

Decisão de arquitetura: contexto, orquestrador e workers como **runtime determinístico e ferramentas**, não como vários modelos debatendo. O modelo pequeno só sugere; ferramentas geram candidatos e verificam; o runtime controla estado, permissões e evidência. Nada aqui demonstra proficiência em programação.

### Peças (`lia_neural/agente_runtime.py`)
- **Patch localizado pelo conteúdo** (`e5_programas.aplicar_patch_conteudo`): `- linha antiga` ⏎ `+ linha nova`; o runtime acha o texto exato (indentação ignorada e preservada) e recusa linha ausente, **ambígua** (mais de uma igual) e a linha 1. Conjunto `e5b-dados-s1` (hash `daeb4dd9…`) = mesmas tarefas de treino/dev_comp/dev_novo do `e5-dados-s1`, código sem numeração; cal e teste não foram convertidos nem abertos. 7 das 400 tarefas do dev_novo têm a linha-alvo duplicada: o formato não as expressa (contam contra o modelo).
- **Workers** (funções puras, só os dados necessários, resultado com evidência): `w_contexto` (fonte, interface, visíveis; tipos inferidos dos exemplos), `w_enumerar` (todas as mudanças de um token no corpo, posição exata), `w_testar` (sandbox, visíveis), `w_verificar` (fronteira + ambiguidade). Nenhum vê os testes ocultos.
- **Orquestrador com estado persistente**: um JSON por tarefa com critérios, o que foi lido, candidatos tentados, comandos (worker + hash da entrada + evidência), registros de transição de fase (chamados de "aprovações" no runtime v1 — eram **eventos internos do programa, não aprovações humanas**), resultado e próximo passo; escrita atômica. **Correção (auditoria de 2026-11-29):** no runtime v1 só a tarefa *concluída* era reaproveitada do arquivo; uma tarefa interrompida no meio era **descartada e refeita do início** — havia registro persistente, não retomada. Transições fora de `contexto → enumerar → priorizar → testar → verificar → relatar` são recusadas e registradas. (O runtime v2, §14, implementa e testa a retomada por fase.)
- **Sem conclusão prematura**: o runtime relata `so_visiveis` quando os visíveis passam mas falta evidência, e `verificada` só quando, além disso, (a) o patch não cria erro em 12 entradas de fronteira onde o original não dava erro, e (b) nenhum dos 20 primeiros candidatos do próprio sistema que também passa nos visíveis responde diferente nas entradas de fronteira. "Concluído" = `verificada`. **Correção (auditoria):** como o conjunto (b) é a *ordem do próprio sistema*, o verificador do v1 **não era idêntico entre sistemas** (a exaustiva usava todos os candidatos; os demais, os 20 primeiros da própria ordem). E `verificada` é evidência parcial — 12 entradas de fronteira e um conjunto finito de rivais —, não prova de correção: a coluna de falsos "concluído" abaixo mede justamente o que escapa.
- Uma chamada de modelo por tarefa, no máximo (geração em lote e/ou pontuação dos candidatos); nenhum debate entre modelos.

### Sistemas comparados no dev_novo (orçamento de 5 tentativas; a mesma verificação para todos)
`exaustiva_5` (enumeração em ordem de fonte), `exaustiva` (todas, referência), `Q:gera` (modelo escreve 5 patches), `Q:ordena` (modelo ordena a enumeração pela log-verossimilhança do patch), `Q:combinado` (patches gerados válidos primeiro, depois a enumeração ordenada). Q1 e Q2 = mesmo treino (pré-treino stdlib, formato por conteúdo, 1200 passos, lr 3e-4 com decaimento, ≤ 50 min) com sementes 1 e 2; checkpoint escolhido só pelo dev_novo.

### Portão para treino longo (todos, no dev_novo, para o sistema combinado)
1. resolvidas (verificadas e aprovadas pelo oráculo) acima da `exaustiva_5`;
2. patches inválidos < 20 % das tentativas;
3. falsos "concluído" ≤ os da `exaustiva_5`;
4. 1–3 valem para as duas sementes.
Se falhar: manter a busca determinística como ferramenta, investigar formato de patch ou dados; não aumentar o modelo nem introduzir debate entre modelos.

### Resultado (dev_novo, 400 tarefas, 362 solucionáveis; orçamento 5; a mesma verificação para todos)
Checkpoints: Q1 `e5b-Q1-pt-s1/melhor.pt` sha256 `4cbbc2dc…`, Q2 `e5b-Q2-pt-s2/melhor.pt` sha256 `df46b7e6…`; dados `daeb4dd9…`. Cal, teste e cego não foram abertos.

| sistema | resolvidas (verificadas + oráculo) | IC Wilson 95 % | falsos "concluído" | se bastassem os visíveis: resolvidas / falsos | retidas por ambiguidade | patches inválidos | s/tarefa | RSS |
|---|---|---|---|---|---|---|---|---|
| exaustiva_5 | 17,7 % (64) | 14,1–21,9 | 5 | 73 / 12 | 14 | 0 % | 0,11 | 313 MB |
| exaustiva (todas, ~96 tent.) | 65,8 % | 60,7–70,4 | 7 | 282 / 60 | 95 | 0 % | 3,1 | 314 MB |
| Q1:gera | 2,8 % | 1,5–5,0 | 0 | 10 / 0 | 0 | 97,6 % | 0,61 | 498 MB |
| Q2:gera | 3,0 % | 1,7–5,4 | 0 | 11 / 0 | 0 | 96,8 % | 0,75 | 489 MB |
| **Q1:combinado** | 7,2 % | 4,9–10,3 | 2 | 35 / 2 | 9 | 82,4 % | 6,1 | 805 MB |
| **Q2:combinado** | 7,2 % | 4,9–10,3 | 2 | 31 / 2 | 5 | 88,5 % | 9,1 | 799 MB |
| Q1:ordena | 25,7 % (93) | 21,5–30,4 | 2 | 109 / 12 | 25 | 0 % | 6,2 | 780 MB |
| Q2:ordena | 24,0 % (87) | 19,9–28,7 | 5 | 102 / 13 | 23 | 0 % | 11,1 | 799 MB |
| controle sem rede `freq_treino` (pós-hoc) | **30,4 % (110)** | 25,9–35,3 | 2 | — | 26 | 0 % | 0,10 | 393 MB |

dev_comp (só baselines): exaustiva_5 18,4 %, exaustiva 62,4 %, 3 e 7 falsos. Fora do escopo (38 tarefas `nao_sei`): abstenção 30–38/38 em todos os sistemas com orçamento 5; a exaustiva conclui 13 delas.

**Portão pré-registrado (sistema combinado): NÃO PASSA.** (1) 7,2 % < 17,7 % da exaustiva_5 nas duas sementes; (2) 82–88 % de patches inválidos (≥ 20 %); (3) falsos 2 ≤ 5 — único item atendido. Causa: o modelo não copia linhas do código que vê (inventa nomes do treino, `linha_ausente`), então os 4–5 patches gerados gastam o orçamento antes da enumeração.

**Observação pós-hoc (não é o portão; ver a correção do verificador acima — os pools de ambiguidade diferiam entre sistemas):** `Q:ordena` passa nos três critérios nas duas sementes (Q1 93 vs 64 resolvidas, McNemar exato pareado: 38 só-Q1 vs 9 só-exaustiva_5, p < 0,0001; Q2 33 vs 10, p = 0,0006). Para isolar o benefício da rede, um **controle sem rede** foi rodado depois: ordenar a enumeração pela taxa de acerto do tipo de mudança (classe do token antigo/novo, operador, delta numérico limitado, palavra-chave da linha; 212 chaves contadas em 7 294 tarefas do treino, 7 s de "treino", suavização (acertos+0,5)/(n+5), empate em ordem de fonte). Resultado: 30,4 %, igual ou melhor que a rede (freq vs Q1:ordena 50 vs 33, p = 0,078; vs Q2:ordena 47 vs 24, p = 0,009), 60× mais rápido e com metade da RAM. Ou seja, o ganho da ordenação pela rede é explicado por um prior de frequência de mutações; não há evidência de benefício específico do modelo. Ressalva: o controle foi desenhado depois de ver os resultados (no dev_novo, sem cal/teste); precisa ser repetido em avaliação nova antes de qualquer afirmação.

Verificação além dos visíveis: em todos os sistemas os falsos "concluído" caíram de 12–13 (só visíveis) para 2–5 com fronteira + ambiguidade, ao custo de reter ~20 % dos acertos (ex.: exaustiva 282 → 256 resolvidas; 60 → 7 falsos).

Decisão: sem treino longo, sem modelo maior, sem debate entre modelos. A busca determinística + verificação fica como ferramenta; o prior de frequência é o priorizador padrão candidato. Próximo passo sugerido: formato de patch que não exija copiar texto (o modelo escolhe entre candidatos enumerados — já é o `ordena` — ou aponta posição + operador), e dados em que a mudança correta não seja previsível só pelo tipo de mutação, para que um modelo tenha algo a acrescentar ao prior.

## 14. E6: avaliação nova e pré-registrada — o prior neural acrescenta algo à frequência? (pré-registro, 2026-11-29 20:25, antes de abrir o teste)

### Auditoria do E5 iteração 2 (conferida nos arquivos)
- **Prior de frequência só no treino**: confirmado. As contagens usaram as 8 000 primeiras linhas de `e5b-dados-s1/treino.jsonl` (7 294 tarefas usadas, 212 tipos de mudança). O script pós-hoc ficou no scratchpad e se perdeu; o porte para `agente_runtime.ordem_frequencia` reproduz os 5 candidatos tentados das **400/400** tarefas do dev_novo gravadas no estado da rodada pós-hoc.
- **Orçamento e candidatos**: iguais entre `exaustiva_5`, `Q:ordena` e `freq_treino` (mesma enumeração, 5 tentativas, mesma regra de validade). **O verificador NÃO era idêntico**: o conjunto de rivais da checagem de ambiguidade eram os 20 primeiros da ordem do próprio sistema (§13, corrigido).
- **Seleção de checkpoint**: `melhor.pt.json` de Q1 e Q2 registram `particao_selecao: dev_novo` (passo 900 nos dois); cal/teste/cego não foram lidos.
- **`verificada`**: baseada em 12 entradas de fronteira + rivais de um conjunto finito. É filtro, não prova.
- **JSON do runtime v1**: registro persistente; retomada só de tarefa já concluída (uma interrompida recomeçava). **"Aprovações" do v1 = transições internas**, não aprovação humana.
- Artefatos presentes: `e5b-aval/{baselines,Q1,Q2}.json`, `controle_freq.json`, estados por tarefa, checkpoints com hash. Ausente: o script original do controle (recuperado pela comparação acima).

### Runtime v2 (`lia-agente-runtime/2`)
- Retomada **real por fase**: cada fase grava o que produziu (ordem completa dos candidatos, resultado dos testes, verificação); interrompida, continua da fase seguinte sem chamar o priorizador/modelo de novo. Testado com interrupção após cada uma das 6 fases.
- Estado corrompido (JSON truncado) ou divergente (versão, tarefa, sistema ou hash do que o runtime vê) é guardado à parte (`.corrompido-N` / `.divergente-N`) e a tarefa recomeça — com evento registrado.
- `transicoes` (internas) separadas de `autorizacoes` (humanas). `aplicar_no_arquivo` só escreve com resultado `verificada` **e** autorização humana registrada para o hash exato do patch **e** o arquivo igual ao que o runtime leu; o runtime/modelo não podem se autorizar.
- Pool de ambiguidade = **todos** os candidatos enumerados, igual para todos os sistemas.

### Conjunto E6 (`e6-dados-v1`, `hash_conjunto e48af219…`, gerador `e6_contrafactual.py`, arquivos somente leitura)
- Gramática do E5 **mais** ≥ 1 construção semântica nova em toda tarefa (dicionário de contagem, máximo/mínimo manual, compreensão de lista, fatia, bandeira booleana, atribuição em tupla): nenhuma família do E6 existe no treino do E5 (checado também por esqueleto e nomes).
- dev e teste separados por família (hash com sal próprio); nomes só de conjuntos que o E5 não usou no treino nem no dev_novo, redivididos entre dev e teste.
- Por semente (1 e 2): teste com 120 simples (8 % fora do escopo) + 45 pares `mesmo_codigo` + 45 pares `mesmo_pedido` = 300 tarefas; dev com 60 + 20 + 20 = 140. Teste_s1: 152 famílias; teste_s2: 150.
- **mesmo_codigo**: mesmo código e mesmas entradas visíveis, esperados diferentes, consertos diferentes (o de um falha nos visíveis do outro). Métrica `usa_pedido` = fração das comparações em que o conserto certo fica mais bem colocado sob o próprio pedido do que sob o pedido do par (0,5 = ignora o pedido).
- **mesmo_pedido**: o mesmo texto de pedido, códigos diferentes (defeitos em linhas diferentes com as mesmas saídas visíveis). Métrica: posto do conserto certo e pares com os dois resolvidos.

### Protocolo congelado (`e6-protocolo-v1/PROTOCOLO.json`, sha256 `4806820c…`)
Contém hashes de dados, de 11 arquivos de código (runtime, avaliação, gerador, sandbox, CLI…), dos checkpoints Q1 `4cbbc2dc…` / Q2 `df46b7e6…` e das tabelas de frequência (`freq_s1` `141963f2…`, 7 263 tarefas; `freq_s2` `7fad2ab7…`, 7 308; amostras de 8 000 do treino do E5 com sementes 1 e 2). `e6-avaliar` recusa rodar se qualquer hash divergir.
- Sistemas, mesmo executor/orçamento/verificador: **A** `fonte` (5), **B** `freq_sK` (5), **C** `QK` ordena (5), **D** `exaustiva` (todas — teto com orçamento desigual, não é baseline).
- Matriz: teste_s1 e teste_s2 × {fonte, freq_s1, freq_s2, Q1, Q2, exaustiva}. Sementes pareadas: (teste_s1, freq_s1, Q1) e (teste_s2, freq_s2, Q2).
- **Regra de decisão**: novo treino do prior neural só se, nas DUAS sementes pareadas, (1) QK − freq_sK > 0 com IC 95 % por família (bootstrap de famílias) acima de 0; (2) QK − fonte idem; (3) patches inválidos QK ≤ freq_sK; (4) falsos "concluído" QK ≤ freq_sK. Senão: o prior neural não mostrou valor incremental.
- Secundário (não decide): comparação só nas tarefas cuja entrada cabe no contexto de 512 tokens do modelo (nas demais o prior neural não pontua e fica a ordem do fonte — 4–8 % no dev).
- Dev usado só para o encanamento (até 140 tarefas); nenhuma escolha de sistema, hiperparâmetro ou checkpoint foi feita no E6.

### Resultado (teste aberto uma vez, após o congelamento; nenhum código mudou depois — `e6-avaliar` conferiu todos os hashes)
Resolvidas estritas = `verificada` pelo runtime **e** aprovada pelo oráculo, sobre as solucionáveis (teste_s1: 288; teste_s2: 293). Conserto certo presente na enumeração: 257 e 266.

| sistema | s1 resolvidas [Wilson 95] | s2 resolvidas | falsos "concluído" s1/s2 | inválidos | abstenções corretas s1/s2 | s/tarefa | RSS |
|---|---|---|---|---|---|---|---|
| A fonte (5) | 12,2 % [8,9–16,4] | 7,9 % [5,3–11,5] | 0 / 2 | 0 % | 11/12 · 6/7 | 0,1 | 249 MB |
| B freq_s1 (5) | 19,4 % [15,3–24,4] | 17,4 % [13,5–22,2] | 0 / 0 | 0 % | 11/12 · 5/7 | 0,1–0,3 | 249 MB |
| B freq_s2 (5) | 19,8 % | 16,7 % | 1 / 1 | 0 % | 10/12 · 5/7 | 0,1–0,3 | 249 MB |
| C Q1 (5) | **21,9 %** [17,5–27,0] | 15,4 % [11,7–19,9] | 0 / 1 | 0 % | 11/12 · 6/7 | 7,7–7,9 | 745–884 MB |
| C Q2 (5) | 21,2 % | **12,6 %** [9,3–16,9] | 0 / 0 | 0 % | 11/12 · 6/7 | 7,2–8,2 | 840–855 MB |
| D exaustiva (~107 tent., orçamento desigual) | 69,4 % | 73,4 % | 2 / 4 | 0,01 % | 3/12 · 2/7 | 0,5–2,4 | 249 MB |

Diferenças pareadas nas sementes pré-registradas (IC 95 % por bootstrap de famílias; 146 e 144 famílias):

| semente | Q − freq | Q − fonte | freq − fonte |
|---|---|---|---|
| 1 (Q1, freq_s1) | +2,4 pp [−2,5; +7,6] (29 só-Q, 22 só-freq) | +9,7 pp [+5,8; +13,6] | +7,3 pp [+2,2; +12,5] |
| 2 (Q2, freq_s2) | **−4,1 pp** [−8,5; +0,4] (15 só-Q, 27 só-freq) | +4,8 pp [+2,2; +7,6] | +8,9 pp [+4,3; +13,6] |

Cruzado (todas as combinações): Q − freq vai de +1,4 a +2,4 pp no teste_s1 (todos os IC cruzam 0) e de −1,4 a −4,8 pp no teste_s2 (Q2 − freq_s1: IC [−9,1; −0,3]). As duas tabelas de frequência são intercambiáveis (diferença ≤ 0,7 pp). Secundário, só tarefas que cabem no contexto do modelo (277 e 280): Q − freq = +2,5 [−2,6; +7,6] e −3,6 [−8,1; +1,2] — o limite de contexto não explica o resultado.

**Contrafactual.** `mesmo_codigo` (o pedido muda, o código não): `usa_pedido` = 0,44 (Q1) e 0,46 (Q2) no s1; 0,52 (Q1) e 0,49 (Q2) no s2 — **no nível do acaso (0,5)**. O modelo muda a ordem quando o pedido muda (só 2–3 de 45 pares com ordem idêntica), mas a mudança não coloca o conserto pedido mais acima. Pares com os dois resolvidos: 0–2 em todos os sistemas de orçamento 5 (a exaustiva: 21 e 29). `mesmo_pedido` (o código muda): posto mediano do conserto certo 25–26 (freq), 31–41 (Q), 45–47 (fonte); no top-5: freq 13/72 e 8/75, Q 15–17/72 e 9–11/75.

Por construção nova (resolvidas fonte / freq / Q / exaustiva), nenhum padrão consistente a favor do modelo: p.ex. `fatia` s1 14/18/25/60 de 76, mas s2 7/20/11/60 de 79; `tupla` s1 14/26/24/75 de 106, s2 10/21/16/89 de 121.

**Regra de decisão: NÃO atendida.** Critério (2) passa nas duas sementes (o prior neural é melhor que a ordem do fonte) e (3)–(4) também, mas (1) falha nas duas: o prior neural **não supera o prior de frequência** (s1 +2,4 pp com IC cruzando 0; s2 −4,1 pp). Conclusão: nesta tarefa, o prior neural não mostrou valor incremental sobre uma tabela de contagens de 212 tipos de mudança, custa ~70× mais tempo e ~3× mais RAM, e não usa o pedido para ordenar (contrafactual no acaso). A hipótese pós-hoc do E5-2 (freq > neural) foi **parcialmente** confirmada: freq ≥ neural, mas a vantagem de 4,7 pp do dev_novo não se repetiu com folga (empate em s1).

**Limites do verificador** (medidos): falsos "concluído" ficaram em 0–2 com orçamento 5 e 2–4 na exaustiva, mas o custo é alto — na exaustiva, 275 tarefas passaram nos visíveis e só 210 foram `verificada` (59 retidas por ambiguidade). `verificada` usa 12 entradas de fronteira e rivais da própria enumeração; consertos fora da enumeração e defeitos que só aparecem fora dessas entradas não são vistos. Não é prova de correção.

**Decisão.** Sem treino novo do prior neural, sem aumentar parâmetros. O prior de frequência fica como **baseline determinístico** do runtime (não é LLM). Para o modelo ter o que acrescentar, o sinal que falta é o uso do pedido: o próximo conjunto de treino precisaria de pares contrafactuais como os do E6 no treino (mesmo código, pedidos diferentes), e o critério de entrada passa a ser `usa_pedido` claramente acima de 0,5 no dev antes de qualquer comparação de resolvidas. Nada disto é evidência de proficiência em programação, nem autoriza os cinco repositórios.

## 15. E7: ranking contrastivo com pares contrafactuais — o modelo aprende a relacionar o pedido à mudança? (pré-registro, 2026-11-29, antes do treino)

Hipótese: o prior neural do E5/E6 ignora o pedido (usa_pedido ≈ 0,5) porque nada no treino o obrigava a usá-lo. Mesmo modelo e tamanho (6 M parâmetros, inicializado de Q1/Q2); o que muda é o **sinal**. A frequência continua sendo o priorizador padrão.

- **Dados** (`e7_contrastivo.py`, CLI própria `e7_cli.py` — a `cli.py` e os módulos do E6 ficam intocados porque seus hashes estão no protocolo do E6):
  - treino na gramática do E5, famílias do treino do E5: 8 blocos × (375 pares `mesmo_codigo` + 75 `mesmo_pedido` + 225 simples) = 9 000 tarefas;
  - dev contrafactual com as famílias do dev_novo do E5: 150 pares `mesmo_codigo`, 40 `mesmo_pedido` e 60 simples;
  - **balanceamento**: em cada programa, o defeito escolhido é aquele cujo conserto tem o par (tipo de mudança, terço do arquivo) menos usado até ali, para que frequência de operador e posição não revelem a resposta;
  - **negativos**: o conserto do par (passa no código, falha no pedido), até 2 **difíceis** (passam nos visíveis, falham nos ocultos), até 2 dos 5 preferidos pela frequência e o resto aleatório (K = 6).
- **Treino**: por pedido, entropia cruzada do softmax dos escores (soma da log-verossimilhança do patch — o mesmo escore que o runtime usa) + 0,1 × NLL do patch certo; cada passo tem um par `mesmo_codigo` inteiro + 2 tarefas; lr 1e-4 com decaimento; 800 passos; R1 a partir de Q1 (semente 1), R2 a partir de Q2 (semente 2).
- **Seleção** só no dev contrafactual: acerto pareado (sob o pedido de A, o conserto de A vence o de B, e vice-versa); empate desfeito pelo MRR com K = 8. O passo 0 (= Q) concorre, então "não melhorou" é um resultado possível.
- **Portão no dev, antes de abrir o teste**: `usa_pedido` com postos completos nos pares `mesmo_codigo` do dev ≥ 0,60 e IC 95 % (bootstrap de pares) > 0,5, para R1 **e** R2. Se falhar, o teste não é aberto.
- **Teste** (gerado antes do treino, somente leitura): construções novas do E6, partição "teste" das famílias do E6, sementes **3 e 4** (300 tarefas cada; programas novos). Sistemas: fonte, freq_s1, freq_s2 (tabelas congeladas do E6), Q1, Q2, R1, R2, exaustiva (teto).
- **Regra** (as duas sementes pareadas teste_s3/freq_s1/R1 e teste_s4/freq_s2/R2): (1) R − freq > 0 com IC 95 % por família acima de 0; (2) usa_pedido de R ≥ 0,60 com IC > 0,5 no teste; (3) inválidos R ≤ freq; (4) falsos "concluído" R ≤ freq. Se falhar, sem treino longo.

### 15.1 Resultado do E7 (2026-11-30): portão do dev NÃO atingido — teste não aberto

Treino: 800 passos por semente, ~6 930 s cada (2 threads, as duas sementes em paralelo). A perda contrastiva caiu de ~6,0 para ~3,2 e o MRR K=8 do dev subiu de 0,39–0,40 (passo 0 = Q) para ~0,50. Mesmo assim, o acerto pareado ficou entre 0,48 e 0,51 em todos os pontos avaliados. O checkpoint escolhido foi o do passo 700 nas duas sementes.

Dev contrafactual (150 pares `mesmo_codigo`, postos completos sobre todos os candidatos enumerados; `e7-aval-v1/dev.json`; 9 498 s; RAM máxima de 1,3 GB):

| sistema | usa_pedido [IC 95 %] | acerto pareado | MRR completo |
|---|---|---|---|
| freq_s1 | 0,500 [0,50; 0,50] | — | 0,151 |
| freq_s2 | 0,500 [0,50; 0,50] | — | 0,170 |
| Q1 | 0,525 [0,472; 0,577] | 0,493 | 0,116 |
| Q2 | 0,512 [0,457; 0,565] | 0,497 | 0,108 |
| **R1** | **0,488 [0,438; 0,540]** | 0,504 | 0,150 |
| **R2** | **0,445 [0,387; 0,503]** | 0,507 | 0,136 |

- **Portão**: exige ≥ 0,60 e IC > 0,5 para R1 e R2. R1 e R2 falham. Pela regra pré-registrada, teste_s3 e teste_s4 **não foram abertos**: nenhum sistema rodou neles e o protocolo não foi congelado.
- **Leitura**: o treino contrastivo melhorou a ordenação dos candidatos em geral (MRR completo 0,11 → 0,14–0,15). Mas isso só leva o modelo ao nível da frequência no dev balanceado (0,15–0,17), sem passar dela. A ordem continua igual sob pedidos diferentes. O modelo aprendeu o que costuma ser um conserto plausível naquele código, não qual conserto o pedido pede.
- **Decisão**: E7 negativo. Sem treino longo. A frequência continua como priorizador padrão. O orquestrador e os workers são infraestrutura, não inteligência.
- **Hipóteses para um próximo passo, ainda não testadas** (cada uma exige pré-registro novo):
  - com 6 M de parâmetros e 512 de contexto, o modelo talvez não consiga alinhar a frase do pedido com a saída esperada;
  - o pedido pode precisar entrar de forma estruturada, como os exemplos de entrada e saída;
  - o sinal discriminante está nas saídas esperadas, que um verificador já consulta por execução, e não no texto.
- teste_s3 e teste_s4 continuam intocados. Como nunca foram vistos por nenhum sistema, podem servir de teste a um experimento futuro com pré-registro próprio.

## 16. E8: intenção estruturada entre o pedido e o ranking (pré-registro em `docs/avaliacao/E8.md`, 2026-11-30)

- O pedido passa a ser convertido em campos verificados por esquema (operação, operandos, limite, alvo e exemplos). Um classificador de compatibilidade transforma a intenção em ordem de candidatos para o runtime v2. Intenção inválida resulta em abstenção, nunca em patch.
- **Dev:** passou no portão nas duas sementes.
- **Teste** (rodada única, protocolo `e8-protocolo-v1` congelado por hash): **não passou**.
  - A linha de base de palavras-chave (K) superou o codificador neural (C).
  - Resolvidas C − K: −5,3 pp nas duas sementes.
  - usa_pedido C − K: −0,06 e −0,01.
  - C1 teve 4 falsos "concluído", contra 0 da frequência.
- **O que sobra** (capacidade estreita, não proficiência):
  - Com operandos extraídos do texto, compatibilidade e verificador, a resolução sobe de ~28 % (frequência) para 62–71 %.
  - usa_pedido sobe de ≈0,49 (E7) para 0,86–0,95.
  - O ganho vem de localizar a linha pelos nomes citados, não de entender a operação: a exatidão da operação em combinações novas fica em 0,12–0,15 no teste.
  - Com a intenção-ouro, o conserto fica em 1º em 97–99 % das tarefas, então o gargalo é a interpretação.
- teste_s1 e teste_s2 do E8 estão consumidos. teste_s3 e teste_s4 do E7 continuam intocados.

## 17. E9: seleção de ações tipadas de edição com pré/pós-condições (pré-registro e resultados em `docs/avaliacao/E9.md`, 2026-11-30)

- Resultado: **E9 não demonstrou ganho.** O portão no dev falhou nas duas sementes pelo critério 4: P1 e P2 têm um concluído indevido
  cada, em tarefas contraditórias. O teste final não foi aberto, não houve treino longo, e o E9 não foi integrado.
- Diagnóstico no dev, sem valor de teste:
  - Pk supera regras/palavras-chave em +17–19 pp, com IC por família acima de 0.
  - As ablações sem texto e sem estado degradam.
  - Na composição reservada (dev_ood), Pk ≈ Kk (15–20 %), então a composição não generaliza.
- O teste do E9 continua fechado. teste_s3 e teste_s4 do E7 continuam intocados.

## 18. E10: restrições semânticas por cláusula compostas pelo runtime (pré-registro e resultados em `docs/avaliacao/E10.md`, 2026-11-30/12-01)

- Resultado: **E10 não demonstrou ganho.** O portão no dev falhou nas duas sementes (critérios 1–4).
  - Sucesso estrito no dev: P 53,0 / 52,2 %, abaixo dos templates T (69,6 / 69,8 %): P − T = −16,6 / −17,6 pp, IC < 0.
  - P teve 5 / 8 concluídos indevidos no dev.
  - No dev_ood, P ≈ palavras-chave e P < T.
  - O teste do E10 não foi aberto, não houve treino longo e nada foi integrado.
- Diagnóstico no dev, sem valor de teste:
  - Gerador/oráculo e runtime não tiveram falhas.
  - O verificador limita todos os sistemas: com a interpretação-ouro, o teto é 73,4 % (dev) e 71,5 % (dev_ood).
  - Os erros do modelo estão na ligação de sítio e valor, não em papel/relação.
  - As ablações sem pedido, sem estado e sem composição degradam.
- Próxima hipótese registrada: verificação com entradas discriminantes (E11), avaliada primeiro com a interpretação-ouro fixa.
- Os testes do E9 e do E10 continuam fechados.

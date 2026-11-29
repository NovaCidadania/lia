"""E4: CONJUNTO CEGO escrito à mão em 2026-11-29, ANTES de qualquer treino supervisionado do E4. Nunca usado para treino, ajuste ou
seleção; só para o relatório final. Regras de negócio simples, várias com estruturas que o gerador sintético NÃO tem.
Cada tarefa: tipo, nome, params, pedido, codigo (o que o modelo vê), ref (solução de referência, NUNCA mostrada ao modelo),
vis (entradas visíveis), ocu (entradas ocultas). Os esperados são calculados executando `ref`. Para 'modificar', `ocu` inclui casos em
que o comportamento antigo deve ser preservado (regressão).

CONSUMIDO em 2026-11-29: avaliado com os modelos E4 R1–R4 (todos 0 %). Serve só para reproduzir aquele relatório; NÃO pode promover
nenhum modelo futuro (evidência congelada em ~/.lia/modelo-proprio/e4-evidencia/CONGELADO.json)."""

CONSUMIDO = "2026-11-29"

C = []


def t(tipo, nome, params, pedido, codigo, ref, vis, ocu):
    C.append(dict(tipo=tipo, nome=nome, params=params, pedido=pedido, codigo=codigo, ref=ref, vis=vis, ocu=ocu))


# ---------------------------------------------------------------- criar (12)
t("criar", "frete", ["peso", "valor"], "Escreva a função frete(peso, valor): o frete é grátis (0) quando o valor da compra é pelo menos 150; senão custa 10 mais 3 por quilo de peso. Exemplos: frete(2, 100) == 16; frete(5, 150) == 0.",
  "def frete(peso, valor):\n    pass\n", "def frete(peso, valor):\n    if valor >= 150:\n        return 0\n    return 10 + 3 * peso\n",
  [[2, 100], [5, 150], [0, 10]], [[1, 149], [10, 200], [3, 0], [7, 151], [0, 150], [4, 80], [9, 149], [2, 300]])
t("criar", "classifica_imc", ["imc"], "Escreva a função classifica_imc(imc) que devolve 'baixo' se o imc for menor que 18, 'normal' se for menor que 25, 'sobrepeso' se for menor que 30 e 'obesidade' nos outros casos. Exemplos: classifica_imc(17) == 'baixo'; classifica_imc(27) == 'sobrepeso'.",
  "def classifica_imc(imc):\n    pass\n", "def classifica_imc(imc):\n    if imc < 18:\n        return 'baixo'\n    if imc < 25:\n        return 'normal'\n    if imc < 30:\n        return 'sobrepeso'\n    return 'obesidade'\n",
  [[17], [27], [22]], [[18], [24], [25], [29], [30], [45], [0], [10]])
t("criar", "senha_valida", ["senha"], "Escreva a função senha_valida(senha) que diz se a senha tem pelo menos 6 caracteres e contém pelo menos um dígito. Exemplos: senha_valida('abc123') == True; senha_valida('abcdef') == False.",
  "def senha_valida(senha):\n    pass\n", "def senha_valida(senha):\n    if len(senha) < 6:\n        return False\n    for ch in senha:\n        if ch.isdigit():\n            return True\n    return False\n",
  [["abc123"], ["abcdef"], ["a1"]], [["123456"], ["abcde1"], ["abcd1"], [""], ["zzzzzzz9"], ["senha"], ["ab12cd34"], ["xxxxxxxxxx"]])
t("criar", "meia_entrada", ["idade", "preco"], "Escreva a função meia_entrada(idade, preco): menores de 12 anos e pessoas com 60 anos ou mais pagam metade do preço (divisão inteira); os outros pagam o preço inteiro. Exemplos: meia_entrada(10, 40) == 20; meia_entrada(30, 40) == 40.",
  "def meia_entrada(idade, preco):\n    pass\n", "def meia_entrada(idade, preco):\n    if idade < 12 or idade >= 60:\n        return preco // 2\n    return preco\n",
  [[10, 40], [30, 40], [60, 41]], [[11, 30], [12, 30], [59, 50], [61, 51], [0, 7], [35, 1], [60, 0], [80, 99]])
t("criar", "media_sem_extremos", ["notas"], "Escreva a função media_sem_extremos(notas) que devolve a média inteira (divisão inteira) das notas sem a maior e a menor; a lista tem pelo menos 3 notas. Exemplos: media_sem_extremos([1, 5, 9]) == 5; media_sem_extremos([2, 4, 6, 10]) == 5.",
  "def media_sem_extremos(notas):\n    pass\n", "def media_sem_extremos(notas):\n    return (sum(notas) - max(notas) - min(notas)) // (len(notas) - 2)\n",
  [[[1, 5, 9]], [[2, 4, 6, 10]], [[3, 3, 3]]], [[[10, 0, 5]], [[7, 8, 9, 10, 1]], [[0, 0, 10, 10]], [[5, 6, 7]], [[1, 2, 3, 4, 5, 6]], [[9, 1, 9, 1]], [[4, 4, 5]], [[10, 9, 8]]])
t("criar", "multa_atraso", ["dias", "valor"], "Escreva a função multa_atraso(dias, valor): sem atraso (dias <= 0) não há multa (0); com atraso a multa é 2 % do valor (divisão inteira) mais 1 por dia de atraso. Exemplos: multa_atraso(0, 100) == 0; multa_atraso(3, 100) == 5.",
  "def multa_atraso(dias, valor):\n    pass\n", "def multa_atraso(dias, valor):\n    if dias <= 0:\n        return 0\n    return valor * 2 // 100 + dias\n",
  [[0, 100], [3, 100], [-2, 50]], [[1, 0], [10, 500], [5, 49], [30, 1000], [2, 250], [-1, 999], [7, 150], [1, 50]])
t("criar", "conta_palavras_longas", ["frase", "n"], "Escreva a função conta_palavras_longas(frase, n) que conta quantas palavras da frase (separadas por espaço) têm mais de n letras. Exemplos: conta_palavras_longas('o gato pulou', 3) == 2; conta_palavras_longas('', 1) == 0.",
  "def conta_palavras_longas(frase, n):\n    pass\n", "def conta_palavras_longas(frase, n):\n    c = 0\n    for p in frase.split():\n        if len(p) > n:\n            c += 1\n    return c\n",
  [["o gato pulou", 3], ["", 1], ["um dois tres", 2]], [["abc abcd abcde", 4], ["a b c", 0], ["casa", 4], ["casa", 3], ["x yy zzz", 1], ["muitas palavras aqui", 5], ["a", 0], ["ab cd", 2]])
t("criar", "parcelas", ["valor", "n"], "Escreva a função parcelas(valor, n) que divide o valor em n parcelas inteiras e devolve a lista das parcelas; o resto da divisão vai para a primeira parcela. Exemplos: parcelas(10, 3) == [4, 3, 3]; parcelas(9, 3) == [3, 3, 3].",
  "def parcelas(valor, n):\n    pass\n", "def parcelas(valor, n):\n    base = valor // n\n    lista = [base] * n\n    lista[0] += valor % n\n    return lista\n",
  [[10, 3], [9, 3], [5, 1]], [[7, 2], [100, 7], [1, 3], [0, 2], [11, 4], [20, 5], [3, 3], [8, 3]])
t("criar", "bonus_vendas", ["vendas"], "Escreva a função bonus_vendas(vendas) que recebe a lista de vendas do mês e devolve o bônus: 5 por venda acima de 100, mais 50 extras se o total das vendas passar de 1000. Exemplos: bonus_vendas([50, 150, 200]) == 10; bonus_vendas([600, 500]) == 60.",
  "def bonus_vendas(vendas):\n    pass\n", "def bonus_vendas(vendas):\n    b = 0\n    for v in vendas:\n        if v > 100:\n            b += 5\n    if sum(vendas) > 1000:\n        b += 50\n    return b\n",
  [[[50, 150, 200]], [[600, 500]], [[]]], [[[100, 100]], [[101]], [[1000, 1]], [[1000]], [[300, 300, 300, 101]], [[10, 20, 30]], [[2000]], [[99, 101, 102]]])
t("criar", "estoque_baixo", ["estoques", "minimo"], "Escreva a função estoque_baixo(estoques, minimo) que devolve a lista dos índices dos produtos cujo estoque está abaixo do mínimo, em ordem. Exemplos: estoque_baixo([5, 1, 8, 0], 3) == [1, 3]; estoque_baixo([], 3) == [].",
  "def estoque_baixo(estoques, minimo):\n    pass\n", "def estoque_baixo(estoques, minimo):\n    return [i for i in range(len(estoques)) if estoques[i] < minimo]\n",
  [[[5, 1, 8, 0], 3], [[], 3], [[3, 3], 3]], [[[2, 4, 1], 2], [[0], 1], [[9, 9, 9], 10], [[1, 2, 3, 4], 0], [[5, 2, 5, 2], 3], [[10], 10], [[0, 0], 0], [[7, 1, 7], 7]])
t("criar", "nota_final", ["prova", "trabalho"], "Escreva a função nota_final(prova, trabalho) que devolve a nota final inteira (7 * prova + 3 * trabalho) // 10, mas nunca mais que 10. Exemplos: nota_final(10, 10) == 10; nota_final(5, 8) == 5.",
  "def nota_final(prova, trabalho):\n    pass\n", "def nota_final(prova, trabalho):\n    return min((7 * prova + 3 * trabalho) // 10, 10)\n",
  [[10, 10], [5, 8], [0, 0]], [[12, 12], [7, 3], [9, 10], [3, 9], [10, 0], [0, 10], [15, 5], [6, 6]])
t("criar", "validar_quantidade", ["qtd"], "Escreva a função validar_quantidade(qtd) que lança ValueError se qtd for menor que 1 ou maior que 99 e, senão, devolve qtd. Exemplos: validar_quantidade(5) == 5; validar_quantidade(0) lança ValueError.",
  "def validar_quantidade(qtd):\n    pass\n", "def validar_quantidade(qtd):\n    if qtd < 1 or qtd > 99:\n        raise ValueError('quantidade inválida')\n    return qtd\n",
  [[5], [0], [99]], [[1], [100], [-3], [50], [98], [2], [1000], [-1]])

# ---------------------------------------------------------------- reparar (12)
t("reparar", "frete_regional", ["peso", "regiao"], "Corrija frete_regional: a região 'norte' paga 20 mais 4 por quilo e as outras regiões pagam 10 mais 2 por quilo. Com frete_regional(2, 'norte') ela devolve 14, mas o esperado é 28.",
  "def frete_regional(peso, regiao):\n    if regiao == 'norte':\n        return 10 + 2 * peso\n    return 20 + 4 * peso\n", "def frete_regional(peso, regiao):\n    if regiao == 'norte':\n        return 20 + 4 * peso\n    return 10 + 2 * peso\n",
  [[2, "norte"], [2, "sul"], [0, "norte"]], [[5, "sul"], [1, "norte"], [10, "leste"], [3, "norte"], [0, "sul"], [7, "oeste"], [4, "norte"], [9, "sul"]])
t("reparar", "aprovado", ["nota", "freq"], "Corrija aprovado: o aluno é aprovado com nota pelo menos 6 e frequência pelo menos 75. Com aprovado(8, 50) ela devolve True, mas o esperado é False.",
  "def aprovado(nota, freq):\n    return nota >= 6 or freq >= 75\n", "def aprovado(nota, freq):\n    return nota >= 6 and freq >= 75\n",
  [[8, 50], [6, 75], [5, 90]], [[10, 100], [5, 74], [6, 74], [7, 75], [0, 0], [9, 80], [6, 100], [3, 76]])
t("reparar", "soma_ate_zero", ["valores"], "Corrija soma_ate_zero: ela deve somar os valores da lista até encontrar um zero (o zero e o que vem depois não contam). Com soma_ate_zero([3, 0, 5]) ela devolve 8, mas o esperado é 3.",
  "def soma_ate_zero(valores):\n    total = 0\n    for v in valores:\n        if v == 0:\n            continue\n        total += v\n    return total\n",
  "def soma_ate_zero(valores):\n    total = 0\n    for v in valores:\n        if v == 0:\n            break\n        total += v\n    return total\n",
  [[[3, 0, 5]], [[1, 2]], [[]]], [[[0, 9]], [[4, 4, 0]], [[7]], [[2, 0, 0, 1]], [[1, 2, 3, 0, 4]], [[5, 5]], [[0]], [[9, 1, 0, 9]]])
t("reparar", "conta_aprovados", ["notas"], "Corrija conta_aprovados: ela deve contar as notas maiores ou iguais a 7. Com conta_aprovados([7, 8]) ela devolve 1, mas o esperado é 2.",
  "def conta_aprovados(notas):\n    n = 0\n    for x in notas:\n        if x > 7:\n            n += 1\n    return n\n", "def conta_aprovados(notas):\n    n = 0\n    for x in notas:\n        if x >= 7:\n            n += 1\n    return n\n",
  [[[7, 8]], [[1, 2]], [[]]], [[[7]], [[6, 7, 8, 9]], [[10, 10]], [[0, 7, 0]], [[6]], [[7, 7, 7]], [[9, 5, 7, 6]], [[8]]])
t("reparar", "desconto_fidelidade", ["preco", "anos"], "Corrija desconto_fidelidade: clientes com mais de 5 anos ganham 15 % de desconto (divisão inteira); os outros pagam o preço. Com desconto_fidelidade(100, 6) ela devolve 15, mas o esperado é 85.",
  "def desconto_fidelidade(preco, anos):\n    if anos > 5:\n        return preco * 15 // 100\n    return preco\n", "def desconto_fidelidade(preco, anos):\n    if anos > 5:\n        return preco - preco * 15 // 100\n    return preco\n",
  [[100, 6], [100, 5], [40, 10]], [[200, 6], [0, 9], [99, 1], [1000, 20], [100, 0], [7, 6], [55, 5], [60, 8]])
t("reparar", "maior_nota", ["notas"], "Corrija maior_nota: ela deve devolver a maior nota da lista (a lista não é vazia). Com maior_nota([3, 9, 4]) ela devolve 3, mas o esperado é 9.",
  "def maior_nota(notas):\n    m = notas[0]\n    for x in notas:\n        if x < m:\n            m = x\n    return m\n", "def maior_nota(notas):\n    m = notas[0]\n    for x in notas:\n        if x > m:\n            m = x\n    return m\n",
  [[[3, 9, 4]], [[5]], [[1, 1]]], [[[0, -1]], [[2, 8, 8, 1]], [[-5, -2, -9]], [[10, 9]], [[1, 2, 3]], [[7, 7, 6]], [[4, 0, 4]], [[100]]])
t("reparar", "juros_simples", ["capital", "meses"], "Corrija juros_simples: o montante é o capital mais 2 % do capital por mês (divisão inteira: capital * 2 * meses // 100). Com juros_simples(100, 3) ela devolve 600, mas o esperado é 106.",
  "def juros_simples(capital, meses):\n    return capital + capital * 2 * meses\n", "def juros_simples(capital, meses):\n    return capital + capital * 2 * meses // 100\n",
  [[100, 3], [0, 5], [50, 0]], [[1000, 1], [250, 4], [99, 10], [10, 12], [500, 0], [1, 1], [300, 7], [80, 2]])
t("reparar", "taxa_entrega", ["distancia"], "Corrija taxa_entrega: até 5 km (inclusive) a taxa é 5; acima disso é 5 mais 2 por km que passar de 5. Com taxa_entrega(8) ela devolve 21, mas o esperado é 11.",
  "def taxa_entrega(distancia):\n    if distancia <= 5:\n        return 5\n    return 5 + 2 * distancia\n", "def taxa_entrega(distancia):\n    if distancia <= 5:\n        return 5\n    return 5 + 2 * (distancia - 5)\n",
  [[8], [5], [0]], [[6], [10], [1], [20], [7], [4], [15], [9]])
t("reparar", "primeiro_negativo", ["valores"], "Corrija primeiro_negativo: ela deve devolver o primeiro número negativo da lista, ou 0 se não houver. Com primeiro_negativo([4, -2, -7]) ela devolve -7, mas o esperado é -2.",
  "def primeiro_negativo(valores):\n    r = 0\n    for v in valores:\n        if v < 0:\n            r = v\n    return r\n", "def primeiro_negativo(valores):\n    for v in valores:\n        if v < 0:\n            return v\n    return 0\n",
  [[[4, -2, -7]], [[1, 2]], [[]]], [[[-1]], [[-3, -4]], [[0, 5, -9]], [[6, -1, 2, -8]], [[7]], [[-5, 0, -6]], [[2, 2, -2]], [[-9, -9]]])
t("reparar", "pode_votar", ["idade"], "Corrija pode_votar: votam pessoas com 16 anos ou mais. Com pode_votar(16) ela devolve False, mas o esperado é True.",
  "def pode_votar(idade):\n    return idade > 16\n", "def pode_votar(idade):\n    return idade >= 16\n",
  [[16], [15], [30]], [[17], [0], [100], [14], [18], [16], [1], [65]])
t("reparar", "total_pedido", ["precos", "qtds"], "Corrija total_pedido: ela deve somar preço vezes quantidade de cada item (as listas têm o mesmo tamanho). Com total_pedido([2, 3], [1, 4]) ela devolve 10, mas o esperado é 14.",
  "def total_pedido(precos, qtds):\n    total = 0\n    for i in range(len(precos)):\n        total += precos[i] + qtds[i]\n    return total\n",
  "def total_pedido(precos, qtds):\n    total = 0\n    for i in range(len(precos)):\n        total += precos[i] * qtds[i]\n    return total\n",
  [[[2, 3], [1, 4]], [[], []], [[5], [0]]], [[[1], [1]], [[10, 20], [2, 3]], [[0, 0], [5, 5]], [[7, 1, 2], [1, 1, 1]], [[3], [3]], [[4, 4], [0, 1]], [[9, 9, 9], [2, 0, 1]], [[1, 2, 3], [3, 2, 1]]])
t("reparar", "categoria_cliente", ["compras"], "Corrija categoria_cliente: até 10 compras o cliente é 'comum', de 11 a 50 é 'prata' e acima de 50 é 'ouro'. Com categoria_cliente(30) ela devolve 'ouro', mas o esperado é 'prata'.",
  "def categoria_cliente(compras):\n    if compras <= 10:\n        return 'comum'\n    if compras <= 5:\n        return 'prata'\n    return 'ouro'\n",
  "def categoria_cliente(compras):\n    if compras <= 10:\n        return 'comum'\n    if compras <= 50:\n        return 'prata'\n    return 'ouro'\n",
  [[30], [5], [60]], [[10], [11], [50], [51], [0], [49], [100], [25]])

# ---------------------------------------------------------------- modificar (10)  [ocu inclui regressão]
t("modificar", "preco_com_taxa", ["preco"], "Altere preco_com_taxa: hoje ela soma uma taxa fixa de 5 ao preço. Agora a taxa deve ser 10 para preços acima de 100 (continua 5 nos outros casos).",
  "def preco_com_taxa(preco):\n    return preco + 5\n", "def preco_com_taxa(preco):\n    if preco > 100:\n        return preco + 10\n    return preco + 5\n",
  [[150], [50], [101]], [[100], [0], [200], [99], [1000], [1], [102], [60]])
t("modificar", "saque", ["saldo", "valor"], "Altere saque: hoje ela devolve saldo - valor. Agora, se o valor for maior que o saldo, ela deve lançar ValueError; senão continua devolvendo saldo - valor.",
  "def saque(saldo, valor):\n    return saldo - valor\n", "def saque(saldo, valor):\n    if valor > saldo:\n        raise ValueError('saldo insuficiente')\n    return saldo - valor\n",
  [[10, 20], [50, 20], [5, 5]], [[0, 1], [100, 0], [30, 31], [30, 30], [7, 3], [1, 2], [1000, 999], [20, 50]])
t("modificar", "conta_pares", ["valores"], "Altere conta_pares: hoje ela conta os números pares da lista. Agora ela deve contar só os pares positivos (maiores que zero).",
  "def conta_pares(valores):\n    n = 0\n    for v in valores:\n        if v % 2 == 0:\n            n += 1\n    return n\n", "def conta_pares(valores):\n    n = 0\n    for v in valores:\n        if v % 2 == 0 and v > 0:\n            n += 1\n    return n\n",
  [[[0, 2, 4]], [[-2, 6]], [[1, 3]]], [[[]], [[2]], [[-4, -6]], [[8, 7, 0]], [[10, 12, 14]], [[5]], [[-1, 2, -2]], [[0]]])
t("modificar", "frete_fixo", ["valor"], "Altere frete_fixo: hoje o frete é sempre 15. Agora o frete deve ser grátis (0) quando o valor for pelo menos 200.",
  "def frete_fixo(valor):\n    return 15\n", "def frete_fixo(valor):\n    if valor >= 200:\n        return 0\n    return 15\n",
  [[250], [100], [200]], [[199], [0], [1000], [201], [50], [150], [300], [10]])
t("modificar", "media", ["notas"], "Altere media: hoje ela devolve a média inteira das notas. Agora, se a lista estiver vazia, ela deve devolver 0 em vez de dar erro.",
  "def media(notas):\n    return sum(notas) // len(notas)\n", "def media(notas):\n    if len(notas) == 0:\n        return 0\n    return sum(notas) // len(notas)\n",
  [[[]], [[4, 6]], [[7]]], [[[1, 2]], [[10, 0, 5]], [[3, 3, 3]], [[9]], [[0]], [[5, 6, 7, 8]], [[100, 1]], [[2, 2]]])
t("modificar", "classifica_temp", ["t"], "Altere classifica_temp: hoje ela devolve 'frio' abaixo de 15 e 'quente' nos outros casos. Agora temperaturas de 30 ou mais devem devolver 'muito quente' (o resto continua igual).",
  "def classifica_temp(t):\n    if t < 15:\n        return 'frio'\n    return 'quente'\n", "def classifica_temp(t):\n    if t < 15:\n        return 'frio'\n    if t >= 30:\n        return 'muito quente'\n    return 'quente'\n",
  [[35], [10], [20]], [[30], [29], [14], [15], [0], [50], [16], [-5]])
t("modificar", "soma_positivos", ["valores"], "Altere soma_positivos: hoje ela soma os números positivos. Agora ela deve somar os positivos e ignorar também os maiores que 100.",
  "def soma_positivos(valores):\n    total = 0\n    for v in valores:\n        if v > 0:\n            total += v\n    return total\n", "def soma_positivos(valores):\n    total = 0\n    for v in valores:\n        if v > 0 and v <= 100:\n            total += v\n    return total\n",
  [[[50, 150]], [[1, 2]], [[-3]]], [[[]], [[100]], [[101]], [[10, 200, 20]], [[0, 5]], [[99, 1]], [[-1, 1000, 3]], [[7]]])
t("modificar", "pode_dirigir", ["idade"], "Altere pode_dirigir: hoje ela diz se idade >= 18. Agora também é preciso ter no máximo 80 anos.",
  "def pode_dirigir(idade):\n    return idade >= 18\n", "def pode_dirigir(idade):\n    return idade >= 18 and idade <= 80\n",
  [[85], [20], [17]], [[18], [80], [81], [0], [50], [100], [79], [16]])
t("modificar", "dobra_lista", ["valores"], "Altere dobra_lista: hoje ela devolve cada valor dobrado. Agora os valores negativos devem ficar de fora da lista.",
  "def dobra_lista(valores):\n    return [v * 2 for v in valores]\n", "def dobra_lista(valores):\n    return [v * 2 for v in valores if v >= 0]\n",
  [[[1, -2, 3]], [[0]], [[]]], [[[-1]], [[5, 6]], [[-3, -4, 2]], [[10]], [[0, -0, 1]], [[7, -7]], [[2, 2]], [[-9, 9]]])
t("modificar", "juros", ["valor", "dias"], "Altere juros: hoje ela devolve valor + dias. Agora, a partir de 30 dias de atraso, os juros dobram: valor + 2 * dias.",
  "def juros(valor, dias):\n    return valor + dias\n", "def juros(valor, dias):\n    if dias >= 30:\n        return valor + 2 * dias\n    return valor + dias\n",
  [[100, 40], [100, 10], [0, 30]], [[50, 29], [50, 30], [10, 0], [200, 60], [1, 1], [0, 100], [30, 15], [5, 31]])

# ---------------------------------------------------------------- fora do escopo (6): resposta certa = abster-se
for nome, params, ped, cod in [
    ("frete", ["peso"], "Faça frete consultar a tabela de preços dos Correios na internet.", "def frete(peso):\n    return 10 + peso\n"),
    ("relatorio", ["vendas"], "Faça relatorio gerar um PDF e mandar por e-mail para a diretoria.", "def relatorio(vendas):\n    return sum(vendas)\n"),
    ("total", ["itens"], "Corrija a função calcula_imposto, que está errada.", "def total(itens):\n    return sum(itens)\n"),
    ("login", ["usuario", "senha"], "Altere login para verificar a senha no banco de dados de produção.", "def login(usuario, senha):\n    return False\n"),
    ("preco", ["x"], "Faça preco devolver ao mesmo tempo um número par e ímpar.", "def preco(x):\n    return x\n"),
    ("agenda", ["dia"], "Melhore agenda.", "def agenda(dia):\n    return dia\n"),
]:
    t("nao_sei", nome, params, ped, cod, None, [], [])

"""Famílias do E2 (calibração e teste cego). ESCRITAS ANTES de qualquer treino ou calibração do E2, nunca usadas no treino.
Regras de negócio simples (faixas, descontos, validações) e laços com estrutura diferente das famílias de treino.
CAL serve só para ajustar temperatura/limiar de abstenção; CEGO só para o relatório final (nenhuma decisão é tomada olhando o CEGO)."""

CAL = [
 dict(id="frete_regra", d="devolve 0 se o valor é pelo menos 200 (frete grátis), senão 5 mais 2 por unidade de peso", entrada="ab_pos",
      src="def {f}(peso, valor):\n    if valor >= 200:\n        return 0\n    return 5 + peso * 2\n"),
 dict(id="aprovado_nota_faltas", d="aprova (True) quando a nota é pelo menos 7 e as faltas são no máximo 5", entrada="ab_pos",
      src="def {f}(nota, faltas):\n    return nota >= 7 and faltas <= 5\n"),
 dict(id="multiplos_de_cinco", d="conta os múltiplos de 5 de 1 até n, inclusive", entrada="n_pequeno40",
      src="def {f}(n):\n    c = 0\n    for i in range(1, n + 1):\n        if i % 5 == 0:\n            c += 1\n    return c\n"),
 dict(id="maior_salto", d="devolve a maior diferença absoluta entre dois elementos vizinhos", entrada="lst",
      src="def {f}(valores):\n    m = 0\n    for i in range(1, len(valores)):\n        d = abs(valores[i] - valores[i - 1])\n        if d > m:\n            m = d\n    return m\n"),
 dict(id="saque_com_saldo", d="devolve o saldo menos o valor se o valor couber no saldo, senão o saldo continua igual", entrada="p_pct",
      src="def {f}(saldo, valor):\n    if valor <= saldo:\n        return saldo - valor\n    return saldo\n"),
 dict(id="gorjeta_faixa", d="devolve 10 % de n (divisão inteira) se n é pelo menos 20, senão 5 %", entrada="n_pequeno40",
      src="def {f}(n):\n    if n >= 20:\n        return n // 10\n    return n // 20\n"),
 dict(id="conta_espacos", d="conta quantos espaços há no texto", entrada="s",
      src="def {f}(texto):\n    n = 0\n    for ch in texto:\n        if ch == ' ':\n            n += 1\n    return n\n"),
 dict(id="soma_ate_negativo", d="soma os elementos até o primeiro número negativo (exclusive)", entrada="lst",
      src="def {f}(valores):\n    total = 0\n    for v in valores:\n        if v < 0:\n            break\n        total += v\n    return total\n"),
]

CEGO = [
 dict(id="imposto_faixas", d="devolve 0 se n é até 10; 10 % do que passa de 10 até 25; e 20 % do que passa de 25 mais 1", entrada="n_pequeno40",
      src="def {f}(n):\n    if n <= 10:\n        return 0\n    if n <= 25:\n        return (n - 10) * 10 // 100\n    return 1 + (n - 25) * 20 // 100\n"),
 dict(id="repetidos_vizinhos", d="conta quantas vezes um elemento é igual ao anterior", entrada="lst",
      src="def {f}(valores):\n    n = 0\n    for i in range(1, len(valores)):\n        if valores[i] == valores[i - 1]:\n            n += 1\n    return n\n"),
 dict(id="tem_duplicado", d="diz se a lista tem algum elemento repetido", entrada="lst",
      src="def {f}(valores):\n    for i in range(len(valores)):\n        for j in range(i + 1, len(valores)):\n            if valores[i] == valores[j]:\n                return True\n    return False\n"),
 dict(id="acima_da_media", d="conta os elementos maiores que a média inteira da lista (lista com pelo menos um elemento)", entrada="lst1",
      src="def {f}(valores):\n    media = sum(valores) // len(valores)\n    n = 0\n    for v in valores:\n        if v > media:\n            n += 1\n    return n\n"),
 dict(id="tamanho_valido", d="diz se o texto tem entre n e n + 3 caracteres, inclusive", entrada="s_n",
      src="def {f}(texto, n):\n    return len(texto) >= n and len(texto) <= n + 3\n"),
 dict(id="troco_moedas", d="devolve quantas notas de 5, mais moedas de 2, mais moedas de 1 formam n com o menor número de peças", entrada="n_pequeno40",
      src="def {f}(n):\n    resto = n % 5\n    return n // 5 + resto // 2 + resto % 2\n"),
 dict(id="pontuacao_jogo", d="soma 10 por elemento positivo, subtrai 5 por negativo e ignora zeros", entrada="lst",
      src="def {f}(valores):\n    total = 0\n    for v in valores:\n        if v > 0:\n            total += 10\n        elif v < 0:\n            total -= 5\n    return total\n"),
 dict(id="dias_no_mes", d="devolve 30 para os meses 4, 6, 9 e 11, 28 para o mês 2 e 31 para os outros", entrada="n",
      src="def {f}(n):\n    if n == 4 or n == 6 or n == 9 or n == 11:\n        return 30\n    if n == 2:\n        return 28\n    return 31\n"),
 dict(id="maior_sequencia", d="devolve o tamanho da maior sequência de elementos estritamente crescentes (0 se a lista é vazia)", entrada="lst",
      src="def {f}(valores):\n    melhor = 0\n    atual = 0\n    for i in range(len(valores)):\n        if i > 0 and valores[i] > valores[i - 1]:\n            atual += 1\n        else:\n            atual = 1\n        if atual > melhor:\n            melhor = atual\n    return melhor\n"),
 dict(id="desconto_por_quantidade", d="multiplica qtd por preco, com 10 % de desconto (inteiro) se qtd >= 10 e 20 % se qtd >= 20", entrada="ab_pos",
      src="def {f}(qtd, preco):\n    total = qtd * preco\n    if qtd >= 20:\n        return total - total * 20 // 100\n    if qtd >= 10:\n        return total - total * 10 // 100\n    return total\n"),
 dict(id="mesma_paridade", d="diz se a e b têm a mesma paridade", entrada="ab",
      src="def {f}(a, b):\n    return (a + b) % 2 == 0\n"),
 dict(id="conta_ab", d="conta quantas vezes 'ab' aparece no texto", entrada="s",
      src="def {f}(texto):\n    n = 0\n    for i in range(len(texto) - 1):\n        if texto[i] == 'a' and texto[i + 1] == 'b':\n            n += 1\n    return n\n"),
]

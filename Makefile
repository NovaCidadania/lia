CC      := gcc
CFLAGS  := -std=c17 -O2 -Wall -Wextra -Werror -ffreestanding -fno-builtin \
           -fno-stack-protector -fno-pie -fno-asynchronous-unwind-tables \
           -fno-tree-loop-distribute-patterns
LDFLAGS := -nostdlib -static -no-pie

B := build

RUNTIME := $(B)/entrada.o $(B)/sys.o $(B)/texto.o
CLI     := $(B)/main.o $(B)/ferramentas.o $(B)/privilegio.o $(B)/sistema.o

REF := $(B)/entrada.o $(B)/sys.o $(B)/texto.o

# lia-mem: primitivas de memória (escalar/SSE2/AVX2) + despacho por CPUID.
MEM := $(B)/entrada.o $(B)/sys.o $(B)/texto.o $(B)/lia-cpuid.o $(B)/lia-mem.o \
       $(B)/lia_mem.o $(B)/lia_mem_ref.o

all: $(B)/lia $(B)/lia-cat $(B)/lia-echo $(B)/lia-hex $(B)/lia-tipo \
     $(B)/lia-cat-ref $(B)/lia-echo-ref $(B)/lia-hex-ref $(B)/lia-tipo-ref \
     $(B)/lia-mem-teste $(B)/lia-mem-bench $(B)/lia-processos-teste

$(B):
	mkdir -p $(B)

$(B)/entrada.o: nucleo/x86_64/entrada.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-cat.o: nucleo/x86_64/lia-cat.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-echo.o: nucleo/x86_64/lia-echo.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-hex.o: nucleo/x86_64/lia-hex.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-tipo.o: nucleo/x86_64/lia-tipo.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-cpuid.o: nucleo/x86_64/lia-cpuid.S | $(B)
	$(CC) -c $< -o $@

$(B)/lia-mem.o: nucleo/x86_64/lia-mem.S | $(B)
	$(CC) -c $< -o $@

$(B)/%.o: runtime/%.c runtime/lia.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/%.o: cli/%.c runtime/lia.h cli/cli.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/%_ref.o: nucleo/referencia/%_ref.c runtime/lia.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/teste_mem.o: testes/mem/teste_mem.c runtime/lia.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/bench_mem.o: testes/mem/bench_mem.c runtime/lia.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/teste_processos_top_cpu.o: testes/nucleo/teste_processos_top_cpu.c runtime/lia.h cli/cli.h | $(B)
	$(CC) $(CFLAGS) -c $< -o $@

$(B)/lia: $(RUNTIME) $(CLI)
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-cat: $(B)/lia-cat.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-echo: $(B)/lia-echo.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-hex: $(B)/lia-hex.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-tipo: $(B)/lia-tipo.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-cat-ref: $(REF) $(B)/lia_cat_ref.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-echo-ref: $(REF) $(B)/lia_echo_ref.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-hex-ref: $(REF) $(B)/lia_hex_ref.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-tipo-ref: $(REF) $(B)/lia_tipo_ref.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-mem-teste: $(MEM) $(B)/teste_mem.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-mem-bench: $(MEM) $(B)/bench_mem.o
	$(CC) $(LDFLAGS) $^ -o $@

$(B)/lia-processos-teste: $(RUNTIME) $(B)/sistema.o $(B)/teste_processos_top_cpu.o
	$(CC) $(LDFLAGS) $^ -o $@

teste: all
	sh testes/teste.sh

bench: all
	sh testes/bench/bench_cat.sh
	sh testes/mem/bench_mem.sh

clean:
	rm -rf $(B)

# ---------------------------------------------------------------------------
# GUI (gui/): camada fina sobre docs/protocolo.md, fora do núcleo sem libc.
# Toolchain própria (GTK4 + GLib + json-glib, via pkg-config) — não entra em
# `all`/`teste`/`bench` de propósito: o build do núcleo (-ffreestanding
# -nostdlib) nunca depende de bibliotecas dinâmicas do sistema, e a GUI é
# opcional nesta etapa. Ver docs/GUI-POC.md.
GUI_PKGS        := gtk4 gio-unix-2.0 json-glib-1.0
GUI_CFLAGS      := -std=c17 -O2 -Wall -Wextra -Werror $(shell pkg-config --cflags $(GUI_PKGS))
GUI_LIBS        := $(shell pkg-config --libs $(GUI_PKGS))
TESTE_GUI_PKGS  := json-glib-1.0
TESTE_GUI_CFLAGS := -std=c17 -O2 -Wall -Wextra -Werror $(shell pkg-config --cflags $(TESTE_GUI_PKGS))
TESTE_GUI_LIBS  := $(shell pkg-config --libs $(TESTE_GUI_PKGS))

$(B)/gui-protocolo.o: gui/protocolo.c gui/protocolo.h | $(B)
	$(CC) $(GUI_CFLAGS) -c $< -o $@

# Compilação própria para make teste-gui: só GLib/json-glib (sem -I/-l de
# GTK), provando que gui/protocolo.c é mesmo testável sem toolkit gráfico.
$(B)/gui-protocolo-teste.o: gui/protocolo.c gui/protocolo.h | $(B)
	$(CC) $(TESTE_GUI_CFLAGS) -c $< -o $@

$(B)/gui-teste-protocolo.o: gui/teste_protocolo.c gui/protocolo.h | $(B)
	$(CC) $(TESTE_GUI_CFLAGS) -c $< -o $@

$(B)/gui-lia-gui.o: gui/lia-gui.c gui/protocolo.h | $(B)
	$(CC) $(GUI_CFLAGS) -c $< -o $@

$(B)/lia-gui: $(B)/gui-lia-gui.o $(B)/gui-protocolo.o
	$(CC) $^ $(GUI_LIBS) -o $@

$(B)/lia-gui-teste: $(B)/gui-teste-protocolo.o $(B)/gui-protocolo-teste.o
	$(CC) $^ $(TESTE_GUI_LIBS) -o $@

gui: $(B)/lia-gui

teste-gui: $(B)/lia-gui-teste
	$(B)/lia-gui-teste

gui-run: gui
	$(B)/lia-gui

gui-smoke: gui
	sh gui/teste_fumaca.sh

# ---------------------------------------------------------------------------
# sessiond (sessiond/): daemon de sessão — servidor do protocolo NDJSON e
# máquina de estados. Executor plugável (sessiond/executor.h): real por
# padrão (sessiond/executor_real.c, chama cli/sistema.c e cli/ferramentas.c
# de verdade, limitado às seis ferramentas de leitura de
# sessiond/manifesto_real.c — docs/manifesto.md); LIA_SESSIOND_EXECUTOR=mock
# troca para o simulado (sessiond/executor_mock.c), só para testes unitários.
#
# cli/sistema.c e cli/ferramentas.c são código do núcleo sem libc — para
# rodar dentro deste processo hospedado (GLib), são recompilados em -fPIC
# (prefixo sessiond-pic-*, nunca reaproveita os .o não-PIC de build/ do
# núcleo) e ligados com sessiond/lia_syscall_hospedado.c no lugar de
# nucleo/x86_64/entrada.S (que define _start — colidiria com o do daemon).
SESSIOND_PKGS   := gio-unix-2.0 json-glib-1.0 libsoup-3.0
SESSIOND_CFLAGS := -std=c17 -O2 -Wall -Wextra -Werror $(shell pkg-config --cflags $(SESSIOND_PKGS))
SESSIOND_LIBS   := $(shell pkg-config --libs $(SESSIOND_PKGS))
SESSIOND_PIC_CFLAGS := -std=c17 -O2 -Wall -Wextra -Werror -ffreestanding -fno-builtin -fPIC

SESSIOND_OBJS := $(B)/sessiond-sessiond.o $(B)/sessiond-executor-comum.o \
                  $(B)/sessiond-executor-mock.o $(B)/sessiond-manifesto-mock.o \
                  $(B)/sessiond-executor-real.o $(B)/sessiond-manifesto-real.o \
                  $(B)/sessiond-protocolo.o $(B)/sessiond-syscall.o \
                  $(B)/sessiond-pic-texto.o $(B)/sessiond-pic-sys.o \
                  $(B)/sessiond-pic-sistema.o $(B)/sessiond-pic-ferramentas.o \
                  $(B)/sessiond-modelo-comum.o $(B)/sessiond-modelo-mock.o \
                  $(B)/sessiond-modelo-ollama.o $(B)/sessiond-cliente-ollama.o \
                  $(B)/sessiond-modelo-llama-cpp.o $(B)/sessiond-cliente-llama-cpp.o $(B)/sessiond-modelo-lia-proprio.o \
                  $(B)/sessiond-prompt.o $(B)/sessiond-roteador.o $(B)/sessiond-apresentacao.o \
                  $(B)/sessiond-agente.o $(B)/sessiond-web-pesquisa.o $(B)/sessiond-sintese-web.o $(B)/sessiond-projeto-arquivos.o $(B)/sessiond-intencao-arquivos.o $(B)/sessiond-projeto-praticas.o $(B)/sessiond-projeto-processo.o $(B)/sessiond-projeto-validacao.o $(B)/sessiond-projeto-git.o $(B)/sessiond-coding.o $(B)/sessiond-arvore.o

$(B)/sessiond-protocolo.o: gui/protocolo.c gui/protocolo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-syscall.o: sessiond/lia_syscall_hospedado.c runtime/lia.h cli/cli.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-manifesto-mock.o: sessiond/manifesto_mock.c sessiond/manifesto_mock.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-executor-mock.o: sessiond/executor_mock.c sessiond/executor.h sessiond/manifesto_mock.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-manifesto-real.o: sessiond/manifesto_real.c sessiond/manifesto_real.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-executor-real.o: sessiond/executor_real.c sessiond/executor.h sessiond/manifesto_real.h runtime/lia.h cli/cli.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-executor-comum.o: sessiond/executor_comum.c sessiond/executor.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-sessiond.o: sessiond/sessiond.c sessiond/executor.h sessiond/modelo.h sessiond/prompt.h sessiond/roteador.h sessiond/apresentacao.h sessiond/agente.h gui/protocolo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-modelo-comum.o: sessiond/modelo_comum.c sessiond/modelo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-modelo-mock.o: sessiond/modelo_mock.c sessiond/modelo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-modelo-ollama.o: sessiond/modelo_ollama.c sessiond/modelo.h ollama/cliente_ollama.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-cliente-ollama.o: ollama/cliente_ollama.c ollama/cliente_ollama.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-modelo-llama-cpp.o: sessiond/modelo_llama_cpp.c sessiond/modelo.h ollama/cliente_llama_cpp.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-modelo-lia-proprio.o: sessiond/modelo_lia_proprio.c sessiond/modelo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-cliente-llama-cpp.o: ollama/cliente_llama_cpp.c ollama/cliente_llama_cpp.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-prompt.o: sessiond/prompt.c sessiond/prompt.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-roteador.o: sessiond/roteador.c sessiond/roteador.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-apresentacao.o: sessiond/apresentacao.c sessiond/apresentacao.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-agente.o: sessiond/agente.c sessiond/agente.h sessiond/roteador.h sessiond/intencao_arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-sintese-web.o: sessiond/sintese_web.c sessiond/sintese_web.h sessiond/apresentacao.h web/pesquisa.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

# Testes da resposta final de pesquisas web (fontes, extração de trechos,
# conferência da síntese do modelo, resposta extrativa): sem rede, sem modelo.
$(B)/teste-sintese-web.o: testes/unit/teste_sintese_web.c sessiond/sintese_web.h web/pesquisa.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-sintese-web: $(B)/teste-sintese-web.o $(B)/sessiond-sintese-web.o $(B)/sessiond-apresentacao.o $(B)/sessiond-web-pesquisa.o
	$(CC) $^ $(SESSIOND_LIBS) -lm -o $@

teste-sintese-web: $(B)/teste-sintese-web
	$(B)/teste-sintese-web

$(B)/sessiond-web-pesquisa.o: web/pesquisa.c web/pesquisa.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

# Arquivos do projeto (base da habilidade de codar): confinamento ao
# projeto, codificações, leitura/busca, prévia em diff, escrita com desfazer.
# uchardet (detector de codificação do Mozilla) é opcional: com ele, textos
# legados sem BOM (Shift_JIS, GB18030, Windows-1251...) são reconhecidos
# com muito mais acerto; sem ele, vale a heurística de projeto/arquivos.c.
UCHARDET_OK := $(shell pkg-config --exists uchardet && echo sim)
ifeq ($(UCHARDET_OK),sim)
PROJ_CFLAGS := -DLIA_COM_UCHARDET $(shell pkg-config --cflags uchardet)
PROJ_LIBS := $(shell pkg-config --libs uchardet)
endif

$(B)/sessiond-projeto-arquivos.o: projeto/arquivos.c projeto/arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) $(PROJ_CFLAGS) -c $< -o $@

$(B)/sessiond-intencao-arquivos.o: sessiond/intencao_arquivos.c sessiond/intencao_arquivos.h sessiond/agente.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-projeto-validacao.o: projeto/validacao.c projeto/validacao.h projeto/processo.h projeto/arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-coding.o: sessiond/coding.c sessiond/coding.h sessiond/intencao_arquivos.h projeto/arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-arvore.o: sessiond/arvore.c sessiond/arvore.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-arvore.o: testes/unit/teste_arvore.c sessiond/arvore.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-arvore: $(B)/teste-arvore.o $(B)/sessiond-arvore.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

# pipeline de dados de treino (trajetórias -> conjunto com manifesto), sem dependências
teste-treino:
	python3 -I testes/treino/teste_pipeline.py

# harness de avaliação: protocolo (daemon falso + caso curto real), limpeza de processos e runner fail-fast
teste-harness-avaliacao: sessiond
	python3 -I testes/avaliacao/teste_harness.py

# árvore (DAG) de tarefas: ciclos, alcance das evidências, promoção, orçamento
teste-arvore: $(B)/teste-arvore
	$(B)/teste-arvore

$(B)/sessiond-projeto-git.o: projeto/git.c projeto/git.h projeto/processo.h projeto/arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/sessiond-projeto-processo.o: projeto/processo.c projeto/processo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-processo.o: testes/unit/teste_processo.c projeto/processo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-processo: $(B)/teste-processo.o $(B)/sessiond-projeto-processo.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

# execução isolada (bubblewrap): argv literal, ambiente limpo, sem rede,
# limites, timeout, cancelamento
teste-processo: $(B)/teste-processo
	$(B)/teste-processo

$(B)/teste-validacao-git.o: testes/unit/teste_validacao_git.c projeto/validacao.h projeto/git.h projeto/processo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-validacao-git: $(B)/teste-validacao-git.o $(B)/sessiond-projeto-validacao.o $(B)/sessiond-projeto-git.o $(B)/sessiond-projeto-processo.o $(B)/sessiond-projeto-arquivos.o
	$(CC) $^ $(SESSIOND_LIBS) $(PROJ_LIBS) -o $@

# validação (build/testes) e Git num projeto temporário, tudo isolado
teste-validacao-git: $(B)/teste-validacao-git
	$(B)/teste-validacao-git

$(B)/teste-coding-unit.o: testes/unit/teste_coding.c sessiond/coding.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-coding-unit: $(B)/teste-coding-unit.o $(B)/sessiond-coding.o $(B)/sessiond-intencao-arquivos.o $(B)/sessiond-agente.o $(B)/sessiond-roteador.o $(B)/sessiond-projeto-arquivos.o
	$(CC) $^ $(SESSIOND_LIBS) $(PROJ_LIBS) -lm -o $@

# partes puras do ciclo de coding (sem daemon, sem modelo)
teste-coding-unit: $(B)/teste-coding-unit
	$(B)/teste-coding-unit

$(B)/sessiond-projeto-praticas.o: projeto/praticas.c projeto/praticas.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-praticas.o: testes/unit/teste_praticas.c projeto/praticas.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-praticas: $(B)/teste-praticas.o $(B)/sessiond-projeto-praticas.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

# catálogo de boas práticas: esquema, extensão por projeto, recuperação
teste-praticas: $(B)/teste-praticas
	$(B)/teste-praticas conhecimento/praticas/praticas.json

$(B)/teste-arquivos.o: testes/unit/teste_arquivos.c projeto/arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-arquivos: $(B)/teste-arquivos.o $(B)/sessiond-projeto-arquivos.o
	$(CC) $^ $(SESSIOND_LIBS) $(PROJ_LIBS) -o $@

teste-arquivos: $(B)/teste-arquivos
	$(B)/teste-arquivos

$(B)/teste-intencao-arquivos.o: testes/unit/teste_intencao_arquivos.c sessiond/intencao_arquivos.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-intencao-arquivos: $(B)/teste-intencao-arquivos.o $(B)/sessiond-intencao-arquivos.o $(B)/sessiond-agente.o $(B)/sessiond-roteador.o
	$(CC) $^ $(SESSIOND_LIBS) -lm -o $@

teste-intencao-arquivos: $(B)/teste-intencao-arquivos
	$(B)/teste-intencao-arquivos

# Backend experimental "lia_proprio" (CLI de mentira) e o modelo neural próprio (PyTorch, venv do projeto)
$(B)/teste-modelo-lia-proprio.o: testes/unit/teste_modelo_lia_proprio.c sessiond/modelo.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-modelo-lia-proprio: $(B)/teste-modelo-lia-proprio.o $(B)/sessiond-modelo-lia-proprio.o $(B)/sessiond-modelo-comum.o
	$(CC) $^ $(SESSIOND_LIBS) -lm -o $@

teste-modelo-proprio-backend: $(B)/teste-modelo-lia-proprio
	$(B)/teste-modelo-lia-proprio

# precisa do venv do projeto: python3 -m venv modelo-proprio/.venv && modelo-proprio/.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
teste-modelo-proprio:
	@test -x modelo-proprio/.venv/bin/python || { echo "teste-modelo-proprio: falta o venv modelo-proprio/.venv (ver docs/MODELO-PROPRIO.md); NÃO foi executado"; exit 2; }
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_modelo.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_reparo.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_gerador.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e4.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e5.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e6.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e7.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e8.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e9.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e10.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e11.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e11b.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e12.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e13.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e14.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e15.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e16.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e17.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e18.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e19.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e20.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e21.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e22.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e23.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e24.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e25.py
	modelo-proprio/.venv/bin/python testes/modelo_proprio/teste_e26.py

# Testes unitários do Agent Runtime v2 (plano, validação, verificador,
# replanejador, relatório): código puro, sem daemon nem modelo.
$(B)/teste-agente.o: testes/unit/teste_agente.c sessiond/agente.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-agente: $(B)/teste-agente.o $(B)/sessiond-agente.o $(B)/sessiond-roteador.o $(B)/sessiond-intencao-arquivos.o
	$(CC) $^ $(SESSIOND_LIBS) -lm -o $@

teste-agente: $(B)/teste-agente
	$(B)/teste-agente

# Testes unitários do roteador de intenção e da apresentação/fundamentação:
# código puro, sem daemon, sem modelo, sem rede.
$(B)/teste-roteador.o: testes/unit/teste_roteador.c sessiond/roteador.h sessiond/apresentacao.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-roteador: $(B)/teste-roteador.o $(B)/sessiond-roteador.o $(B)/sessiond-apresentacao.o
	$(CC) $^ $(SESSIOND_LIBS) -lm -o $@

teste-roteador: $(B)/teste-roteador
	$(B)/teste-roteador

$(B)/sessiond-pic-texto.o: runtime/texto.c runtime/lia.h | $(B)
	$(CC) $(SESSIOND_PIC_CFLAGS) -c $< -o $@

$(B)/sessiond-pic-sys.o: runtime/sys.c runtime/lia.h | $(B)
	$(CC) $(SESSIOND_PIC_CFLAGS) -c $< -o $@

$(B)/sessiond-pic-sistema.o: cli/sistema.c runtime/lia.h cli/cli.h | $(B)
	$(CC) $(SESSIOND_PIC_CFLAGS) -c $< -o $@

$(B)/sessiond-pic-ferramentas.o: cli/ferramentas.c runtime/lia.h cli/cli.h | $(B)
	$(CC) $(SESSIOND_PIC_CFLAGS) -c $< -o $@

$(B)/lia-sessiond: $(SESSIOND_OBJS)
	$(CC) $^ $(SESSIOND_LIBS) $(PROJ_LIBS) -lm -o $@

sessiond: $(B)/lia-sessiond

teste-sessiond: sessiond
	sh testes/integration/teste_sessiond_basico.sh

integration: sessiond gui
	sh testes/integration/teste_integracao.sh

teste-modelo: sessiond teste-roteador teste-agente
	sh testes/integration/teste_modelo.sh
	python3 -I testes/integration/teste_tarefa.py

$(B)/teste-cliente-ollama.o: testes/integration/teste_cliente_ollama.c sessiond/modelo.h ollama/cliente_ollama.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-cliente-ollama: $(B)/teste-cliente-ollama.o $(B)/sessiond-cliente-ollama.o $(B)/sessiond-modelo-ollama.o $(B)/sessiond-modelo-comum.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

teste-ollama: $(B)/teste-cliente-ollama
	sh testes/integration/teste_cliente_ollama.sh

$(B)/teste-cliente-llama-cpp.o: testes/integration/teste_cliente_llama_cpp.c sessiond/modelo.h ollama/cliente_llama_cpp.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/teste-cliente-llama-cpp: $(B)/teste-cliente-llama-cpp.o $(B)/sessiond-cliente-llama-cpp.o $(B)/sessiond-modelo-llama-cpp.o $(B)/sessiond-modelo-comum.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

teste-llama-cpp: $(B)/teste-cliente-llama-cpp
	sh testes/integration/teste_cliente_llama_cpp.sh

teste-web: sessiond
	sh testes/integration/teste_web.sh

# pesquisa web de ponta a ponta SEM rede (fixtures): consulta, aprovação,
# abertura das fontes, resposta conclusiva conferida, falhas e cancelamento
teste-web-resposta: sessiond chat teste-sintese-web
	python3 -I testes/integration/teste_web_resposta.py

# arquivos do projeto de ponta a ponta: leitura, prévia, aprovação,
# rejeição, arquivo alterado no meio, fora do projeto, .git/, desfazer, chat
teste-arquivos-projeto: sessiond chat teste-arquivos teste-intencao-arquivos
	python3 -I testes/integration/teste_arquivos_projeto.py

# fase 2 de coding: ciclo completo com modelo mock roteirizado, validação
# isolada, rejeições, repetição, limite de ciclos, checkpoint/retomada, Git
teste-coding: sessiond chat teste-processo teste-validacao-git teste-coding-unit teste-arvore
	python3 -I testes/integration/teste_coding.py

# fase 2b: projeto PHP de fixture (Git como pré-condição, pedido analítico,
# manifests Docker, arquivos sensíveis), sem rede, sem banco, sem LLM
teste-coding-php: sessiond
	python3 -I testes/integration/teste_coding_php.py

# ---------------------------------------------------------------------------
# lia-chat (chat/): primeiro cliente de chat interativo de terminal para o
# protocolo (docs/protocolo.md §9). Camada fina sobre gui/protocolo.c — não
# duplica a máquina de estados do protocolo nem a lógica do daemon; reaproveita
# diretamente os objetos de sessiond/modelo_*.c e ollama/cliente_ollama.c já
# compilados para "make sessiond" (mesmo probe de disponibilidade que o
# daemon usaria, nunca a aprovação/execução em si). PODE enviar 'aprovar'
# (desliga modo_leitura explicitamente) — é o próprio ponto desta CLI,
# diferente de lia-gui. O terminal interativo (região viva: status + linha de
# entrada, editor de linha próprio) é chat/terminal.c — sem libedit/readline.
$(B)/chat-terminal.o: chat/terminal.c chat/terminal.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/chat-lia-chat.o: chat/lia-chat.c chat/terminal.h gui/protocolo.h sessiond/modelo.h sessiond/prompt.h | $(B)
	$(CC) $(SESSIOND_CFLAGS) -c $< -o $@

$(B)/lia-chat: $(B)/chat-lia-chat.o $(B)/chat-terminal.o $(B)/sessiond-protocolo.o $(B)/sessiond-modelo-mock.o \
               $(B)/sessiond-modelo-ollama.o $(B)/sessiond-modelo-comum.o $(B)/sessiond-cliente-ollama.o \
               $(B)/sessiond-modelo-llama-cpp.o $(B)/sessiond-cliente-llama-cpp.o
	$(CC) $^ $(SESSIOND_LIBS) -o $@

chat: $(B)/lia-chat

teste-chat: chat sessiond
	sh testes/integration/teste_chat.sh
	python3 -I testes/integration/teste_chat_pty.py

chat-run: chat
	$(B)/lia-chat

.PHONY: teste-modelo-proprio teste-modelo-proprio-backend teste-harness-avaliacao teste-treino teste-arvore teste-web-resposta teste-sintese-web teste-arquivos teste-intencao-arquivos teste-arquivos-projeto teste-praticas teste-processo teste-validacao-git teste-coding-unit teste-coding teste-coding-php teste-agente teste-roteador all teste bench clean gui teste-gui gui-run gui-smoke sessiond teste-sessiond integration teste-modelo teste-ollama teste-llama-cpp teste-web chat teste-chat chat-run

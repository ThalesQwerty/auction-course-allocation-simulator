# Simulador — Leilão por Créditos

Motor de simulação e interface de configuração para o TCC *"Modelagem e
simulação computacional de mecanismos de leilão por créditos aplicadas à
matrícula universitária"* (UFBA, 2026).

> **A especificação do modelo está na [`Monografia.tex`](Monografia.tex)**, que
> é a fonte de verdade. Este arquivo cobre só como rodar e como o código está
> organizado.

Simula a matrícula de uma universidade ao longo de vários períodos letivos: o
usuário configura a grade de disciplinas e a população, a simulação gera os
alunos a partir de uma seed, roda as rodadas de alocação de cada período e
devolve as métricas. Os dois mecanismos — leilão por créditos e ordenação por
CR — rodam sobre o mesmo cenário, N vezes, com as mesmas seeds.

## Como rodar

```sh
cd Simulador
make install   # venv + dependências (só na primeira vez)
make dev       # API e interface no mesmo terminal; Ctrl+C derruba as duas
```

| Comando | O que faz |
| --- | --- |
| `make install` | venv e dependências do motor e da interface |
| `make dev` | API + interface juntas, com a saída prefixada por `[api]` e `[web]` |
| `make api` | só o servidor — `http://localhost:8000`, Swagger em `/docs` |
| `make web` | só a interface — `http://localhost:5173` |
| `make test` | suíte pytest |
| `make example` | cenário de exemplo no terminal |
| `make compare BANK=<db> WORKERS=3` | roda um banco de experimento fora do servidor |

No Windows os alvos delegam para `dev.ps1`, e funcionam igual chamados do
PowerShell, do `cmd` ou do Git Bash; no Mac, Linux e UNIX rodam no `sh`.

Um teste só, já que não há alvo no Makefile:

```sh
./.venv/Scripts/python.exe -m pytest tests/test_simulation.py::test_nome -v   # Windows
./.venv/bin/python -m pytest tests/test_simulation.py -k "trecho" -v          # Unix
```

Checagem de tipos do front: `cd web && npm run build`, que roda `tsc -b` antes
do Vite. Não há linter configurado.

### Quem roda o experimento

A execução **não acontece dentro da API**. `POST /experimentos` cria o banco e a
fila; quem a esvazia é um processo próprio, lançado com `Popen` a partir de um
snapshot do código em `resultados/.codigo/<hash>/`. O snapshot é pinado no
primeiro `rodar` e guardado no experimento, de modo que a retomada roda o código
de quando a execução começou. Quem está vivo se descobre por um **lock
exclusivo** ao lado do banco, e é ele que autoriza a limpeza das linhas parciais
de uma execução interrompida.

A mesma fila roda do terminal, sem o servidor aberto:

```sh
python -m leilao.cli --bank resultados/experimento-20261127-032737.db --workers 3
```

`--workers` é quantas simulações correm ao mesmo tempo dentro de um experimento,
e o teto é a **memória livre, não o número de núcleos**: cada worker pede o pico
do processo Python e o do `cbc.exe` ao mesmo tempo, e as simulações picam
juntas. `--workers 1` roda em linha, e é como se depura uma simulação que falha.

## Organização do código

Três camadas no motor (`src/leilao/`):

- **`equations/`** — uma conta por arquivo, uma função pura por conta, sem
  importar nada do resto do motor. O `__init__.py` é o índice de importação; o
  mapa de cada arquivo para a equação da monografia ainda não existe.
- **`auction.py`, `wdp_solver.py`, `entities.py`, `ranking.py`** — uma rodada
  isolada: lances, alocação por PLI, preço e consumo, sem saber o que é aluno,
  nota ou grade. A linha de base por CR aloca por ordenação gulosa
  (`serial_dictatorship`), com a mesma assinatura.
- **`simulation/`, `config.py`, `population.py`, `behavior.py`,
  `availability.py`, `grading.py`, `metrics.py`** — a matrícula multi-período:
  `setup` sorteia, `period`/`rounds`/`closing` rodam, `snapshots`/`reports`
  recortam. `comparison.py` roda o mesmo cenário em cada braço de `ARMS`.

Em volta:

- **`store/`** — o banco de um experimento. O motor não sabe que ele existe:
  `run_simulation` aceita um `on_period` e entrega cada período fechado, e quem
  grava é o `store`, de modo que nada se acumula no worker. Ali moram
  `connection.py` (pragmas, migrações e a triagem do cabeçalho), `lock.py` e
  `snapshot.py`.
- **`steps.py`** — o andamento. `run_simulation` aceita também um `on_step` e
  anuncia cada fase; o `StepTracker` imprime uma linha por fase e grava a
  porcentagem que a tela mostra. O teto é
  `simulações × períodos × (rodadas × 2 + 1)`.

### API

Cada experimento é um **banco SQLite** em `resultados/experimento-<carimbo>.db`
(git-ignored, pasta em `LEILAO_RESULTS_DIR`), endereçado pelo nome do arquivo.
Apagar é `unlink`. Como há um experimento por arquivo, a tabela `experimento`
não tem identidade e nada carrega o id dela.

| Rota | O que faz |
| --- | --- |
| `GET /experimentos` | a lista, com o progresso de cada um. **Não escreve**: tria pelo cabeçalho do arquivo e abre em `mode=ro` |
| `POST /experimentos` | cria o banco e a fila de simulações, **sem rodar** |
| `PATCH .../{nome}?rotulo=` | troca o rótulo; o arquivo não se renomeia |
| `GET .../{nome}` | o estado de cada simulação |
| `GET .../{nome}/resultado` | o cabeçalho com que a tela abre |
| `POST .../{nome}/rodar` | põe na fila; serve de começo e de retomada |
| `POST .../{nome}/pausar` | termina a seed em voo nos dois braços e para, sem perder trabalho |
| `POST .../{nome}/interromper` | mata o processo agora e descarta a simulação em voo |
| `POST .../{nome}/refazer?workers=` | devolve à fila o que falhou ou estourou, apagando as linhas parciais |
| `POST .../{nome}/estender?seeds=&workers=` | acrescenta seeds ao mesmo banco, continuando da última |
| `DELETE .../{nome}` | apaga o arquivo |
| `/playground` | a única rota fora dos experimentos |

Há **um escalonador só**, uma thread na API, e ele nunca lança o segundo
experimento antes de o primeiro sair. A ordem mora na coluna `fila_em` de cada
banco, e enfileirado é estado derivado: `pendente` com `fila_em` preenchido.
Quantas simulações correm em paralelo sai da coluna `workers`, que `refazer` e
`estender` reescrevem.

**A tela só desenha.** Cada visualização é uma consulta que já devolve o
resultado pronto, sem transformação de dado no navegador:

| Rota | O que devolve |
| --- | --- |
| `GET .../series?eixo=&cortes=` | a série por período, recortada em faixas pelo SQL, com mediana e interquartil por braço |
| `GET .../curva?eixo=&pontos=` | a métrica sobre CR final ou intensidade de demanda, em faixas de quantil com bordas comuns aos dois braços |
| `GET .../caixas` | os cinco números de cada caixa, o pareamento contra a linha de base e uma linha por seed |
| `GET .../discussao?figura=` | uma das figuras predefinidas, em painéis de `(x, y)`; `GET /figuras` lista os nomes |

A seção de histórico tem quatro consultas estreitas e abre pelo índice:
`traco/alunos` e `traco/disciplinas` (uma linha por aluno medido ou por
disciplina da oferta), `traco/aluno/{aluno}` e `traco/disciplina/{disciplina}`
(o histórico de um sujeito). Todas aceitam `?braco=&seed=`.

A unidade de recuperação é a **simulação**, o par (braço, seed): como ela é
determinística, perder uma custa só o tempo dela, e por isso não há checkpoint
dentro de uma. O worker grava no fechamento de cada período, de modo que a
memória não cresce com o horizonte; `rodando` num processo que não está mais
vivo é a interrupção, e a retomada apaga essas linhas e refaz.

O que se guarda é o que o **mecanismo decidiu**. O que saiu da seed — população,
interesse, disponibilidade, seletividade, quantis de nota — volta chamando
`simulation.setup.prepare()` sozinho, em 5,6 s contra 51 s de simulação, e por
isso não ocupa o banco.

### Interface

`web/src/` é React + Vite + Recharts. `types.ts` **espelha** `api/schemas.py`:
mudou um, mude o outro. `presets.ts` traz a grade e o cenário padrão;
`equations/` repete em TS as contas que a tela precisa fazer sozinha, com a
mesma regra de função pura; `charts/` embrulha o Recharts; `tables/` tem a
tabela que ordena, filtra e pagina; `trace/` é a seção de histórico, em dois
níveis — o índice e o histórico de um sujeito.

Em `http://localhost:5173`, a barra lateral tem **Configurar** (o formulário do
cenário), **Grade** (a oferta desenhada), **Submochila** (a decisão de um aluno,
passo a passo) e a lista de **Execuções**, cada uma identificada por data e
hora.

## Convenções de código

- Uma conta por arquivo em `equations/`, função pura, sem estado.
- Tudo em português: código, docstrings, interface, mensagens de commit.
- **Sem especificação em comentário.** Docstring curta ou nenhuma; a
  justificativa de uma regra mora na monografia. Comentário só onde a intenção
  não for inferível por um programador experiente.
- No formulário, todo `input[type=number]` precisa de
  `(valor − min) % step === 0`. O `min` é a **base** da escada do stepper, não
  só um piso de validação.

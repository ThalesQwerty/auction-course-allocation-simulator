# Simulador — Leilão por Créditos

Motor de simulação e interface de configuração para o TCC *"Modelagem e
simulação computacional de mecanismos de leilão por créditos aplicadas à
matrícula universitária"* (UFBA, 2026).

> **A especificação do modelo não está aqui.** A fonte de verdade é a
> [`Monografia.tex`](Monografia.tex): o que cada mecanismo faz, como as notas,
> o interesse e a disponibilidade são gerados, o que cada métrica mede e por
> quê. Este arquivo cobre só como rodar e como o código está organizado.

Simula a matrícula de uma universidade ao longo de vários períodos letivos: o
usuário configura a grade de disciplinas e a população, e a simulação gera os
alunos a partir de uma seed, roda as rodadas de alocação de cada período e
devolve as métricas. São dois mecanismos sobre o mesmo cenário, o leilão por
créditos e a ordenação por CR, e o experimento roda ambos N vezes com as mesmas
seeds.

## Como rodar

```sh
cd Simulador
make install   # venv + dependências do motor e da interface (só na primeira vez)
make dev       # sobe tudo
```

`make dev` roda a API e a interface no mesmo terminal, com a saída prefixada
por `[api]` e `[web]`; `Ctrl+C` derruba as duas.

| Comando | O que faz |
| --- | --- |
| `make dev` | API + interface juntas |
| `make api` | só o servidor — `http://localhost:8000`, Swagger em `/docs` |
| `make web` | só a interface — `http://localhost:5173` |
| `make test` | suíte pytest |
| `make example` | cenário de exemplo direto no terminal |
| `make compare` | roda um banco de experimento fora do servidor, ver abaixo |
| `make install` | venv e dependências |

No Windows os alvos delegam para o PowerShell (`dev.ps1`), então funcionam
igual chamados do PowerShell, do `cmd` ou do Git Bash. No Mac, Linux e UNIX os
mesmos alvos rodam no `sh`; o `make install` cria o venv com o `python3` do
`PATH`.

Um teste só, já que não há alvo no Makefile:

```sh
./.venv/Scripts/python.exe -m pytest tests/test_simulation.py::test_nome -v   # Windows
./.venv/bin/python -m pytest tests/test_simulation.py -k "trecho" -v          # Unix
```

Checagem de tipos do front: `cd web && npm run build`, que roda `tsc -b` antes
do Vite. Não há linter configurado.

### Quem roda o experimento

A execução **não acontece dentro da API**. Quem cria o banco é o `POST
/experimentos`; quem o esvazia é um processo próprio, que a API lança com
`Popen` e que roda de uma cópia do código. No Windows o filho sobrevive ao
`--reload` do uvicorn e continua morrendo no `Ctrl+C` do `make dev`.

A mesma porta serve ao terminal, e é como se roda um experimento de horas sem
o servidor aberto:

```sh
python -m leilao.cli --bank resultados/experimento-20261127-032737.db --workers 3
```

O processo roda de um **snapshot do código**, em `resultados/.codigo/<hash>/`,
e o experimento guarda o hash. O snapshot é pinado no primeiro `rodar`: a
retomada de janeiro roda o código de janeiro, e não o de agora. Sem isso,
pausar, editar um arquivo e retomar produziria um experimento de dois códigos
— o que atinge "dois mecanismos, um cenário" sem deixar rastro.

Quem está vivo se descobre por um **lock exclusivo** ao lado do banco: se a API
consegue tomá-lo, ninguém está rodando. É o que autoriza a limpeza das linhas
parciais de uma execução interrompida; pid sozinho mente por reuso de pid.

`--workers` é quantas simulações correm ao mesmo tempo **dentro de uma
experimento**, e o teto é a **memória livre, não o número de núcleos**: cada
worker pede o pico do processo Python e o do `cbc.exe` ao mesmo tempo, e como
as simulações começam juntas elas picam juntas. Se a máquina começar a paginar,
o lote deixa de terminar. `--workers 1` roda em linha, e é como se depura uma
simulação que falha.

## Organização do código

Três camadas no motor (`src/leilao/`):

**`equations/`** — uma conta por arquivo, uma função pura por conta, sem
importar nada do resto do motor. O `__init__.py` é só o índice de importação; o
mapa de cada arquivo para a equação da monografia ainda não existe.

**`auction.py`, `wdp_solver.py`, `entities.py`, `ranking.py`** — uma rodada
isolada: lances, alocação por PLI, preço e consumo. Não sabem o que é aluno,
nota ou grade. A linha de base por CR aloca por ordenação gulosa
(`serial_dictatorship`), com a mesma assinatura.

**`simulation/`, `config.py`, `population.py`, `behavior.py`, `availability.py`,
`grading.py`, `metrics.py`** — a matrícula multi-período: `setup` sorteia,
`period`/`rounds`/`closing` rodam, `snapshots`/`reports` recortam.
`comparison.py` roda o mesmo cenário em cada braço de `ARMS`, N vezes.

**`store/`** — o banco de um experimento. O motor não sabe que ele existe:
`run_simulation` aceita um `on_period` e entrega cada período fechado, e quem
grava é o `store`. Assim nada se acumula no worker, que era o teto de memória
do `--workers`. Ali também moram `connection.py` (pragmas, migrações e a
triagem do cabeçalho), `lock.py` (quem está vivo) e `snapshot.py` (a cópia do
código que cada experimento roda).

**`steps.py`** — o andamento. `run_simulation` aceita também um `on_step` e
anuncia cada fase; o `StepTracker` conta, imprime uma linha por fase no terminal
e grava quantos passos a simulação já deu, que é a porcentagem que a tela
mostra. O teto, que a criação do experimento já sabe, é
`simulações × períodos × (rodadas × 2 + 1)`.

### API e interface

Cada experimento é um **banco SQLite** em `resultados/experimento-<carimbo>.db`
(git-ignored, pasta em `LEILAO_RESULTS_DIR`), endereçado pelo nome do arquivo.
Apagar é `unlink`. Como há um experimento por arquivo, a tabela `experimento`
não tem identidade e nada carrega o id dela.

- `GET /experimentos` — a lista, com o progresso de cada uma. **Não escreve**:
  a triagem é o cabeçalho do arquivo e a abertura é `mode=ro`
- `POST /experimentos` — cria o banco e a fila de simulações, **sem rodar**
- `PATCH /experimentos/{nome}?rotulo=` — troca o nome; o arquivo não se renomeia
- `GET /experimentos/{nome}` — o estado de cada simulação
- `GET /experimentos/{nome}/resultado` — o cabeçalho com que a tela abre
- `POST /experimentos/{nome}/rodar` — põe na fila; serve de começo e de retomada
- `POST /experimentos/{nome}/pausar` — termina a seed em voo nos dois braços e
  para. Não perde trabalho
- `POST /experimentos/{nome}/interromper` — mata o processo agora e descarta a
  simulação em voo. A seed que já fechou do outro lado continua fechada
- `POST /experimentos/{nome}/refazer?workers=` — devolve à fila o que falhou ou
  estourou, apagando as linhas parciais, e enfileira
- `POST /experimentos/{nome}/estender?seeds=&workers=` — acrescenta seeds ao
  mesmo banco, continuando da última, e enfileira
- `DELETE /experimentos/{nome}` — apaga o arquivo
- `/playground` continua, e é a única rota fora dos experimentos

Há **um escalonador só**, uma thread na API, e ele nunca lança a segunda
experimento antes de o primeiro sair. A ordem mora em cada banco, na coluna
`fila_em`, e não num índice central: o arquivo continua sendo o experimento.
Enfileirada é estado derivado — `pendente` com `fila_em` preenchido. Quantas
simulações correm em paralelo sai da coluna `workers` do banco, e `refazer` e
`estender` a reescrevem: o número que coube numa máquina pode não caber na
outra.

**A tela só desenha.** Cada visualização é uma consulta que já devolve o
resultado pronto, e não há transformação de dado no navegador:

- `GET /experimentos/{nome}/series?eixo=&cortes=` — a série por período,
  recortada em faixas pelo SQL, com mediana e interquartil por braço
- `GET /experimentos/{nome}/curva?eixo=&pontos=` — a métrica sobre CR final ou
  intensidade de demanda, em faixas de quantil com bordas comuns aos dois braços
- `GET /experimentos/{nome}/caixas` — os cinco números de cada caixa, o
  pareamento contra a linha de base e uma linha por seed
- `GET /experimentos/{nome}/discussao?figura=` — uma das figuras predefinidas,
  em painéis de `(x, y)` já reduzidos; `GET /figuras` lista os nomes aceitos

A seção de histórico tem quatro consultas estreitas, duas de índice e duas de
detalhe, e abre pelo índice:

- `GET /experimentos/{nome}/traco/alunos?braco=&seed=` — uma linha por aluno
  medido daquela simulação
- `GET /experimentos/{nome}/traco/disciplinas?braco=&seed=` — uma linha por
  disciplina da oferta
- `GET /experimentos/{nome}/traco/aluno/{aluno}?braco=&seed=` — o histórico de um
  aluno, sem os períodos em que ele não pediu nada
- `GET /experimentos/{nome}/traco/disciplina/{disciplina}?braco=&seed=` — o
  histórico de uma disciplina: o período, as turmas dela e quem pediu

A unidade de recuperação é a **simulação**, o par (braço, seed): como ela é
determinística, perder uma custa só o tempo dela, e por isso não há checkpoint
dentro de uma. O worker grava no fechamento de cada período, de modo que a
memória não cresce com o horizonte; `rodando` num processo que não está mais
vivo é a interrupção, e a retomada apaga essas linhas e refaz.

O que se guarda é o que o **mecanismo decidiu**. O que saiu da seed — população,
interesse, disponibilidade, seletividade, quantis de nota — volta chamando
`simulation.setup.prepare()` sozinho, em 5,6 s contra 51 s de simulação, e por
isso não ocupa o banco.

`web/src/` é React + Vite + Recharts. `types.ts` **espelha** `api/schemas.py`:
mudou um, mude o outro. `presets.ts` traz a grade e o cenário padrão;
`equations/` repete em TS as contas que a tela precisa fazer sozinha, com a
mesma regra de função pura; `charts/` embrulha o Recharts; `tables/` tem a
tabela de dados que ordena, filtra e pagina; `trace/` é a seção de histórico, em
dois níveis — o índice de alunos ou de disciplinas e o histórico de um sujeito.

### Usando a interface

Em `http://localhost:5173`, a barra lateral tem **Configurar** (o formulário do
cenário), **Grade** (a oferta desenhada), **Submochila** (a decisão de um
aluno, passo a passo) e a lista de **Execuções** já feitas, cada uma
identificada por data e hora.

## Convenções de código

- Uma conta por arquivo em `equations/`, função pura, sem estado.
- Tudo em português: código, docstrings, interface, mensagens de commit.
- **Sem especificação em comentário.** Docstring curta ou nenhuma; a
  justificativa de uma regra mora na monografia. Comentário só onde a intenção
  não for inferível por um programador experiente.
- No formulário, todo `input[type=number]` precisa de
  `(valor − min) % step === 0`. O `min` é a **base** da escada do stepper, não
  só um piso de validação.

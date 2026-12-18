# Simulador — Leilão por Créditos

Motor de simulação e interface do TCC *"Modelagem e simulação computacional de
mecanismo de leilão por créditos aplicadas à matrícula universitária"* (UFBA,
2026). Simula a matrícula de uma universidade sintética ao longo de vários
períodos letivos: configura-se a grade e a população, a seed sorteia os alunos,
e o mesmo cenário roda nos dois mecanismos, leilão por créditos e ordenação por
CR, sobre as mesmas sementes.

A especificação do modelo está na [`Monografia.tex`](Monografia.tex), que é a
fonte de verdade. Este arquivo cobre instalação, uso e organização do código.

## Instalação

Requer Python 3.11 ou superior e Node.js.

```sh
cd Simulador
make install
```

## Uso

| Comando | O que faz |
| --- | --- |
| `make dev` | API e interface juntas; `Ctrl+C` derruba as duas |
| `make api` | só a API, em `http://localhost:8000`, com Swagger em `/docs` |
| `make web` | só a interface, em `http://localhost:5173` |
| `make test` | suíte pytest |
| `make example` | cenário de exemplo no terminal |
| `make compare BANK=<arquivo.db> WORKERS=3` | roda um experimento fora do servidor |

No Windows os alvos delegam para `dev.ps1` e funcionam no PowerShell, no `cmd`
e no Git Bash; nos demais sistemas rodam no `sh`.

Um teste isolado, para o qual não há alvo:

```sh
./.venv/Scripts/python.exe -m pytest tests/test_simulation.py::test_nome -v   # Windows
./.venv/bin/python -m pytest tests/test_simulation.py -k "trecho" -v          # Unix
```

A checagem de tipos do front é `cd web && npm run build`, que roda `tsc -b`
antes do Vite. Não há linter configurado.

## Interface

A barra lateral tem **Configurar**, o formulário do cenário; **Grade**, a oferta
desenhada; **Submochila**, a decisão de um aluno passo a passo; e a lista dos
experimentos gravados.

Criar um experimento não o executa: o formulário grava o banco e a fila, e o
botão de rodar enfileira, de modo que a execução pode ser pausada e retomada, e
uma execução de horas não depende da janela aberta. A tela do experimento
acompanha o andamento e, ao fim, traz as séries por período ou por faixa de
quantil, as caixas pareadas por semente, as figuras da discussão e o histórico
de um aluno ou de uma disciplina.

## Resultados dos experimentos

Os bancos dos experimentos da monografia estão no Drive:

<https://drive.google.com/drive/folders/13F-C434_Tn78FNgKmqRkXxzUKj-ktKVw>

É um arquivo `.db` por experimento, nomeado pelo rótulo com que ele aparece na
monografia. Para abrir um deles, baixe o arquivo e mova-o para a pasta
`resultados/` na raiz do projeto, criando-a se ainda não existir. A interface
varre a pasta e passa a listar o experimento, com todas as visualizações
disponíveis sem rodar simulação alguma.

## Organização do código

Três camadas no motor (`src/leilao/`):

- `equations/`: uma conta por arquivo, função pura, sem importar o resto do
  motor.
- `auction.py`, `wdp_solver.py`, `entities.py`, `ranking.py`: uma rodada
  isolada, com lances, alocação, preço e consumo, sem saber o que é aluno, nota
  ou grade. A linha de base por CR ocupa o mesmo lugar, com a mesma assinatura.
- `simulation/`, `config.py`, `population.py`, `behavior.py`, `grading.py`,
  `metrics.py`: a matrícula multi-período. `comparison.py` roda o mesmo cenário
  em cada braço, N vezes, com as mesmas sementes.

Em volta, `store/` é o banco de um experimento, um arquivo SQLite por execução
em `resultados/`, e `api/` é o servidor FastAPI que a interface consome. O motor
não sabe que o banco existe: `run_simulation` recebe um `on_period` e entrega
cada período fechado, e quem grava é o `store`. A execução também não mora na
API: um escalonador lança um processo por vez, apontado para um snapshot do
código pinado no primeiro `rodar`, de modo que a retomada roda o código de
quando a execução começou.

`web/src/` é React, Vite e Recharts. A tela só desenha, visto que cada
visualização é uma consulta que já devolve o resultado pronto. `types.ts`
espelha `api/schemas.py`: mudou um, mude o outro.

## Convenções

- Uma conta por arquivo em `equations/`, função pura, sem estado.
- Tudo em português: código, docstrings, interface e mensagens de commit.
- Sem especificação em comentário. A justificativa de uma regra mora na
  monografia.
- No formulário, todo `input[type=number]` precisa de
  `(valor − min) % step === 0`, e o `min` é a base da escada do stepper.

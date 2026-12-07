
export interface DisciplineInput {
  name: string;
   /** Turmas ofertadas */
  classes: number;
  hours: number; // w_x — carga horária
  unlocks: string[];
   /** Matrícula garantida de quem ingressa */
  entry: boolean;
   /** Optativa: não desbloqueia nada, não é de entrada, e concluir não exige aprovar em cada uma — exige somar `elective_hours` entre as aprovadas */
  elective?: boolean;
  /** Flutuação própria do gosto por esta disciplina; ausente cai na do cenário */
  fluctuation?: number;
}

/** Nome de uma coorte: o grupo que ingressou naquele período (coorte 3 = quem entrou no período 3, esteja ele hoje em que semestre estiver) */
export const cohortLabel = (entryPeriod: number): string =>
  `Coorte ${entryPeriod}`;

/** A distribuição de **disponibilidade** da população, uma só */
export interface AvailabilityShape {
  /** σ das horas; a média sai dele e da chance de alcançar W_a */
  hours_sd: number;
  full_load_rate: number; // em (0, 1)
}

export interface Scenario {
  disciplines: DisciplineInput[];
   /** Alunos por turma */
  class_size: number;
   /** P_apr — a probabilidade de a nota alcançar `min_grade` */
  approval_rate: number;
   /** σ — o desvio padrão das notas */
  grade_sd: number;
   /** ω — o ganho por repetição */
  repetition_gain: number;
  availability: AvailabilityShape;
  /** Desvio do abalo que o quantil da disponibilidade sofre a cada período */
  availability_fluctuation: number;
  selectivity_mean: number;
  selectivity_sigma: number;
  selectivity_fluctuation: number;
  /** A log-normal do interesse por **horário**, a segunda metade do produto que forma o interesse por turma */
  schedule_mean: number;
  schedule_sigma: number;
  schedule_fluctuation: number;
   /** Os pontos de corte das faixas, um eixo por grandeza */
  grade_cuts: number[];
  demand_cuts: number[];
  slots: number;
  /** A log-normal do interesse por **disciplina** */
  interest_mean: number;
  interest_sigma: number; // > 0
  interest_fluctuation: number;
  max_hours: number;
   /** R — períodos para concluir */
  max_residence: number;
   /** c — coortes consecutivas observadas a partir do período de jubilamento */
  measured_cohorts?: number;
   /** A seed da primeira simulação do experimento; as seguintes contam de 1 em 1 a partir dela */
  first_seed: number;
   /** Quantos ingressantes entram em **cada turma de disciplina de entrada**, no máximo `class_size` */
  students_per_entry_class: number;
  rounds: number; // |R|
  min_grade: number; // n_apr
   /** X — carga horária optativa exigida para concluir, somada entre as optativas aprovadas */
  elective_hours: number;
  min_credits: number; // C_min — orçamento mínimo do período
  max_credits: number | null; // C_max — orçamento máximo do período
   /** Teto de tempo de uma alocação, em minutos; nulo desliga. A simulação que o estourar é descartada, e com ela a seed nos dois braços */
  allocation_time_limit_min?: number | null;
  seed: number;
}

/** Os dois mecanismos de alocação comparados pelo trabalho */
export type Mechanism = "credits" | "ranking";

/** Os modelos comparados, na ordem do caminho — que é também a ordem do eixo, da legenda e das cores */
interface ArmDescription {
  key: string;
  label: string;
   /** Qual miolo de rodada este braço usa — o que decide se há lance e saldo a mostrar */
  mechanism: Mechanism;
   /** Rótulo curto: em espaço apertado cabe pouco, e o nome inteiro fica na legenda */
  short: string;
   /** `strokeDasharray` do traçado — a dimensão que separa os modelos em todo gráfico, já que a cor pertence ao recorte */
  dash: string;
  hint: string;
}

/** Os **dois modelos comparados**, na ordem do eixo */
export const COMPARISON_ARMS: ArmDescription[] = [
  {
    key: "ranking_greedy",
    label: "Ordenação por CR",
    mechanism: "ranking",
    short: "CR",
    dash: "1 3",
    hint: "a linha de base: matrícula por histórico. Os alunos entram em ordem decrescente de CR e cada um leva o que quer, na própria ordem de preferência, enquanto houver vaga e carga — eqs. (49)-(50). Ordinal: a alocação usa só a ordem, nunca a magnitude. Descartar não custa nada aqui — não há moeda a perder",
  },
  {
    key: "credits_return",
    label: "Leilão com PLI",
    mechanism: "credits",
    short: "Leilão",
    dash: "",
    hint: "o modelo proposto (Seção 7.1): o aluno reparte um orçamento de créditos em lances por disciplina, um PLI resolve a alocação e o segundo preço cobra. O saldo atravessa o período (eq. 36) e o f_γ da eq. (34) o alimenta — round(nota/10 · k · preço) do que pagou, de modo que a vaga só rende mais do que custou com nota bem acima da de corte. É a única fonte de mérito do leilão, e quem descarta não recupera nada",
  },
];

/** Os degraus do caminho, que **não** rodam por padrão */
export const ABLATION_ARMS: ArmDescription[] = [
  {
    key: "credits_greedy",
    label: "Bidding points",
    mechanism: "credits",
    short: "Bidding points",
    dash: "1 3",
    hint: "o mecanismo de pontos das business schools (Sönmez & Ünver 2010): lances repartidos de um orçamento, atendidos em ordem decrescente. Ordinal como o CR — o que muda é só a mensagem, que passa a ser um número por disciplina em vez de um por aluno",
  },
  {
    key: "credits_ilp",
    label: "Leilão igualitário",
    mechanism: "credits",
    short: "Igualitário",
    dash: "7 4",
    hint: "o mesmo leilão, com o orçamento fixo: todo aluno abre todo período com C_min, nada atravessa o período e o f_γ da eq. (34) fica desligado (k = 0). Separa o que a moeda compra do que o acúmulo compra. Saiu do padrão em 19/11/2026, quando o trabalho passou a comparar dois modelos",
  },
];

export const armLabel = (key: string): string =>
  [...COMPARISON_ARMS, ...ABLATION_ARMS].find((arm) => arm.key === key)?.label ?? key;

export const armShort = (key: string): string =>
  [...COMPARISON_ARMS, ...ABLATION_ARMS].find((arm) => arm.key === key)?.short ?? key;

/** Umo experimento: o mesmo cenário rodado em cada modelo, N vezes */
export interface CompareRequest extends Omit<Scenario, "seed"> {
  runs: number; // N
   /** Quais braços rodar, pelas chaves de `COMPARISON_ARMS` */
  arms: string[];
   /** Quantas simulações ao mesmo tempo. Ausente nos cenários salvos antes do campo existir */
  workers?: number;
}

export const MAX_COMPARISON_RUNS = 100;

/** Quantos workers esta máquina admite. Quem sabe é o servidor, não o front */
export interface Capacity {
  workers_max: number;
  workers_padrao: number;
}

/** O que vale enquanto o servidor não respondeu: um worker, que sempre cabe */
export const WORKERS_FALLBACK = 1;

/** As linhas cruas de uma simulação: uma posição por (aluno medido, período medido).

    É daqui que a interface recorta as faixas. `grade_average` e `demand` dão o
    rótulo da faixa; `won` é o peso de `mean_round`, porque r̄ do recorte é a média
    das rodadas **por vaga concedida**. */
/** Os recortes **espaciais** da tela de experimento — as cores das linhas */
export type CutAxis =
  | "overall"
  | "grade_average"
  | "demand"
   /** Só existe no leilão: no `ranking` o braço não produz o eixo, e a série dele não vem na resposta */
  | "credits";

export type Band = [number, number, number];

/** Um grupo de um recorte, reduzido entre as seeds ponto a ponto da régua */
export interface GroupBands {
  group: string;
   /** O ponto da régua: período, idade ou coorte, conforme o `ruler` do eixo */
  x?: number[];
  period?: number[];
  n: number[];
  values: Record<string, (Band | null)[]>;
}

/** As visualizações, prontas para desenhar: a API já fez a transformação.

    `series` é a série por período recortada em faixas, com mediana e interquartil
    **entre as seeds**; `curve` é a métrica sobre uma grandeza de vida inteira em
    faixas de quantil, com o interquartil **entre alunos**; `boxes` é o eixo X
    colapsado numa caixa por (braço, métrica) sobre as seeds. A tela não calcula
    nada disso. */
export interface SeriesPayload {
  axis: CutAxis;
   /** Os nomes das faixas, na ordem da legenda */
  groups: string[];
  arms: Record<string, GroupBands[]>;
}

export interface CurvePoint {
  x: number;
  q1: number;
  median: number;
  q3: number;
  n: number;
}

export interface CurvePayload {
  axis: "grade_average" | "demand";
  bins: number;
   /** braço → métrica → os pontos da curva */
  arms: Record<string, Record<string, CurvePoint[]>>;
}

export interface BoxStats {
   /** Em quantas seeds este braço ficou acima da linha de base, par a par */
  paired?: { up: number; comparable: number } | null;
  min: number;
  q1: number;
  median: number;
  q3: number;
  max: number;
  n: number;
}

export interface SeedRow {
  arm: string;
  seed: number;
  periods: number;
  graduates: number;
  [metric: string]: number | string | null;
}

export interface BoxesPayload {
  baseline: string;
   /** Uma linha por (braço, seed), para a tabela do rodapé */
  seeds: SeedRow[];
   /** braço → métrica → a caixa */
  arms: Record<string, Record<string, BoxStats>>;
}

/** Um experimento em banco, como `/experimentos` o devolve. O `cenario` vem como JSON em texto, do jeito que está gravado */
export interface ComparisonHead {
  nome: string;
  bytes: number;
   /** Se algum processo está de fato rodando este experimento, pelo lock ao lado do banco */
  vivo: boolean;
  rotulo: string | null;
  criada_em: string;
  iniciada_em: string | null;
  terminada_em: string | null;
  duracao_ms: number | null;
  estado: "pendente" | "rodando" | "pausada" | "concluida" | "falhou";
  cenario: string;
  seeds: number;
  bracos: string[];
  coorte_medida: number | null;
  rodadas_teto: number;
   /** Passos já dados e o teto deles. O teto é nulo nos experimentos criadas antes da conta existir */
  etapas: number;
  etapas_total: number | null;
   /** Quando entrou na fila. `pendente` com `fila_em` é o estado **enfileirada** */
  fila_em: string | null;
   /** Início do trecho corrente: é o que faz o relógio sobreviver ao F5 */
  trecho_em: string | null;
   /** O snapshot de código que este experimento roda, pinado no primeiro `rodar` */
  codigo_hash: string | null;
   /** Quantas simulações em paralelo. Nulo nos bancos anteriores à versão 8 */
  workers: number | null;
  erro: string | null;
  pendentes: number;
  rodando: number;
  concluidas: number;
  falhas: number;
  estouros: number;
}

/** O cabeçalho com o estado de cada simulação: o que a tela consulta para acompanhar */
export interface ComparisonState extends ComparisonHead {
  simulacoes: {
    id: number;
    braco: string;
    seed: number;
    estado: "pendente" | "rodando" | "concluida" | "falhou" | "estourou";
    tentativas: number;
    iniciada_em: string | null;
    terminada_em: string | null;
    duracao_ms: number | null;
    periodos: number | null;
    etapas: number;
    erro: string | null;
    periodos_gravados: number;
  }[];
}

/** Os seis estados de uma solicitação, em **média por aluno** */
export interface RequestStates {
  not_eligible: number;
  not_requested: number;
   /** Pediu e não foi atendido */
  refused: number;
  discarded: number;
  failed: number;
  approved: number;
}

/** Rodada de `won_round` quando a vaga não veio de rodada nenhuma: é a matrícula garantida do ingressante, concedida antes de o leilão abrir */
export const GUARANTEED_ROUND = 0;

/** O que aconteceu com uma disciplina que o aluno quis num período */
export interface RequestRecord {
  discipline: string;
  utility: number; // ũ_{a,x}^(t) — a utilidade, não o interesse
  bids: number[]; // créditos apostados em cada rodada
   /** Rodada em que obteve a vaga; `null` = indeferida */
  won_round: number | null;
  paid: number; // eq. (27)
   /** Obteve a vaga e não cursou: a disponibilidade do período não comportou */
  discarded: boolean;
  attempt: number | null;
  grade: number | null; // eq. (33)
  approved: boolean;
  returned: number; // γ_{a,x} — créditos devolvidos por ela, eq. (34)
}

export interface StudentPeriodRecord {
  period: number;
  credits_start: number;
  credits_spent: number;
  credits_returned: number; // Σγ do período — eq. (35)
  credits_end: number;
  satisfaction: number; // psi_a^(t) — eq. (51)
  grade_average: number; // CR no início do período — eq. (49)
  approved_hours: number;
  enrolled_hours: number;
   /** Carga que ele de fato cursou e o teto que a disponibilidade lhe deu: `retained_hours <= effective_load`, e o vão para `enrolled_hours` é o que ele largou */
  retained_hours: number;
  effective_load: number;
  requests: RequestRecord[];
  graduated: boolean;
}

export interface StudentHistory {
  student_id: string;
  periods: StudentPeriodRecord[];
}

export interface PlaygroundRequest {
  mechanism: Mechanism;
  rounds: number;
  seed: number;
  min_grade: number;
  approval_rate: number;
  grade_sd: number;
  classes: { name: string; discipline: string; seats: number; hours: number }[];
  students: {
    id: string;
    credits: number;
    cr: number;
    max_hours: number;
    utilities: Record<string, number>;
    eligible: string[];
    availability?: number;
    selectivity: number;
  }[];
}

export interface PlaygroundRoundStudent {
  id: string;
  bids: Record<string, number>;
  utilities: Record<string, number>;
  won: string[];
  remaining_hours: number;
  remaining_credits: number | null;
}

export interface PlaygroundRound {
  number: number;
  prices: Record<string, number> | null;
  students: PlaygroundRoundStudent[];
}

export interface PlaygroundClosing {
  student_id: string;
  load: number | null;
  retained: string[];
  discarded: string[];
}

export interface PlaygroundResponse {
  rounds: PlaygroundRound[];
  closing: PlaygroundClosing[];
  grades: { student_id: string; name: string; grade: number }[];
}

/** w = j − 1: a pré-população acaba quando a universidade enche, e a primeira coorte observada ingressa em t = j */
export const warmupOf = (config: HorizonLike): number =>
  Math.max(config.max_residence - 1, 0);

/** c, com o padrão de uma coorte quando o cenário não o declara */
export const cohortsOf = (config: HorizonLike): number =>
  config.measured_cohorts ?? 1;

interface HorizonLike {
  max_residence: number;
  measured_cohorts?: number;
}

/** |L| = 2·(j − 1) + c */
export const horizonFor = (config: HorizonLike): number =>
  warmupOf(config) + cohortsOf(config) + config.max_residence - 1;

/** Os seis estados de uma solicitação, na ordem lógica: do que rendeu aula ao que nem estava em jogo. Declarada aqui uma vez, e lida pelo chip e pelo comparador de tabela */
export const OUTCOMES = [
  "aprovada",
  "reprovada",
  "descartada",
  "indeferida",
  "não solicitada",
  "não elegível",
] as const;

export type OutcomeLabel = (typeof OUTCOMES)[number];

/** Uma linha do índice de alunos: a coorte medida de uma simulação */
export interface StudentIndexRow {
  aluno: string;
  nome: string;
  ingresso: number;
   /** Períodos em que ele participou da matrícula */
  periodos: number;
  cr: number | null;
   /** Intensidade de demanda: disciplinas pedidas ÷ elegíveis com turma aberta, na média dos períodos dele. Nula nos bancos anteriores aos dois contadores */
  intensidade: number | null;
  carga_aprovada: number;
  matriculas: number;
  aprovacoes: number;
  satisfacao: number | null;
  rodada_media: number | null;
   /** Carga efetiva média, em horas */
  disponibilidade: number | null;
   /** Nulos no braço por CR, onde não há crédito */
  creditos_fim: number | null;
  creditos_gasto: number | null;
  saida: "formado" | "jubilado";
  saida_periodo: number | null;
}

export interface StudentIndexPayload {
  braco: string;
  seed: number;
  simulacao: number;
   /** A carga das obrigatórias, que é o denominador das horas aprovadas */
  carga_obrigatoria: number;
  alunos: StudentIndexRow[];
}

/** Uma linha do índice de disciplinas. `pedidos` e `demanda_por_vaga` contam todo mundo, medido ou de fundo; `nota_media` só a coorte medida */
export interface DisciplineIndexRow {
  disciplina: string;
  nivel: number | null;
  optativa: boolean;
  carga: number;
  turmas: number;
  vagas: number;
  pedidos: number | null;
  demanda_por_vaga: number | null;
  preenchimento: number | null;
  preco_medio: number | null;
  nota_media: number | null;
  aprovacoes: number;
  descartes: number;
}

export interface DisciplineIndexPayload {
  braco: string;
  seed: number;
  simulacao: number;
  disciplinas: DisciplineIndexRow[];
}

/** Uma solicitação gravada: o que aconteceu com uma **turma** que o aluno quis */
export interface RequestRow {
  turma: string;
  disciplina: string;
  utilidade: number;
   /** Créditos apostados em cada rodada; vazio onde não houve lance */
  lances: number[];
  rodada_ganha: number | null;
  pago: number;
  descartada: boolean;
  tentativa: number | null;
  nota: number | null;
  aprovada: boolean;
  retorno: number;
}

export interface StudentPeriodRow {
  periodo: number;
  cr: number;
  satisfacao: number;
  aproveitamento: number | null;
  progresso: number;
  rodada_media: number | null;
  vagas: number;
  carga_obtida: number;
  carga_cursada: number;
  carga_aprovada: number;
  carga_efetiva: number;
  creditos_inicio: number | null;
  creditos_gasto: number | null;
  creditos_retorno: number | null;
  creditos_fim: number | null;
  disciplinas_elegiveis: number | null;
  disciplinas_pedidas: number | null;
  solicitacoes: RequestRow[];
}

/** O histórico de um aluno: só os períodos em que ele pediu algo */
export interface StudentTracePayload {
  aluno: StudentIndexRow;
  carga_obrigatoria: number;
  periodos: StudentPeriodRow[];
}

export interface ClassPeriodRow {
  periodo: number;
  turma: string;
  horario: string;
  vagas: number;
  preenchidas: number;
  concedidas: number;
  pedidos: number;
  aprovacoes: number;
  descartes: number;
  preco_medio: number | null;
}

export interface DisciplineBidRow extends RequestRow {
  aluno: string;
  nome: string;
  ingresso: number;
  cr: number | null;
}

export interface DisciplinePeriodRow {
  periodo: number;
  resumo: {
    vagas: number;
    preenchidas: number;
    concedidas: number;
    pedidos: number;
    aprovacoes: number;
    descartes: number;
  };
  turmas: ClassPeriodRow[];
  solicitacoes: DisciplineBidRow[];
}

/** O histórico de uma disciplina: só os períodos em que alguém pediu alguma turma dela */
export interface DisciplineTracePayload {
  disciplina: DisciplineIndexRow;
  turmas: { turma: string; horario: string; vagas: number }[];
  periodos: DisciplinePeriodRow[];
}

/** Uma figura predefinida da discussao: espelha `store/discussion.py` */
export interface DiscussionSeries {
  rotulo: string;
  braco: string | null;
  pontos: [number, number][];
}

export interface DiscussionPanel {
  titulo: string;
  y: string;
  series: DiscussionSeries[];
}

export interface DiscussionPayload {
  figura: string;
  titulo: string;
  /** O nome do eixo X, comum a todos os paineis */
  x: string;
  paineis: DiscussionPanel[];
}

/** Os nomes que `GET /experimentos/{nome}/discussao?figura=` aceita */
export const DISCUSSION_FIGURES = [
  { key: "coorte", label: "Coortes observadas", zero: true },
  { key: "ingresso", label: "CR de ingresso", zero: false },
  { key: "seletividade", label: "Seletividade", zero: false },
  { key: "aquisicao", label: "Aquisição de vagas", zero: false },
  { key: "creditos", label: "Economia de créditos", zero: false },
  { key: "carga", label: "Carga aprovada", zero: false },
] as const;

export type DiscussionFigure = (typeof DISCUSSION_FIGURES)[number]["key"];

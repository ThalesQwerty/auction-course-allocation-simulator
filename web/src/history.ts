import { entryClasses, withUnlocks } from "./curriculum";
import { cohortSize } from "./equations";
import { defaultScenario } from "./presets";
import { COMPARISON_ARMS, cohortsOf, horizonFor, warmupOf } from "./types";
import type {
  CompareRequest,
  ComparisonHead,
  Scenario,
} from "./types";

/** Uma execução da lista: o que a API devolve sem o resultado, que é o que a barra lateral precisa */
export interface HistoryEntry {
   /** O nome do arquivo, que endereça `/experimentos/{nome}` */
  id: string;
  at: string; // ISO 8601
  config: CompareRequest;
  bytes: number;
   /** O nome que o usuário deu. Sem ele, a tela cai na data de criação */
  label: string | null;
  state: ComparisonHead["estado"];
   /** Preenchido só enquanto `state` é `pendente`: é o que distingue enfileirada de criada */
  queuedAt: string | null;
  done: number;
  failed: number;
  pending: number;
   /** Passos dados e o teto deles. O teto é nulo nos bancos anteriores à conta existir */
  steps: number;
  stepsTotal: number | null;
   /** `rodando` sem ninguém vivo é execução interrompida, não execução */
  alive: boolean;
}

/** Um experimento aberto: a da lista, com o que o cabeçalho do banco acrescenta */
export interface ComparisonRun extends HistoryEntry {
   /** Quantas seeds cada braço rodou */
  seeds: number;
   /** Os braços que este experimento de fato rodou */
  arms: string[];
   /** O relógio do experimento inteiro, somados os trechos entre pausas; nulo enquanto não fecha */
  durationMs: number | null;
}

/** Os nomes de antes de 04/11/2026, quando "utilidade" se partiu em duas palavras: **interesse** é o sorteio que σ e a flutuação governam e que o histograma retrata; **utilidade** é ele visto pelo histórico do aluno */
const INTEREST_RENAMES = [
  ["utility_sigma", "interest_sigma"],
  ["utility_distribution", "interest_distribution"],
] as const;

/** Chaves que saíram do cenário. A estabilidade não se converte em flutuação (uma era o quanto da âncora permanecia, a outra é o desvio do abalo), nem os cortes da reserva nos da intensidade de demanda: a reserva vivia nos milésimos e a intensidade cobre [0, 1] inteiro */
const RETIRED_KEYS = [
  "reserve_cuts",
  "selectivity_median",
  "utility_stability",
  "interest_stability",
  "availability_stability",
];

/** Troca as chaves antigas pelas de `INTEREST_RENAMES` */
export function withInterestNames<T extends object>(record: T): T {
  const migrated = { ...record } as Record<string, unknown>;
  for (const [old, current] of INTEREST_RENAMES) {
    if (!(old in migrated)) continue;
    if (migrated[current] === undefined) migrated[current] = migrated[old];
    delete migrated[old];
  }
  return migrated as T;
}

/** Os campos de interesse de um **cenário** gravado antes de 04/11/2026: as chaves novas (`withInterestNames`) e o μ, que não existia */
export function migrateInterest<T extends object>(config: T): T {
  const migrated = withInterestNames(config) as Record<string, unknown>;
  if (typeof migrated.interest_mean !== "number") migrated.interest_mean = 0;
  for (const key of RETIRED_KEYS) delete migrated[key];
  return migrated as T;
}

/** O cenário de uma execução gravada antes de 31/10/2026, traduzido para os campos de hoje */
function migrateScenario<T extends Record<string, unknown>>(config: T): T {
  const migrated = migrateInterest(config);
  const campos = migrated as Record<string, unknown>;
  if (typeof campos.min_credits !== "number") {
    campos.min_credits =
      typeof campos.base_credits === "number" ? campos.base_credits : 12;
    delete campos.base_credits;
  }
  delete campos.return_multiplier;
  delete campos.exclusion_refund_rate;
  if (typeof campos.slots !== "number") {
    const dia = typeof campos.day_slots === "number" ? campos.day_slots : 12;
    const noite = typeof campos.night_slots === "number" ? campos.night_slots : 6;
    campos.slots = dia + noite;
  }
  delete campos.day_slots;
  delete campos.night_slots;
  delete campos.routine_profiles;
  delete campos.class_difficulty_levels;
  if (typeof campos.observation_periods !== "number") {
    const entradas =
      typeof campos.entry_periods === "number" ? campos.entry_periods : 8;
    campos.observation_periods = Math.max(1, entradas);
  }
  delete campos.entry_periods;
  if (typeof campos.students_per_entry_class !== "number") {
    campos.students_per_entry_class = defaultScenario().students_per_entry_class;
  }
  delete campos.students_per_period;
  return migrated;
}

/** Um experimento em banco, traduzido para a barra lateral */
export function entryFromComparison(head: ComparisonHead): HistoryEntry {
  return {
    id: head.nome,
    bytes: head.bytes,
    at: head.criada_em,
    label: head.rotulo,
    config: migrateConfig(JSON.parse(head.cenario)),
    state: head.estado,
    queuedAt: head.fila_em,
    done: head.concluidas,
    failed: head.falhas + head.estouros,
    pending: head.pendentes + head.rodando,
    steps: head.etapas,
    stepsTotal: head.etapas_total,
    alive: head.vivo,
  };
}

/** Um experimento em banco, traduzido para a tela de resultados */
export function runFromComparison(head: ComparisonHead): ComparisonRun {
  return {
    ...entryFromComparison(head),
    seeds: head.seeds,
    arms: head.bracos,
    durationMs: head.duracao_ms,
  };
}

/** O cenário gravado, nos campos de hoje */
function migrateConfig(config: CompareRequest): CompareRequest {
  return migrateScenario({
    ...config,
    disciplines: withUnlocks(config.disciplines ?? []),
  });
}

export function formatRunDate(at: string): string {
  const date = new Date(at);
  return date.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** `##:## min`, ou `#h ##:## min` a partir de uma hora */
export function formatRunSpan(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1_000));
  const hours = Math.floor(total / 3_600);
  const minutes = Math.floor((total % 3_600) / 60);
  const seconds = total % 60;
  const relogio = `${String(minutes).padStart(2, "0")}:${String(
    seconds
  ).padStart(2, "0")} min`;
  return hours > 0 ? `${hours}h ${relogio}` : relogio;
}

const numero = (value: number) => value.toLocaleString("pt-BR");

/** Escreve a parte só se o cenário gravado trouxer o campo: execução antiga não tem todos, e inventar número seria relatar o que não rodou */
const se = (
  value: number | undefined,
  write: (value: number) => string
): string | null => (typeof value === "number" ? write(value) : null);

function describeScenario(config: Scenario | CompareRequest): string {
  const { rounds, disciplines } = config;
  const partes = [
    se(config.max_residence, (residencia) => {
      const periodos = `${horizonFor(config)} períodos`;
      if (residencia <= 0) return periodos;
      const coortes = cohortsOf(config);
      return (
        `${periodos} (${warmupOf(config)} de aquecimento, ` +
        `${coortes === 1 ? "1 coorte" : `${coortes} coortes`})`
      );
    }),
    se(rounds, (value) => (value === 1 ? "1 rodada" : `${value} rodadas`)),
  ].filter((parte): parte is string => parte !== null);

  const populacao = [
    `${disciplines?.length ?? 0} disciplinas`,
    se(
      config.students_per_entry_class !== undefined && config.max_residence
        ? cohortSize(config.students_per_entry_class, entryClasses(disciplines)) *
            config.max_residence
        : undefined,
      (value) => `${value} alunos`
    ),
    se(config.approval_rate, (value) => `aprova ${numero(Math.round(value * 100))}%`),
    se(config.availability?.hours_sd, (value) => `carga σ ${numero(value)} h`),
    se(
      config.selectivity_mean,
      (value) =>
        `seletividade ${value.toLocaleString("pt-BR", { maximumFractionDigits: 2 })}`
    ),
    se(config.interest_sigma, (value) => `interesse σ ${numero(value)}`),
  ].filter((parte): parte is string => parte !== null);

  return `${partes.join(" × ")} · ${populacao.join(" · ")}`;
}

export function describeComparison(run: HistoryEntry): string {
  const arms = run.config.arms?.length ?? COMPARISON_ARMS.length;
  return `${run.config.runs} seeds × ${arms} ${
    arms === 1 ? "modelo" : "modelos"
  } · ${describeScenario(run.config)}`;
}

export const describeEntry = describeComparison;


/** Quanto do experimento já rodou, pelos passos ou, sem o teto, pelas seeds */
function shareOf(entry: HistoryEntry): number | null {
  if (entry.stepsTotal) return Math.min(1, entry.steps / entry.stepsTotal);
  const total = entry.done + entry.failed + entry.pending;
  return total ? entry.done / total : null;
}

/** O estado do experimento, com o tom em que a barra lateral o escreve */
export interface Status {
  texto: string;
  tom: "andando" | "pausado" | "falho" | "espera" | "neutro";
}

/** O estado no lugar do subtítulo. Nulo no concluído: ali não há o que dizer */
export function statusOf(entry: HistoryEntry): Status | null {
  switch (entry.state) {
    case "pendente":
      return entry.queuedAt
        ? { texto: "em espera", tom: "espera" }
        : { texto: "criado", tom: "neutro" };
    case "rodando": {
      if (!entry.alive) return { texto: "interrompido", tom: "falho" };
      const parte = shareOf(entry);
      return {
        texto:
          parte === null
            ? "em progresso"
            : `em progresso, ${Math.floor(parte * 100)}%`,
        tom: "andando",
      };
    }
    case "pausada":
      return { texto: "pausado", tom: "pausado" };
    case "concluida":
      // A fila esvaziar não quer dizer que tudo deu certo: o estado do
      // experimento é da fila, e a falha mora em cada simulação.
      return entry.failed
        ? { texto: `${entry.failed} falharam`, tom: "falho" }
        : null;
    case "falhou":
      return { texto: "falhou", tom: "falho" };
  }
}

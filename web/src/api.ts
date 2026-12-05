import type {
  BoxesPayload,
  Capacity,
  ComparisonHead,
  ComparisonState,
  CompareRequest,
  CurvePayload,
  DiscussionPayload,
  DisciplineIndexPayload,
  DisciplineTracePayload,
  SeriesPayload,
  StudentIndexPayload,
  StudentTracePayload,
  PlaygroundRequest,
  PlaygroundResponse,
} from "./types";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";


export async function playground(request: PlaygroundRequest): Promise<PlaygroundResponse> {
  return post("/playground", request);
}

/** Quantos workers a máquina do servidor admite, que é o teto do formulário */
export async function capacity(): Promise<Capacity> {
  return request("/health");
}

/** Os experimentos, da mais recente para a mais antiga */
export async function listComparisons(): Promise<ComparisonHead[]> {
  return request("/experimentos");
}

/** Cria o experimento e a fila. **Não roda nada** */
export async function createComparison(
  scenario: CompareRequest,
  label?: string
): Promise<ComparisonState> {
  const query = label ? `?rotulo=${encodeURIComponent(label)}` : "";
  return post(`/experimentos${query}`, scenario);
}

/** Põe na fila. O escalonador lança um experimento por vez, na ordem dela */
export async function runComparison(name: string): Promise<ComparisonState> {
  return post(`/experimentos/${encodeURIComponent(name)}/rodar`, {});
}

/** Pede a pausa: termina a seed em voo nos dois braços e para. Não perde trabalho */
export async function pauseComparison(name: string): Promise<ComparisonState> {
  return post(`/experimentos/${encodeURIComponent(name)}/pausar`, {});
}

/** Mata o processo agora, descartando a simulação em voo. Pede confirmação na tela */
export async function interruptComparison(name: string): Promise<ComparisonState> {
  return post(`/experimentos/${encodeURIComponent(name)}/interromper`, {});
}

/** Devolve à fila o que falhou ou estourou e enfileira de novo. Sem `workers`, mantém quantos o experimento já rodava */
export async function retryComparison(
  name: string,
  workers?: number
): Promise<ComparisonState> {
  const query = workers ? `?workers=${workers}` : "";
  return post(`/experimentos/${encodeURIComponent(name)}/refazer${query}`, {});
}

/** Acrescenta seeds ao mesmo banco, continuando da última, e enfileira */
export async function extendComparison(
  name: string,
  seeds: number,
  workers?: number
): Promise<ComparisonState> {
  const query = new URLSearchParams({ seeds: String(seeds) });
  if (workers) query.set("workers", String(workers));
  return post(`/experimentos/${encodeURIComponent(name)}/estender?${query}`, {});
}

/** Troca o rótulo. O arquivo continua sendo o endereço do experimento */
export async function relabelComparison(
  name: string,
  label: string
): Promise<ComparisonState> {
  const query = label ? `?rotulo=${encodeURIComponent(label)}` : "";
  return patch(`/experimentos/${encodeURIComponent(name)}${query}`);
}

/** O cabeçalho e o estado de cada simulação */
export async function comparisonState(name: string): Promise<ComparisonState> {
  return request(`/experimentos/${encodeURIComponent(name)}`);
}

/** O cenário e o cabeçalho. As visualizações têm rota própria */
export async function comparisonResult(name: string): Promise<ComparisonHead> {
  return request(`/experimentos/${encodeURIComponent(name)}/resultado`);
}

/** A série por período, já recortada em faixas e reduzida entre as seeds */
export async function comparisonSeries(
  name: string,
  axis: string,
  cuts: number[]
): Promise<SeriesPayload> {
  const query = new URLSearchParams({ eixo: axis, cortes: cuts.join(",") });
  return request(`/experimentos/${encodeURIComponent(name)}/series?${query}`);
}

/** A métrica sobre uma grandeza de vida inteira, em faixas de quantil */
export async function comparisonCurve(
  name: string,
  axis: string,
  bins: number
): Promise<CurvePayload> {
  const query = new URLSearchParams({ eixo: axis, pontos: String(bins) });
  return request(`/experimentos/${encodeURIComponent(name)}/curva?${query}`);
}

/** O índice da coorte medida: uma linha por aluno, pronta para a tabela */
export async function studentIndex(
  name: string,
  arm: string,
  seed: number
): Promise<StudentIndexPayload> {
  return request(
    `/experimentos/${encodeURIComponent(name)}/traco/alunos?${address(arm, seed)}`
  );
}

/** O índice da oferta: uma linha por disciplina, não por turma */
export async function disciplineIndex(
  name: string,
  arm: string,
  seed: number
): Promise<DisciplineIndexPayload> {
  return request(
    `/experimentos/${encodeURIComponent(name)}/traco/disciplinas?${address(arm, seed)}`
  );
}

/** O histórico de um aluno, sem os períodos em que ele não pediu nada */
export async function studentTrace(
  name: string,
  student: string,
  arm: string,
  seed: number
): Promise<StudentTracePayload> {
  return request(
    `/experimentos/${encodeURIComponent(name)}/traco/aluno/${encodeURIComponent(
      student
    )}?${address(arm, seed)}`
  );
}

/** O histórico de uma disciplina: o período, as turmas dela e quem pediu */
export async function disciplineTrace(
  name: string,
  discipline: string,
  arm: string,
  seed: number
): Promise<DisciplineTracePayload> {
  return request(
    `/experimentos/${encodeURIComponent(name)}/traco/disciplina/${encodeURIComponent(
      discipline
    )}?${address(arm, seed)}`
  );
}

const address = (arm: string, seed: number) =>
  new URLSearchParams({ braco: arm, seed: String(seed) });

/** O eixo X colapsado: uma caixa por (braço, métrica) sobre as seeds */
/** Uma figura predefinida da discussao, ja reduzida pelo SQL */
export async function comparisonDiscussion(
  name: string,
  figure: string
): Promise<DiscussionPayload> {
  const query = new URLSearchParams({ figura: figure });
  return request(`/experimentos/${encodeURIComponent(name)}/discussao?${query}`);
}

export async function comparisonBoxes(name: string): Promise<BoxesPayload> {
  return request(`/experimentos/${encodeURIComponent(name)}/caixas`);
}

export async function deleteComparison(name: string): Promise<void> {
  await request(`/experimentos/${encodeURIComponent(name)}`, { method: "DELETE" });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, init);
  if (!response.ok) throw new Error(await detailOf(response));
  return response.status === 204
    ? (undefined as T)
    : (response.json() as Promise<T>);
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await detailOf(response));
  return response.json() as Promise<T>;
}

async function detailOf(response: Response): Promise<string> {
  try {
    const payload = await response.json();
    return typeof payload.detail === "string"
      ? payload.detail
      : JSON.stringify(payload.detail);
  } catch {
    return response.statusText;
  }
}

async function patch<T>(path: string): Promise<T> {
  return request(path, { method: "PATCH" });
}

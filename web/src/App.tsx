import { useEffect, useRef, useState } from "react";
import {
  capacity,
  comparisonResult,
  comparisonState,
  createComparison,
  deleteComparison,
  extendComparison,
  interruptComparison,
  pauseComparison,
  relabelComparison,
  listComparisons,
  retryComparison,
  runComparison,
} from "./api";
import { Comparison } from "./Comparison";
import { Config } from "./Config";
import { choosePreset, editConfig, initialChoice, PresetChoice } from "./presets";
import {
  loadSavedPresets,
  saveSavedPresets,
  upsertSavedPreset,
} from "./savedPresets";
import type { RunSettings } from "./savedPresets";
import {
  entryFromComparison,
  formatRunDate,
  HistoryEntry,
  runFromComparison,
} from "./history";
import type { ComparisonRun } from "./history";
import { GradeGraph } from "./GradeGraph";
import { createPlaygroundDraft, Playground, PlaygroundDraft } from "./Playground";
import { RunProgress, RunningSimulation } from "./RunProgress";
import { Sidebar, View } from "./Sidebar";
import { armShort, COMPARISON_ARMS, WORKERS_FALLBACK } from "./types";
import type { ComparisonState } from "./types";

/** De quanto em quanto se pergunta à API como vai o experimento */
const POLL_MS = 5_000;

/** As simulações que este trecho ainda vai rodar, na ordem em que a fila as
 * reivindica (`ORDER BY seed, braco`).
 *
 * É o conjunto do **trecho corrente**, não o do experimento: refazer o que
 * falhou põe duas simulações na fila de um banco de sessenta, e dizer "1 de 60"
 * ali descreveria uma execução que já aconteceu. Quem marca o trecho é
 * `trecho_em`, e o que começou depois dele pertence a este. A comparação é
 * truncada ao segundo porque `iniciada_em` só tem essa casa, e sem truncar a
 * simulação reivindicada no mesmo segundo da retomada sairia da conta ao fechar. */
function queueNow(state: ComparisonState) {
  const since = state.trecho_em
    ? Math.floor(Date.parse(state.trecho_em) / 1_000) * 1_000
    : null;
  const thisStretch = (s: ComparisonState["simulacoes"][number]) =>
    s.estado !== "concluida" ||
    (since !== null && s.iniciada_em !== null && Date.parse(s.iniciada_em) >= since);
  return state.simulacoes
    .filter(thisStretch)
    .sort((a, b) => a.seed - b.seed || a.braco.localeCompare(b.braco));
}

/** Uma linha por simulação em voo: com vários workers há mais de uma ao mesmo tempo */
function simulationsNow(state: ComparisonState): RunningSimulation[] {
  const queue = queueNow(state);
  const ceiling = state.etapas_total
    ? state.etapas_total / state.simulacoes.length
    : 0;
  return queue
    .map((s, index) => ({ ...s, position: index + 1 }))
    .filter((s) => s.estado === "rodando")
    .map((s) => ({
      arm: s.braco,
      seed: s.seed,
      position: s.position,
      queued: queue.length,
      share: ceiling ? Math.min(1, s.etapas / ceiling) : 0,
    }));
}

/** O andamento de um experimento, ou nulo quando não há o que acompanhar:
 * rodando, na fila e pausado têm card; criado, concluído e falho não */
function progressOf(state: ComparisonState): RunProgress | null {
  const enfileirado = state.estado === "pendente" && state.fila_em !== null;
  const acompanha =
    state.estado === "rodando" || state.estado === "pausada" || enfileirado;
  if (!acompanha) return null;
  return {
    name: state.nome,
    done: state.concluidas + state.falhas + state.estouros,
    total: state.simulacoes.length,
    share: state.etapas_total ? state.etapas / state.etapas_total : null,
    elapsedMs: state.duracao_ms ?? 0,
    runningSince: state.trecho_em ? Date.parse(state.trecho_em) : null,
    paused: state.estado === "pausada",
    running: simulationsNow(state),
  };
}


export default function App() {
  const [choice, setChoice] = useState<PresetChoice>(initialChoice);
  const [saved, setSaved] = useState(loadSavedPresets);
  const config = choice.config;
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [opened, setOpened] = useState<ComparisonRun | null>(null);
  const [view, setView] = useState<View>({ kind: "config" });
  const [playground, setPlayground] = useState<PlaygroundDraft | null>(null);
  const [name, setName] = useState("");
  const [runs, setRuns] = useState(20);
  const [workers, setWorkers] = useState(WORKERS_FALLBACK);
  const [maxWorkers, setMaxWorkers] = useState(WORKERS_FALLBACK);
  const [arms, setArms] = useState<string[]>(() => COMPARISON_ARMS.map((arm) => arm.key));
   /** Trava do envio: dois cliques seguidos criariam dois experimentos */
  const creating = useRef(false);
   /** Como vai o experimento **aberto**: o que a API respondeu na última consulta */
  const [progress, setProgress] = useState<RunProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    refreshHistory().catch((e) => {
      if (alive) setError((e as Error).message);
    });
    // O teto de workers é da máquina do servidor, então é ela quem o diz.
    capacity()
      .then(({ workers_max, workers_padrao }) => {
        if (!alive) return;
        setMaxWorkers(workers_max);
        setWorkers((atual) =>
          atual === WORKERS_FALLBACK ? workers_padrao : atual
        );
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  // A sidebar desenha a lista, e o estado dela muda sozinho enquanto algo roda:
  // sem este pulso ela congela no que foi lido da última vez. Para quando nada
  // está vivo, porque aí não há o que mudar.
  const algoVivo = history.some(
    (entry) =>
      entry.state === "rodando" ||
      (entry.state === "pendente" && entry.queuedAt !== null)
  );

  useEffect(() => {
    if (!algoVivo) return;
    const pulso = setInterval(() => {
      refreshHistory().catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(pulso);
  }, [algoVivo]);

  const openId = view.kind === "run" ? view.id : null;

   /** Pergunta como vai um experimento e refaz o card. Uma falha espera o pulso */
  async function syncProgress(id: string) {
    try {
      setProgress(progressOf(await comparisonState(id)));
    } catch {
      return;
    }
  }

  // O andamento é do experimento **aberto**, não do que esta aba lançou: a fila
  // é do servidor, e segue sem a tela.
  useEffect(() => {
    if (openId === null) {
      setProgress(null);
      return;
    }
    void syncProgress(openId);
    const pulso = setInterval(() => void syncProgress(openId), POLL_MS);
    return () => clearInterval(pulso);
  }, [openId]);

  useEffect(() => {
    if (view.kind !== "run" || opened?.id === view.id) return;
    const name = view.id;
    let alive = true;
    setOpened(null);
    comparisonResult(name)
      .then((head) => {
        if (alive) setOpened(runFromComparison(head));
      })
      .catch((e) => {
        if (!alive) return;
        setError((e as Error).message);
        navigate({ kind: "config" });
      });
    return () => {
      alive = false;
    };
  }, [view, opened?.id]);

  async function refreshHistory(): Promise<HistoryEntry[]> {
    const listed = (await listComparisons()).map(entryFromComparison);
    setHistory(listed);
    return listed;
  }

  function navigate(next: View) {
    setView(next);
    setMenuOpen(false);
  }

   /** Cria o experimento, põe na fila e abre a tela dele. **Não espera**: quem
    * roda é o escalonador, e a tela só acompanha */
  async function handleRun() {
    if (creating.current) return;
    creating.current = true;
    setError(null);
    try {
      const { seed: _seed, ...scenario } = config;
      const request = { ...scenario, runs, arms, workers };
      const criada = await createComparison(request, name.trim() || undefined);
      await runComparison(criada.nome);
      await refreshHistory();
      navigate({ kind: "run", id: criada.nome });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      creating.current = false;
    }
  }

   /** Pausa: termina a seed em voo nos dois braços. Não perde trabalho, não pergunta */
  async function handlePause(id: string) {
    setError(null);
    try {
      await pauseComparison(id);
      await syncProgress(id);
      await refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    }
  }

   /** Retomar é entrar na fila de novo: o que já fechou fica, e o laço refaz o resto */
  async function handleResume(id: string) {
    setError(null);
    try {
      await runComparison(id);
      await syncProgress(id);
      await refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    }
  }

   /** Relê o experimento aberto. A fila mudou, e o cabeçalho dela com ela */
  async function reopen(id: string) {
    setOpened(runFromComparison(await comparisonResult(id)));
    await syncProgress(id);
    await refreshHistory();
  }

   /** Refazer o que falhou: o que concluiu fica, e o experimento volta à fila */
  async function handleRetry(id: string, workers: number) {
    setError(null);
    try {
      await retryComparison(id, workers);
      await reopen(id);
    } catch (e) {
      setError((e as Error).message);
    }
  }

   /** Estender acrescenta seeds ao mesmo banco, continuando da última */
  async function handleExtend(id: string, seeds: number, workers: number) {
    setError(null);
    try {
      await extendComparison(id, seeds, workers);
      await reopen(id);
    } catch (e) {
      setError((e as Error).message);
    }
  }

   /** Interromper descarta a simulação em voo, e por isso pergunta antes */
  async function handleInterrupt(id: string) {
    const andando = progress?.running ?? [];
    const perdida = andando.length
      ? andando.map((s) => `${armShort(s.arm)} (seed ${s.seed})`).join(" e ")
      : "o que está em voo";
    if (!confirm(`Interromper agora descarta ${perdida}. O resto do que já fechou fica.`))
      return;
    setError(null);
    try {
      await interruptComparison(id);
      await syncProgress(id);
      await refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleRelabel(id: string, current: string | null) {
    const nome = prompt("Nome do experimento", current ?? "");
    if (nome === null) return;
    setError(null);
    try {
      await relabelComparison(id, nome.trim());
      await refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function handleDelete(id: string) {
    const entry = history.find((e) => e.id === id);
    if (!entry) return;
    if (
      !confirm(
        `Apagar a execução de ${formatRunDate(entry.at)}? Ela sai do disco, e a ação não pode ser desfeita.`
      )
    )
      return;
    await discard([id]);
  }

   /** Apaga do disco e refaz a lista. Uma falha não impede as demais */
  async function discard(names: string[]) {
    setError(null);
    const done = await Promise.allSettled(names.map(deleteComparison));
    const failed = done.filter((entry) => entry.status === "rejected");
    if (failed.length) {
      setError(
        `${failed.length} de ${names.length} não foram apagadas: ${
          (failed[0] as PromiseRejectedResult).reason?.message
        }`
      );
    }
    await refreshHistory().catch((e) => setError((e as Error).message));
    if (view.kind === "run" && names.includes(view.id)) {
      setOpened(null);
      navigate({ kind: "config" });
    }
  }

   /** O que o cenário salvo guarda além do cenário; o que ele não trouxer fica como está */
  function applyRunSettings({ runs: count, arms: chosen, workers: quantos }: RunSettings) {
    if (typeof count === "number") setRuns(count);
    if (chosen?.length) setArms(chosen);
    if (typeof quantos === "number") setWorkers(quantos);
  }

   /** Volta ao formulário com o cenário de uma execução carregado */
  function reuseConfig(entry: HistoryEntry) {
    const { runs: count, arms: chosen, workers: quantos, ...scenario } = entry.config;
    setChoice((c) => editConfig(c, { ...c.config, ...scenario }));
    setName(entry.label ?? "");
    setRuns(count);
    setArms(chosen ?? COMPARISON_ARMS.map((arm) => arm.key));
    setWorkers(quantos ?? maxWorkers);
    setError(null);
    navigate({ kind: "config" });
  }


  const current = view.kind === "run" && opened?.id === view.id ? opened : undefined;
  const showConfig = view.kind === "config";

  return (
    <div className={`shell ${menuOpen ? "menu-open" : ""}`}>
      <button className="menu-toggle" onClick={() => setMenuOpen((open) => !open)} aria-expanded={menuOpen}>
        {menuOpen ? "fechar" : "menu"}
      </button>

      <Sidebar
        view={view}
        history={history}
        onNavigate={navigate}
        onDelete={handleDelete}
        onRelabel={handleRelabel}
      />

      <main className="main wide">
        {error && (
          <div className="error-banner" role="alert">
            {error}
            <button type="button" className="ghost" onClick={() => setError(null)}>
              Fechar
            </button>
          </div>
        )}
        {showConfig && (
          <Config
            config={config}
            setConfig={(update) => setChoice((c) => editConfig(c, update(c.config)))}
            name={name}
            setName={setName}
            runs={runs}
            workers={workers}
            setWorkers={setWorkers}
            maxWorkers={maxWorkers}
            setRuns={setRuns}
            arms={arms}
            setArms={setArms}
            onRun={handleRun}
            presetId={choice.presetId}
            hasCustom={choice.custom !== null}
            onSelectPreset={(id) => {
              setChoice((c) => choosePreset(c, id, saved));
              const stored = saved.find((entry) => entry.id === id);
              if (stored) applyRunSettings(stored.config);
              setError(null);
            }}
            saved={saved}
            onSave={(name) => {
              const next = saveSavedPresets(
                upsertSavedPreset(saved, name, { ...config, runs, arms, workers })
              );
              setSaved(next);
              const stored = next.find((entry) => entry.name === name.trim());
              if (stored) setChoice((c) => ({ ...c, presetId: stored.id }));
            }}
            onDeleteSaved={(id) => {
              setSaved(saveSavedPresets(saved.filter((entry) => entry.id !== id)));
              setChoice((c) => (c.presetId === id ? { ...c, presetId: null, custom: c.config } : c));
            }}
          />
        )}
        {view.kind === "graph" && (
          <GradeGraph disciplines={config.disciplines} classSize={config.class_size} />
        )}
        {view.kind === "playground" && (
          <Playground
            config={config}
            draft={playground ?? createPlaygroundDraft(config)}
            setDraft={setPlayground}
          />
        )}
        {view.kind === "run" && !current && (
          <p className="loading">Carregando…</p>
        )}
        {current && (
          <Comparison
            key={`${current.id}-${progress?.name === current.id ? "rodando" : "pronta"}`}
            run={current}
            progress={progress?.name === current.id ? progress : null}
            maxWorkers={maxWorkers}
            onReuseConfig={() => reuseConfig(current)}
            onPause={() => handlePause(current.id)}
            onResume={() => handleResume(current.id)}
            onInterrupt={() => handleInterrupt(current.id)}
            onRetry={(quantos) => handleRetry(current.id, quantos)}
            onExtend={(seeds, quantos) => handleExtend(current.id, seeds, quantos)}
          />
        )}
      </main>
    </div>
  );
}

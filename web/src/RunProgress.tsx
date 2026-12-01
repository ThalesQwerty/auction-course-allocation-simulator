import { useEffect, useState } from "react";
import { armShort } from "./types";

/** Uma simulação em voo: qual é, onde ela entra na fila e quanto dela já passou */
export interface RunningSimulation {
  arm: string;
  seed: number;
   /** O lugar dela na fila do trecho corrente, contado a partir de 1 */
  position: number;
   /** Quantas simulações o trecho corrente vai rodar, que é o denominador do rótulo */
  queued: number;
  share: number;
}

/** O andamento do experimento em curso: as simulações fechadas, a fração de passos que o motor já deu e o relógio dele */
export interface RunProgress {
   /** O nome do experimento que está rodando, para o card não aparecer sobre outra */
  name: string;
  done: number;
  total: number;
   /** Nulo nos experimentos criadas antes de a conta de passos existir */
  share: number | null;
   /** O que já correu nos trechos **fechados**: é o relógio do servidor, e por isso sobrevive ao F5 */
  elapsedMs: number;
   /** Quando o trecho corrente abriu, ou nulo com o relógio parado */
  runningSince: number | null;
  paused: boolean;
   /** Uma por worker ocupado, vazia na fila e na pausa */
  running: RunningSimulation[];
}

/** A fração do experimento: os passos, ou as simulações fechadas quando não há teto de passos */
export function shareOf(progress: RunProgress): number {
  if (progress.share != null) return progress.share;
  return progress.total ? progress.done / progress.total : 0;
}

/** Uma barra por simulação em voo; os tempos, do experimento inteiro */
export function RunProgressCard({
  progress,
  onPause,
  onResume,
  onInterrupt,
}: {
  progress: RunProgress;
  onPause?: () => void;
  onResume?: () => void;
  onInterrupt?: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(tick);
  }, []);

  const stretch = progress.runningSince
    ? Math.max(0, now - progress.runningSince)
    : 0;
  const elapsed = progress.elapsedMs + stretch;
  const whole = shareOf(progress);
  const left = whole > 0 && !progress.paused ? elapsed / whole - elapsed : null;

  const idle = progress.paused ? "Pausado" : "Na fila";

  return (
    <div className="panel run-progress">
      {progress.running.length === 0 ? (
        <Bar label={idle} share={shareOf(progress)} />
      ) : (
        progress.running.map((simulation) => (
          <Bar
            key={`${simulation.arm}-${simulation.seed}`}
            label={`Simulando ${armShort(simulation.arm)}, seed ${
              simulation.seed
            } (${simulation.position}/${simulation.queued})`}
            share={simulation.share}
          />
        ))
      )}
      <p className="progress-line">
        <span>
          {progress.done} de {progress.total} simulações
        </span>
        <span>{formatSpan(elapsed)} percorridos</span>
        {left != null && <span>faltam ~{formatSpan(left)}</span>}
      </p>
      <p className="progress-actions">
        {progress.paused ? (
          onResume && (
            <button type="button" className="ghost" onClick={onResume}>
              Retomar
            </button>
          )
        ) : (
          <>
            {onPause && (
              <button type="button" className="ghost" onClick={onPause}>
                Pausar
              </button>
            )}
            {onInterrupt && (
              <button type="button" className="ghost" onClick={onInterrupt}>
                Interromper
              </button>
            )}
          </>
        )}
      </p>
    </div>
  );
}

/** O rótulo e a barra de uma linha do card */
function Bar({ label, share }: { label: string; share: number }) {
  const percent = Math.floor(share * 100);
  return (
    <div className="progress-bar">
      <p className="progress-now">
        {label}
        <span>{percent}%</span>
      </p>
      <div
        className="progress-track"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div className="progress-fill" style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  );
}

/** Um intervalo em segundos, minutos ou horas, com uma casa de precisão só */
export function formatSpan(ms: number): string {
  const seconds = Math.round(ms / 1_000);
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

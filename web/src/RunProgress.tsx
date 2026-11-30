import { useEffect, useState } from "react";
import { armShort } from "./types";

/** A simulação que está rodando agora: qual é e quanto dela já passou */
export interface RunningSimulation {
  arm: string;
  seed: number;
   /** Quantas seeds cada braço roda, que é o denominador do rótulo */
  seeds: number;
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
  current: RunningSimulation | null;
}

/** A fração do experimento: os passos, ou as simulações fechadas quando não há teto de passos */
export function shareOf(progress: RunProgress): number {
  if (progress.share != null) return progress.share;
  return progress.total ? progress.done / progress.total : 0;
}

/** A barra é da simulação em curso; os tempos, do experimento inteiro */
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

  const current = progress.current;
  const share = current ? current.share : shareOf(progress);
  const stretch = progress.runningSince
    ? Math.max(0, now - progress.runningSince)
    : 0;
  const elapsed = progress.elapsedMs + stretch;
  const whole = shareOf(progress);
  const left = whole > 0 && !progress.paused ? elapsed / whole - elapsed : null;

  return (
    <div className="panel run-progress">
      <p className="progress-now">
        {current
          ? `Simulando ${armShort(current.arm)} (${current.seed}/${current.seeds})`
          : progress.paused
            ? "Pausado"
            : "Na fila"}
        <span>{Math.floor(share * 100)}%</span>
      </p>
      <div
        className="progress-track"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.floor(share * 100)}
      >
        <div className="progress-fill" style={{ width: `${share * 100}%` }} />
      </div>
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

/** Um intervalo em segundos, minutos ou horas, com uma casa de precisão só */
export function formatSpan(ms: number): string {
  const seconds = Math.round(ms / 1_000);
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

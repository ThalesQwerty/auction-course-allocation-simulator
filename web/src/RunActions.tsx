import { useState } from "react";
import { MAX_COMPARISON_RUNS } from "./types";

/** Qual dos dois pedidos está com o formulário aberto */
type Form = "refazer" | "estender";

/** Os botões do cabeçalho de um experimento parado, e o formulário de cada um.
 *
 * Os dois entram na mesma fila do `rodar`, e por isso os dois escolhem quantas
 * simulações correm em paralelo: o número que coube da primeira vez pode não
 * caber na máquina de agora, e é esse número que decide se a retentativa
 * repete a falta de memória que derrubou a primeira. */
export function RunActions({
  failed,
  workers,
  maxWorkers,
  onReuseConfig,
  onRetry,
  onExtend,
}: {
  /** Quantas simulações falharam ou estouraram: sem nenhuma não há o que refazer */
  failed: number;
  workers: number;
  maxWorkers: number;
  onReuseConfig: () => void;
  onRetry: (workers: number) => Promise<void>;
  onExtend: (seeds: number, workers: number) => Promise<void>;
}) {
  const [form, setForm] = useState<Form | null>(null);
  const [seeds, setSeeds] = useState(10);
  const [parallel, setParallel] = useState(workers);
  const [sending, setSending] = useState(false);

  function open(next: Form) {
    setParallel(Math.min(Math.max(1, workers), maxWorkers));
    setForm(next);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSending(true);
    try {
      if (form === "refazer") await onRetry(parallel);
      else await onExtend(seeds, parallel);
      setForm(null);
    } finally {
      setSending(false);
    }
  }

  if (form === null)
    return (
      <div className="page-head-actions">
        <button className="secondary" onClick={onReuseConfig}>
          Reabrir esta configuração
        </button>
        {failed > 0 && (
          <button className="secondary" onClick={() => open("refazer")}>
            Refazer as que falharam
          </button>
        )}
        <button className="secondary" onClick={() => open("estender")}>
          Estender
        </button>
      </div>
    );

  return (
    <form className="page-head-actions" onSubmit={submit}>
      {form === "estender" && (
        <div className="field">
          <label htmlFor="estender-seeds">Seeds a acrescentar</label>
          <input
            id="estender-seeds"
            type="number"
            min={1}
            step={1}
            max={MAX_COMPARISON_RUNS}
            value={seeds}
            onChange={(e) => setSeeds(Number(e.target.value))}
          />
        </div>
      )}
      <div className="field">
        <label htmlFor="acao-workers">Simulações em paralelo</label>
        <input
          id="acao-workers"
          type="number"
          min={1}
          step={1}
          max={maxWorkers}
          value={parallel}
          onChange={(e) => setParallel(Number(e.target.value))}
        />
      </div>
      <button className="primary" type="submit" disabled={sending}>
        {form === "refazer" ? `Refazer ${failed}` : "Estender"}
      </button>
      <button
        className="ghost"
        type="button"
        onClick={() => setForm(null)}
        disabled={sending}
      >
        Cancelar
      </button>
    </form>
  );
}

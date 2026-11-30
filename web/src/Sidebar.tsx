import { describeEntry, formatRunDate, HistoryEntry, statusOf } from "./history";

export type View =
  | { kind: "config" }
  | { kind: "graph" }
  | { kind: "playground" }
  | { kind: "run"; id: string };

/** O estado como subtítulo da linha. O concluído não mostra nenhum. */
function status(entry: HistoryEntry) {
  const estado = statusOf(entry);
  if (estado === null) return null;
  return <span className={estado.tom}>{estado.texto}</span>;
}

export function Sidebar({
  view,
  history,
  onNavigate,
  onDelete,
  onRelabel,
}: {
  view: View;
  history: HistoryEntry[];
  onNavigate: (view: View) => void;
  onDelete: (id: string) => void;
  onRelabel: (id: string, current: string | null) => void;
}) {
  const key = (v: View) => (v.kind === "run" ? `run:${v.id}` : v.kind);
  const selected = (target: View) => key(view) === key(target);

  return (
    <nav className="sidebar" aria-label="Navegação">
      <div className="sidebar-brand">
        Leilão por créditos
        <span>simulador de matrícula</span>
      </div>

      <ul className="nav-list">
        <li>
          <button className={`nav-item ${selected({ kind: "config" }) ? "current" : ""}`} onClick={() => onNavigate({ kind: "config" })}>
            Configurar
          </button>
        </li>
        <li>
          <button className={`nav-item ${selected({ kind: "graph" }) ? "current" : ""}`} onClick={() => onNavigate({ kind: "graph" })}>
            Grade
          </button>
        </li>
        <li>
          <button className={`nav-item ${selected({ kind: "playground" }) ? "current" : ""}`} onClick={() => onNavigate({ kind: "playground" })}>
            Submochila
          </button>
        </li>
      </ul>

      <div className="sidebar-section">
        <h2>Experimentos</h2>
        {history.length === 0 ? (
          <p className="sidebar-empty">Nenhum experimento ainda.</p>
        ) : (
          <ul className="nav-list">
            {history.map((entry) => (
              <li key={entry.id} className="nav-row">
                <button
                  className={`nav-item run ${selected({ kind: "run", id: entry.id }) ? "current" : ""}`}
                  onClick={() => onNavigate({ kind: "run", id: entry.id })}
                  title={describeEntry(entry)}
                >
                  {entry.label || formatRunDate(entry.at)}
                  {status(entry)}
                </button>
                <div className="nav-actions">
                  <button
                    className="nav-delete nav-rename"
                    onClick={() => onRelabel(entry.id, entry.label)}
                    title="Renomear"
                    aria-label={`Renomear o experimento de ${formatRunDate(entry.at)}`}
                  >
                    ✎
                  </button>
                  <button
                    className="nav-delete"
                    onClick={() => onDelete(entry.id)}
                    title={`Apagar o experimento de ${formatRunDate(entry.at)}`}
                    aria-label={`Apagar o experimento de ${formatRunDate(entry.at)}`}
                  >
                    ×
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </nav>
  );
}

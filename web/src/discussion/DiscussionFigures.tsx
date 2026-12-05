import { useEffect, useState } from "react";

import { comparisonDiscussion } from "../api";
import { FigureChart } from "../charts";
import { DISCUSSION_FIGURES } from "../types";
import type { DiscussionFigure, DiscussionPayload } from "../types";

/** As figuras da discussão: a API devolve painéis prontos e a tela só desenha */
export function DiscussionFigures({ run }: { run: string }) {
  const [figure, setFigure] = useState<DiscussionFigure>("coorte");
  const [payload, setPayload] = useState<DiscussionPayload | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setPayload(null);
    setFailure(null);
    comparisonDiscussion(run, figure)
      .then((data) => alive && setPayload(data))
      .catch((erro) => alive && setFailure((erro as Error).message));
    return () => {
      alive = false;
    };
  }, [run, figure]);

  const zero = DISCUSSION_FIGURES.find((f) => f.key === figure)?.zero ?? false;

  return (
    <section className="chart-section">
      <div className="rail-head">
        <span className="rail-label">{payload?.titulo ?? "Figuras"}</span>
        <div className="radio-set">
          {DISCUSSION_FIGURES.map((option) => (
            <label className="radio" key={option.key}>
              <input
                type="radio"
                name="figura"
                checked={option.key === figure}
                onChange={() => setFigure(option.key)}
              />
              {option.label}
            </label>
          ))}
        </div>
      </div>

      {failure && <p className="field-error">{failure}</p>}
      {!failure && !payload && <p className="note">carregando…</p>}

      {payload && (
        <div className="chart-grid">
          {payload.paineis.map((panel) => (
            <FigureChart
              key={panel.titulo}
              titulo={panel.titulo}
              y={panel.y}
              x={payload.x}
              series={panel.series}
              zero={zero}
            />
          ))}
        </div>
      )}
    </section>
  );
}

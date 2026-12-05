import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { categoricalColors, inkFor, usePrefersDark } from "./theme";

/** Uma linha de uma figura da discussão: a API já manda os pontos prontos */
export interface FigureSeries {
  rotulo: string;
  braco: string | null;
  pontos: [number, number][];
}

const ARM_LABEL: Record<string, string> = {
  ranking_greedy: "ordenação pelo CR",
  credits_return: "leilão por créditos",
};

const DASH: Record<string, string | undefined> = {
  ranking_greedy: "4 3",
  credits_return: undefined,
};

/** Junta as séries numa tabela só, porque o Recharts desenha por chave */
function rows(series: FigureSeries[]): Record<string, number>[] {
  const porX = new Map<number, Record<string, number>>();
  series.forEach((linha, indice) => {
    linha.pontos.forEach(([x, y]) => {
      const atual = porX.get(x) ?? { x };
      atual[`s${indice}`] = y;
      porX.set(x, atual);
    });
  });
  return [...porX.values()].sort((a, b) => a.x - b.x);
}

const tick = (value: number) =>
  Math.abs(value) >= 100 || Number.isInteger(value)
    ? String(value)
    : value.toFixed(Math.abs(value) < 0.1 ? 4 : 3);

export function FigureChart({
  titulo,
  y,
  x,
  series,
  zero = false,
}: {
  titulo: string;
  y: string;
  x: string;
  series: FigureSeries[];
  /** Marca o zero: só faz sentido numa figura de diferença */
  zero?: boolean;
}) {
  const dark = usePrefersDark();
  const ink = inkFor(dark);
  const colors = categoricalColors(
    series.map((linha) => linha.rotulo),
    dark
  );
  const data = rows(series);
  if (!data.length) return null;

  return (
    <figure className="chart-card">
      <figcaption>
        <h3>{titulo}</h3>
      </figcaption>
      <ResponsiveContainer width="100%" height={210}>
        <LineChart data={data} margin={{ top: 6, right: 12, bottom: 18, left: 4 }}>
          <CartesianGrid stroke={ink.grid} strokeDasharray="2 4" />
          <XAxis
            dataKey="x"
            type="number"
            domain={["dataMin", "dataMax"]}
            tick={{ fill: ink.muted, fontSize: 11 }}
            tickFormatter={tick}
            label={{
              value: x,
              position: "insideBottom",
              offset: -10,
              fill: ink.muted,
              fontSize: 11,
            }}
          />
          <YAxis
            tick={{ fill: ink.muted, fontSize: 11 }}
            tickFormatter={tick}
            width={52}
            label={{
              value: y,
              angle: -90,
              position: "insideLeft",
              fill: ink.muted,
              fontSize: 11,
            }}
          />
          {zero && <ReferenceLine y={0} stroke={ink.muted} strokeDasharray="3 3" />}
          <Tooltip
            contentStyle={{
              background: ink.surface,
              border: `1px solid ${ink.grid}`,
              fontSize: 12,
            }}
            labelFormatter={(value) => `${x} ${tick(Number(value))}`}
            formatter={(value, name) => [tick(Number(value)), String(name)]}
          />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          {series.map((linha, indice) => (
            <Line
              key={linha.rotulo}
              type="monotone"
              dataKey={`s${indice}`}
              name={linha.braco ? (ARM_LABEL[linha.braco] ?? linha.braco) : linha.rotulo}
              stroke={colors[linha.rotulo]}
              strokeDasharray={linha.braco ? DASH[linha.braco] : undefined}
              strokeWidth={1.6}
              dot={data.length <= 24}
              isAnimationActive={false}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </figure>
  );
}

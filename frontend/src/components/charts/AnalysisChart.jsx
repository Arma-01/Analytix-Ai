import { useMemo, useState } from 'react';

const SERIES_COLORS = ['#3B82F6', '#60A5FA', '#10B981', '#F59E0B', '#8B5CF6', '#EC4899'];

function formatChartVal(val) {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    if (Math.abs(val) >= 1000 && Number.isInteger(val)) return val.toLocaleString();
    return val.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  return String(val);
}

function BarOrHistogramChart({ chart }) {
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const yKey = chart.y_keys?.[0];
  const xKey = chart.x_key;
  const rows = (chart.series || []).slice(0, 20);

  const maxVal = useMemo(() => {
    let m = 0;
    for (const r of rows) {
      const v = Number(r[yKey]);
      if (Number.isFinite(v) && v > m) m = v;
    }
    return m || 1;
  }, [rows, yKey]);

  if (!xKey || !yKey || rows.length === 0) return null;

  return (
    <div className="flex flex-col gap-sm">
      <div className="flex flex-col gap-xs">
        {rows.map((row, idx) => {
          const label = String(row[xKey] ?? '—');
          const num = Number(row[yKey]);
          const safeNum = Number.isFinite(num) ? Math.max(0, num) : 0;
          const pct = Math.max(2, (safeNum / maxVal) * 100);
          const isHovered = hoveredIdx === idx;

          return (
            <div
              key={`${label}-${idx}`}
              onMouseEnter={() => setHoveredIdx(idx)}
              onMouseLeave={() => setHoveredIdx(null)}
              className="grid grid-cols-12 items-center gap-sm py-xs px-xs rounded hover:bg-surface-container-high transition-colors duration-state-change"
            >
              <span
                className="col-span-4 sm:col-span-3 font-mono text-mono-sm text-on-surface-variant truncate"
                title={label}
              >
                {label}
              </span>
              <div className="col-span-5 sm:col-span-7 h-5 bg-surface rounded-sm overflow-hidden border border-outline-variant/60">
                <div
                  className="h-full rounded-sm transition-all duration-surface-enter"
                  style={{
                    width: `${pct}%`,
                    backgroundColor: isHovered ? '#60A5FA' : '#3B82F6',
                  }}
                />
              </div>
              <span className="col-span-3 sm:col-span-2 font-mono text-mono-sm text-on-surface text-right tabular-nums">
                {formatChartVal(row[yKey])}
              </span>
            </div>
          );
        })}
      </div>
      {chart.series.length > 20 && (
        <p className="font-label text-label-sm text-on-surface-muted">
          Chart displays top 20 of {chart.series.length} entries.
        </p>
      )}
    </div>
  );
}

function LineTrendChart({ chart }) {
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const xKey = chart.x_key;
  const yKey = chart.y_keys?.[0];
  const rows = (chart.series || []).filter((r) => Number.isFinite(Number(r[yKey])));

  if (!xKey || !yKey || rows.length < 2) {
    return <BarOrHistogramChart chart={chart} />;
  }

  const width = 680;
  const height = 220;
  const padL = 56;
  const padR = 20;
  const padT = 16;
  const padB = 34;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const vals = rows.map((r) => Number(r[yKey]));
  const minV = Math.min(...vals);
  const maxV = Math.max(...vals);
  const range = maxV - minV || 1;

  const points = rows.map((r, i) => {
    const x = padL + (i / Math.max(rows.length - 1, 1)) * innerW;
    const y = padT + innerH - ((Number(r[yKey]) - minV) / range) * innerH;
    return { x, y, label: String(r[xKey] ?? ''), val: r[yKey] };
  });

  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const areaPath = `M ${points[0].x.toFixed(1)},${(padT + innerH).toFixed(1)} L ${points
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(' L ')} L ${points[points.length - 1].x.toFixed(1)},${(padT + innerH).toFixed(1)} Z`;

  const step = Math.max(1, Math.ceil(points.length / 6));

  return (
    <div className="flex flex-col gap-xs">
      <div className="w-full overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full max-w-full h-52 select-none">
          {/* Grid lines */}
          {[0, 0.5, 1].map((frac) => {
            const y = padT + innerH * (1 - frac);
            const tickVal = minV + range * frac;
            return (
              <g key={frac}>
                <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="#313030" strokeDasharray="3 3" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fill="#9CA3AF" fontSize="10" fontFamily="monospace">
                  {formatChartVal(tickVal)}
                </text>
              </g>
            );
          })}

          <path d={areaPath} fill="#3B82F6" fillOpacity="0.12" />
          <polyline fill="none" stroke="#3B82F6" strokeWidth="2.5" points={polyline} />

          {points.map((pt, idx) => (
            <g
              key={idx}
              onMouseEnter={() => setHoveredIdx(idx)}
              onMouseLeave={() => setHoveredIdx(null)}
              className="cursor-pointer"
            >
              <circle
                cx={pt.x}
                cy={pt.y}
                r={hoveredIdx === idx ? 5 : 3.5}
                fill={hoveredIdx === idx ? '#FFFFFF' : '#60A5FA'}
                stroke="#3B82F6"
                strokeWidth="2"
              />
              {(idx % step === 0 || idx === points.length - 1) && (
                <text
                  x={pt.x}
                  y={height - 10}
                  textAnchor="middle"
                  fill="#9CA3AF"
                  fontSize="10"
                  fontFamily="monospace"
                >
                  {pt.label.slice(0, 12)}
                </text>
              )}
            </g>
          ))}
        </svg>
      </div>
      {hoveredIdx !== null && points[hoveredIdx] && (
        <p className="font-mono text-mono-sm text-secondary">
          {points[hoveredIdx].label}: {formatChartVal(points[hoveredIdx].val)}
        </p>
      )}
    </div>
  );
}

function PieDonutChart({ chart }) {
  const xKey = chart.x_key;
  const yKey = chart.y_keys?.[0];
  const rows = (chart.series || []).slice(0, 8).filter((r) => Number(r[yKey]) > 0);
  const total = rows.reduce((acc, r) => acc + Number(r[yKey]), 0);

  if (!xKey || !yKey || rows.length === 0 || total <= 0) {
    return <BarOrHistogramChart chart={chart} />;
  }

  let cumulative = 0;
  const radius = 58;
  const circumference = 2 * Math.PI * radius;

  return (
    <div className="flex flex-wrap items-center gap-lg">
      <svg viewBox="0 0 160 160" className="w-40 h-40 shrink-0">
        {rows.map((row, idx) => {
          const val = Number(row[yKey]);
          const frac = val / total;
          const dash = frac * circumference;
          const offset = -cumulative * circumference;
          cumulative += frac;
          return (
            <circle
              key={`${row[xKey]}-${idx}`}
              cx="80"
              cy="80"
              r={radius}
              fill="transparent"
              stroke={SERIES_COLORS[idx % SERIES_COLORS.length]}
              strokeWidth="24"
              strokeDasharray={`${dash} ${circumference}`}
              strokeDashoffset={offset}
              transform="rotate(-90 80 80)"
            />
          );
        })}
      </svg>

      <ul className="flex-1 min-w-[200px] grid grid-cols-1 sm:grid-cols-2 gap-xs">
        {rows.map((row, idx) => {
          const val = Number(row[yKey]);
          const pct = ((val / total) * 100).toFixed(1);
          return (
            <li key={`${row[xKey]}-${idx}`} className="flex items-center justify-between gap-sm px-sm py-xs rounded bg-surface">
              <span className="flex items-center gap-xs min-w-0">
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ backgroundColor: SERIES_COLORS[idx % SERIES_COLORS.length] }}
                />
                <span className="font-body text-body-md text-on-surface-variant truncate">
                  {String(row[xKey])}
                </span>
              </span>
              <span className="font-mono text-mono-sm text-on-surface tabular-nums shrink-0">
                {formatChartVal(val)} ({pct}%)
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ScatterPlotChart({ chart }) {
  const [hoveredIdx, setHoveredIdx] = useState(null);
  const xKey = chart.x_key;
  const yKey = chart.y_keys?.[0];
  const points = (chart.series || []).filter(
    (r) => Number.isFinite(Number(r[xKey])) && Number.isFinite(Number(r[yKey]))
  );

  if (!xKey || !yKey || points.length === 0) return null;

  const width = 680;
  const height = 220;
  const padL = 56;
  const padR = 20;
  const padT = 16;
  const padB = 34;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const xs = points.map((p) => Number(p[xKey]));
  const ys = points.map((p) => Number(p[yKey]));
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const rangeX = maxX - minX || 1;
  const rangeY = maxY - minY || 1;

  return (
    <div className="flex flex-col gap-xs">
      <div className="w-full overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full max-w-full h-52 select-none">
          <line x1={padL} y1={padT + innerH} x2={width - padR} y2={padT + innerH} stroke="#474646" />
          <line x1={padL} y1={padT} x2={padL} y2={padT + innerH} stroke="#474646" />
          <text x={padL - 8} y={padT + 10} textAnchor="end" fill="#9CA3AF" fontSize="10" fontFamily="monospace">
            {formatChartVal(maxY)}
          </text>
          <text x={padL - 8} y={padT + innerH} textAnchor="end" fill="#9CA3AF" fontSize="10" fontFamily="monospace">
            {formatChartVal(minY)}
          </text>
          <text x={padL} y={height - 10} textAnchor="start" fill="#9CA3AF" fontSize="10" fontFamily="monospace">
            {formatChartVal(minX)}
          </text>
          <text x={width - padR} y={height - 10} textAnchor="end" fill="#9CA3AF" fontSize="10" fontFamily="monospace">
            {formatChartVal(maxX)}
          </text>

          {points.map((pt, idx) => {
            const cx = padL + ((Number(pt[xKey]) - minX) / rangeX) * innerW;
            const cy = padT + innerH - ((Number(pt[yKey]) - minY) / rangeY) * innerH;
            return (
              <circle
                key={idx}
                cx={cx}
                cy={cy}
                r={hoveredIdx === idx ? 5.5 : 4}
                fill={hoveredIdx === idx ? '#FFFFFF' : '#3B82F6'}
                fillOpacity={0.85}
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
                className="cursor-pointer"
              />
            );
          })}
        </svg>
      </div>
      {hoveredIdx !== null && points[hoveredIdx] && (
        <p className="font-mono text-mono-sm text-secondary">
          {xKey}: {formatChartVal(points[hoveredIdx][xKey])} • {yKey}: {formatChartVal(points[hoveredIdx][yKey])}
        </p>
      )}
    </div>
  );
}

export function AnalysisChart({ chart }) {
  if (!chart || !chart.series || chart.series.length === 0) return null;
  if (chart.chart_type === 'kpi' || chart.chart_type === 'table') return null;

  return (
    <div className="bg-surface-container border border-outline-variant rounded-md p-md flex flex-col gap-sm">
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <h3 className="font-title text-title-md text-on-surface">{chart.title}</h3>
        {(chart.x_label || chart.y_label) && (
          <span className="font-mono text-mono-sm text-on-surface-muted">
            {chart.x_label ? `${chart.x_label}` : ''}
            {chart.x_label && chart.y_label ? ' vs ' : ''}
            {chart.y_label ? `${chart.y_label}` : ''}
          </span>
        )}
      </div>

      {chart.chart_type === 'line' ? (
        <LineTrendChart chart={chart} />
      ) : chart.chart_type === 'pie' ? (
        <PieDonutChart chart={chart} />
      ) : chart.chart_type === 'scatter' ? (
        <ScatterPlotChart chart={chart} />
      ) : (
        <BarOrHistogramChart chart={chart} />
      )}
    </div>
  );
}

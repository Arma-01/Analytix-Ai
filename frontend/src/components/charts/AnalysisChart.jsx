import { useEffect, useMemo, useRef, useState } from 'react';
import Plotly from 'plotly.js-dist-min';
import { getAnalysisVisualization } from '../../api/client';

const CHART_TYPE_LABELS = {
  bar: 'Bar',
  line: 'Line',
  pie: 'Pie',
  histogram: 'Histogram',
  scatter: 'Scatter',
  box: 'Box Plot',
  kpi: 'KPI',
  table: 'Table',
};

const CHART_TYPE_ICONS = {
  bar: 'bar_chart',
  line: 'show_chart',
  pie: 'pie_chart',
  histogram: 'equalizer',
  scatter: 'scatter_plot',
  box: 'candlestick_chart',
};

function PlotlyCanvas({ figure, height = 360 }) {
  const containerRef = useRef(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !figure || !Array.isArray(figure.data) || figure.data.length === 0) return undefined;

    const layout = {
      ...(figure.layout || {}),
      height,
      autosize: true,
    };

    const config = {
      responsive: true,
      displaylogo: false,
      modeBarButtonsToRemove: ['lasso2d', 'select2d', 'autoScale2d'],
      toImageButtonOptions: {
        format: 'png',
        filename: 'analytix_ai_chart',
        scale: 2,
      },
    };

    Plotly.react(el, figure.data, layout, config);

    let observer = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        if (containerRef.current) {
          Plotly.Plots.resize(containerRef.current);
        }
      });
      observer.observe(el);
    }

    return () => {
      if (observer) observer.disconnect();
      if (el) {
        Plotly.purge(el);
      }
    };
  }, [figure, height]);

  return (
    <div
      ref={containerRef}
      className="w-full min-w-0 rounded bg-surface-void border border-outline-variant overflow-hidden"
      style={{ minHeight: `${height}px` }}
    />
  );
}

export function AnalysisChart({
  chart,
  analysisId = null,
  height = 360,
  showTypeSwitcher = true,
}) {
  const [selectedType, setSelectedType] = useState(chart?.chart_type || 'bar');
  const [cachedFigures, setCachedFigures] = useState({});
  const [loadingType, setLoadingType] = useState(false);
  const [switchError, setSwitchError] = useState(null);

  useEffect(() => {
    setSelectedType(chart?.chart_type || 'bar');
    setCachedFigures({});
    setSwitchError(null);
  }, [chart?.chart_type, chart?.title, analysisId]);

  const availableTypes = useMemo(() => {
    const raw = chart?.available_chart_types || [];
    const filtered = raw.filter((t) => t !== 'kpi' && t !== 'table');
    if (filtered.length > 0) return filtered;
    if (chart?.chart_type && chart.chart_type !== 'kpi' && chart.chart_type !== 'table') {
      return [chart.chart_type];
    }
    return [];
  }, [chart]);

  if (!chart) return null;
  if (chart.chart_type === 'kpi' || chart.chart_type === 'table') return null;

  if (chart.validation_gate === 'failed') {
    return (
      <div className="bg-error-container/40 border border-error rounded-md p-md flex items-start gap-sm">
        <span className="material-symbols-outlined text-error text-title-lg shrink-0" aria-hidden="true">
          gpp_bad
        </span>
        <div className="flex flex-col gap-xs">
          <h3 className="font-title text-title-md text-on-error-container">
            Visualization Withheld — Validation Failed
          </h3>
          <p className="font-body text-body-md text-on-error-container/90">
            Charts are only generated from results that pass independent validation checks. Inspect the validation report below to review discrepancies.
          </p>
        </div>
      </div>
    );
  }

  const activeFigure =
    selectedType === chart.chart_type
      ? chart.plotly
      : cachedFigures[selectedType] || chart.plotly;

  if (!activeFigure || !Array.isArray(activeFigure.data) || activeFigure.data.length === 0) {
    return null;
  }

  const handleSelectChartType = async (nextType) => {
    if (nextType === selectedType || loadingType) return;
    setSwitchError(null);

    if (nextType === chart.chart_type || cachedFigures[nextType]) {
      setSelectedType(nextType);
      return;
    }

    if (!analysisId) {
      return;
    }

    setLoadingType(true);
    try {
      const updatedPayload = await getAnalysisVisualization(analysisId, nextType);
      if (updatedPayload?.plotly) {
        setCachedFigures((prev) => ({ ...prev, [nextType]: updatedPayload.plotly }));
        setSelectedType(nextType);
      }
    } catch (err) {
      setSwitchError(err.message || `Unable to switch to ${nextType} chart.`);
    } finally {
      setLoadingType(false);
    }
  };

  return (
    <div className="bg-surface-container border border-outline-variant rounded-md p-md flex flex-col gap-sm">
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div className="min-w-0 flex flex-col gap-0.5">
          <h3 className="font-title text-title-md text-on-surface truncate">{chart.title}</h3>
          <div className="flex flex-wrap items-center gap-sm font-mono text-mono-sm text-on-surface-muted">
            <span>Plotly • {CHART_TYPE_LABELS[selectedType] || selectedType}</span>
            {(chart.x_label || chart.y_label) && (
              <span>
                • {chart.x_label || ''}
                {chart.x_label && chart.y_label ? ' vs ' : ''}
                {chart.y_label || ''}
              </span>
            )}
          </div>
        </div>

        {showTypeSwitcher && availableTypes.length > 1 && analysisId && (
          <div
            role="group"
            aria-label="Chart type selector"
            className="inline-flex flex-wrap items-center gap-1 rounded bg-surface p-1 border border-outline-variant"
          >
            {availableTypes.map((typeKey) => {
              const isActive = selectedType === typeKey;
              return (
                <button
                  key={typeKey}
                  type="button"
                  disabled={loadingType}
                  onClick={() => handleSelectChartType(typeKey)}
                  className={`inline-flex items-center gap-xs px-sm py-1 rounded font-label text-label-sm transition-colors duration-state-change ${
                    isActive
                      ? 'bg-primary text-on-primary'
                      : 'text-on-surface-variant hover:text-on-surface hover:bg-surface-container'
                  } disabled:opacity-60`}
                >
                  <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                    {CHART_TYPE_ICONS[typeKey] || 'bar_chart'}
                  </span>
                  <span>{CHART_TYPE_LABELS[typeKey] || typeKey}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {switchError && (
        <p className="font-body text-body-md text-error">{switchError}</p>
      )}

      <PlotlyCanvas figure={activeFigure} height={height} />
    </div>
  );
}

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { getAnalysis, listDatasetAnalyses } from '../api/client';
import { AnalysisChart } from '../components/charts/AnalysisChart';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const VALIDATION_BADGES = {
  passed: { variant: 'success', icon: 'verified', label: 'Verified' },
  needs_review: { variant: 'warning', icon: 'warning', label: 'Needs Review' },
  failed: { variant: 'error', icon: 'gpp_bad', label: 'Validation Failed' },
  pending: { variant: 'neutral', icon: 'hourglass_top', label: 'Validation Pending' },
};

function formatCellValue(value) {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    return Number.isInteger(value)
      ? value.toLocaleString()
      : value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  if (typeof value === 'boolean') return value ? 'True' : 'False';
  return String(value);
}

function isNumericColumn(rows, colName) {
  for (const row of rows) {
    const val = row[colName];
    if (val !== null && val !== undefined) {
      return typeof val === 'number';
    }
  }
  return false;
}

function hasVisualChart(item) {
  const c = item?.chart;
  if (!item || item.status !== 'executed' || !item.result || !c) return false;
  if (c.chart_type === 'kpi' || c.chart_type === 'table') return false;
  return c.validation_gate === 'failed' || Boolean(c.plotly);
}

function buildChartSignatures(item) {
  const chart = item.chart || {};
  const result = item.result || {};
  const dataKey = [
    chart.chart_type || '',
    chart.x_key || '',
    (chart.y_keys || []).join(','),
    JSON.stringify(chart.series || []),
    JSON.stringify(result.box_stats || []),
  ].join('::');

  const normalizedQuestion = (item.question || '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, ' ');
  const queryKey = `${normalizedQuestion}::${chart.chart_type || ''}`;

  return { dataKey, queryKey };
}

function dedupeVisualizations(items, pinnedAnalysisId = null) {
  // listDatasetAnalyses returns newest-first; reverse so first query appears first and latest last.
  const chronological = [...items].reverse();
  const pinnedItem = pinnedAnalysisId
    ? chronological.find((a) => a.analysis_id === pinnedAnalysisId) || null
    : null;
  const pinnedSigs = pinnedItem ? buildChartSignatures(pinnedItem) : null;

  const seenDataKeys = new Set();
  const seenQueryKeys = new Set();
  const unique = [];

  for (const item of chronological) {
    const { dataKey, queryKey } = buildChartSignatures(item);

    if (
      pinnedItem &&
      item.analysis_id !== pinnedItem.analysis_id &&
      (dataKey === pinnedSigs.dataKey || queryKey === pinnedSigs.queryKey)
    ) {
      continue;
    }

    if (seenDataKeys.has(dataKey) || seenQueryKeys.has(queryKey)) {
      continue;
    }
    seenDataKeys.add(dataKey);
    seenQueryKeys.add(queryKey);
    unique.push(item);
  }

  return unique;
}

export function ResultsPage() {
  const { analysisId: routeAnalysisId } = useParams();
  const navigate = useNavigate();
  const {
    datasets,
    loadingDatasets,
    activeDataset,
    setActiveDataset,
  } = useApp();

  const [selectedDatasetId, setSelectedDatasetId] = useState(
    activeDataset?.id || datasets[0]?.id || null
  );
  const [executedAnalyses, setExecutedAnalyses] = useState([]);
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [viewModes, setViewModes] = useState({});

  // Sync default dataset once datasets finish loading
  useEffect(() => {
    if (routeAnalysisId) return;
    if (!selectedDatasetId && (activeDataset?.id || datasets[0]?.id)) {
      setSelectedDatasetId(activeDataset?.id || datasets[0]?.id);
    }
  }, [routeAnalysisId, selectedDatasetId, activeDataset?.id, datasets]);

  const loadDatasetVisualizations = useCallback(async (datasetId, fallbackAnalysis = null) => {
    if (!datasetId) {
      setExecutedAnalyses([]);
      return;
    }

    setLoading(true);
    setErrorMessage(null);
    try {
      const data = await listDatasetAnalyses(datasetId);
      const executed = (data.analyses || []).filter(hasVisualChart);
      if (
        fallbackAnalysis &&
        hasVisualChart(fallbackAnalysis) &&
        !executed.some((a) => a.analysis_id === fallbackAnalysis.analysis_id)
      ) {
        executed.unshift(fallbackAnalysis);
      }
      setExecutedAnalyses(executed);
    } catch (err) {
      setErrorMessage(err.message || 'Failed to load visualizations for this dataset.');
      setExecutedAnalyses([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function syncRouteAndDataset() {
      if (!routeAnalysisId) {
        await loadDatasetVisualizations(selectedDatasetId);
        return;
      }

      setLoading(true);
      setErrorMessage(null);
      try {
        const target = await getAnalysis(routeAnalysisId);
        if (cancelled) return;

        setSelectedDatasetId(target.dataset_id);
        const dsObj = datasets.find((d) => d.id === target.dataset_id);
        if (dsObj && dsObj.id !== activeDataset?.id) {
          setActiveDataset(dsObj);
        }

        const data = await listDatasetAnalyses(target.dataset_id);
        if (cancelled) return;
        const executed = (data.analyses || []).filter(hasVisualChart);
        if (
          hasVisualChart(target) &&
          !executed.some((a) => a.analysis_id === target.analysis_id)
        ) {
          executed.unshift(target);
        }
        setExecutedAnalyses(executed);
      } catch (err) {
        if (!cancelled) {
          setErrorMessage(err.message || 'Unable to load visualizations for this dataset.');
          setExecutedAnalyses([]);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    syncRouteAndDataset();
    return () => {
      cancelled = true;
    };
  }, [routeAnalysisId, selectedDatasetId, datasets, activeDataset?.id, setActiveDataset, loadDatasetVisualizations]);

  const visualizations = useMemo(
    () => dedupeVisualizations(executedAnalyses, routeAnalysisId || null),
    [executedAnalyses, routeAnalysisId]
  );

  const currentDataset = useMemo(
    () => datasets.find((d) => d.id === selectedDatasetId) || activeDataset || null,
    [datasets, selectedDatasetId, activeDataset]
  );

  const handleDatasetChange = (nextDatasetId) => {
    const dsObj = datasets.find((d) => d.id === nextDatasetId);
    if (dsObj) setActiveDataset(dsObj);
    setSelectedDatasetId(nextDatasetId);
    setViewModes({});
    if (routeAnalysisId) {
      navigate('/results');
    }
  };

  const setCardViewMode = (analysisId, mode) => {
    setViewModes((prev) => ({ ...prev, [analysisId]: mode }));
  };

  if (loadingDatasets && datasets.length === 0) {
    return (
      <AppShell
        title="Analysis Results & Visualizations"
        subtitle="Interactive Plotly visualizations across all queries for your active dataset."
      >
        <Card className="flex items-center gap-sm">
          <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
            sync
          </span>
          <p className="font-body text-body-md text-on-surface-variant">Loading datasets...</p>
        </Card>
      </AppShell>
    );
  }

  if (datasets.length === 0) {
    return (
      <AppShell
        title="Analysis Results & Visualizations"
        subtitle="Interactive Plotly visualizations across all queries for your active dataset."
      >
        <Card className="max-w-2xl flex flex-col gap-md">
          <h2 className="font-headline text-headline-md text-on-surface">
            No Datasets Available Yet
          </h2>
          <p className="font-body text-body-md text-on-surface-variant">
            Upload a CSV dataset and run queries in the AI Workspace to build a collection of interactive Plotly visualizations.
          </p>
          <div>
            <Link to="/upload">
              <Button variant="primary" icon="upload_file">
                Upload Dataset
              </Button>
            </Link>
          </div>
        </Card>
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Analysis Results & Visualizations"
      subtitle="Interactive Plotly visualizations across all queries for the selected dataset."
    >
      {/* Top Dataset Context & Collection Controls */}
      <Card className="flex flex-wrap items-center justify-between gap-md !p-md">
        <div className="flex flex-wrap items-center gap-md flex-1 min-w-0">
          <label className="flex items-center gap-sm">
            <span className="font-label text-label-sm text-on-surface-muted uppercase">
              Dataset
            </span>
            <select
              value={selectedDatasetId || ''}
              onChange={(e) => handleDatasetChange(e.target.value)}
              className="bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-mono text-mono-sm focus:outline-none focus:border-primary"
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename} ({d.row_count.toLocaleString()} rows × {d.column_count} cols)
                </option>
              ))}
            </select>
          </label>

          {!loading && (
            <Badge variant="info" icon="bar_chart">
              {visualizations.length}{' '}
              {visualizations.length === 1 ? 'Visualization' : 'Visualizations'}
            </Badge>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-sm">
          <Button
            variant="secondary"
            icon={loading ? 'sync' : 'refresh'}
            disabled={loading || !selectedDatasetId}
            onClick={() => loadDatasetVisualizations(selectedDatasetId)}
          >
            Refresh
          </Button>
          <Link to={selectedDatasetId ? `/analysis/${selectedDatasetId}` : '/analysis'}>
            <Button variant="primary" icon="auto_awesome">
              Ask Question
            </Button>
          </Link>
        </div>
      </Card>

      {errorMessage && (
        <Card className="bg-error-container border-error flex items-start gap-sm">
          <span className="material-symbols-outlined text-on-error-container text-title-lg" aria-hidden="true">
            error
          </span>
          <p className="font-body text-body-md text-on-error-container">{errorMessage}</p>
        </Card>
      )}

      {loading && (
        <Card className="flex items-center gap-sm">
          <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
            sync
          </span>
          <p className="font-body text-body-md text-on-surface-variant">
            Loading visualizations for {currentDataset?.filename || 'dataset'}...
          </p>
        </Card>
      )}

      {!loading && visualizations.length === 0 && (
        <Card className="max-w-2xl flex flex-col gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-headline-md" aria-hidden="true">
              bar_chart
            </span>
            <h2 className="font-headline text-headline-md text-on-surface">
              No Visualizations Generated Yet
            </h2>
          </div>
          <p className="font-body text-body-md text-on-surface-variant">
            No charts have been generated for{' '}
            <span className="font-mono text-on-surface">{currentDataset?.filename || 'this dataset'}</span>{' '}
            yet. Ask analytical questions in the AI Workspace (e.g., comparisons, trends, distributions, or correlations) and each chart will appear here automatically.
          </p>
          <div>
            <Link to={selectedDatasetId ? `/analysis/${selectedDatasetId}` : '/analysis'}>
              <Button variant="primary" icon="auto_awesome">
                Open AI Workspace
              </Button>
            </Link>
          </div>
        </Card>
      )}

      {!loading && visualizations.length > 0 && (
        <section
          aria-label="Dataset visualizations"
          className="flex flex-col gap-lg"
        >
          {visualizations.map((item) => {
            const valMeta =
              VALIDATION_BADGES[item.validation_status] || VALIDATION_BADGES.pending;
            const result = item.result;
            const chart = item.chart;
            const mode = viewModes[item.analysis_id] || 'chart';
            const isHighlighted = routeAnalysisId === item.analysis_id;
            const columnsUsed =
              item.plan?.required_columns?.length > 0
                ? item.plan.required_columns.join(', ')
                : (result.columns || []).join(', ');
            const hasTableData = result.rows.length > 0 || (result.box_stats?.length || 0) > 0;

            return (
              <Card
                key={item.analysis_id}
                className={`flex flex-col gap-md min-w-0 ${
                  isHighlighted ? 'border-primary ring-1 ring-primary/40' : ''
                }`}
              >
                {/* Visualization Header & Metadata */}
                <div className="flex flex-col gap-xs">
                  <div className="flex flex-wrap items-center justify-between gap-sm">
                    <div className="flex flex-wrap items-center gap-xs">
                      <Badge variant={valMeta.variant} icon={valMeta.icon}>
                        {valMeta.label}
                      </Badge>
                      <Badge variant="info" icon="category">
                        {item.plan.analysis_type}
                      </Badge>
                      <Badge variant="neutral" icon="bar_chart">
                        {chart.chart_type}
                      </Badge>
                    </div>

                    <div className="flex items-center gap-sm flex-wrap">
                      <Link
                        to={`/reports/analysis/${item.analysis_id}`}
                        className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container text-on-primary-container border border-primary/50 font-label text-label-sm hover:border-primary transition-colors duration-state-change"
                      >
                        <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                          description
                        </span>
                        <span>Generate Report</span>
                      </Link>

                      {hasTableData && (
                        <div
                          role="tablist"
                          aria-label={`View mode for ${chart.title}`}
                          className="inline-flex rounded bg-surface-container p-xs border border-outline-variant shrink-0"
                        >
                          <button
                            type="button"
                            role="tab"
                            aria-selected={mode === 'chart'}
                            onClick={() => setCardViewMode(item.analysis_id, 'chart')}
                            className={`inline-flex items-center gap-xs px-sm py-xs rounded font-label text-label-sm transition-colors duration-state-change ${
                              mode === 'chart'
                                ? 'bg-primary text-on-primary'
                                : 'text-on-surface-variant hover:text-on-surface'
                            }`}
                          >
                            <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                              bar_chart
                            </span>
                            <span>Chart</span>
                          </button>
                          <button
                            type="button"
                            role="tab"
                            aria-selected={mode === 'table'}
                            onClick={() => setCardViewMode(item.analysis_id, 'table')}
                            className={`inline-flex items-center gap-xs px-sm py-xs rounded font-label text-label-sm transition-colors duration-state-change ${
                              mode === 'table'
                                ? 'bg-primary text-on-primary'
                                : 'text-on-surface-variant hover:text-on-surface'
                            }`}
                          >
                            <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                              table_chart
                            </span>
                            <span>Table</span>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>

                  <h2 className="font-headline text-headline-md text-on-surface">
                    {chart.title || item.plan.intent_summary}
                  </h2>

                  <p className="font-body text-body-md text-on-surface-variant">
                    Query: &ldquo;{item.question}&rdquo;
                  </p>

                  <div className="flex flex-wrap items-center gap-x-md gap-y-xs font-mono text-mono-sm text-on-surface-muted tabular-nums">
                    <span>Dataset: {item.dataset_filename}</span>
                    {columnsUsed && <span>Columns: {columnsUsed}</span>}
                    <span>
                      {result.filtered_row_count.toLocaleString()} /{' '}
                      {result.total_input_rows.toLocaleString()} rows • {item.created_at}
                    </span>
                  </div>
                </div>

                {/* Chart or Table Content */}
                {mode === 'chart' ? (
                  <AnalysisChart
                    chart={chart}
                    analysisId={item.analysis_id}
                    height={340}
                  />
                ) : (
                  <div className="flex flex-col gap-md">
                    {result.box_stats?.length > 0 && (
                      <div className="w-full overflow-x-auto border border-outline-variant rounded">
                        <table className="w-full text-left border-collapse">
                          <thead className="bg-surface-container border-b border-outline-variant">
                            <tr>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase">Group / Column</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Count</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Min</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Q1</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Median</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Q3</th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">Max</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-outline-variant">
                            {result.box_stats.map((b) => (
                              <tr key={b.label} className="hover:bg-surface-container/60">
                                <td className="px-md py-sm font-body text-body-md text-on-surface">{b.label}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums">{formatCellValue(b.count)}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums">{formatCellValue(b.min)}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums">{formatCellValue(b.q1)}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-secondary text-right tabular-nums">{formatCellValue(b.median)}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums">{formatCellValue(b.q3)}</td>
                                <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums">{formatCellValue(b.max)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {result.rows.length > 0 && (
                      <div className="w-full overflow-x-auto max-h-80 border border-outline-variant rounded">
                        <table className="w-full text-left border-collapse">
                          <thead className="bg-surface-container border-b border-outline-variant sticky top-0">
                            <tr>
                              {result.columns.map((col) => {
                                const numeric = isNumericColumn(result.rows, col);
                                return (
                                  <th
                                    key={col}
                                    scope="col"
                                    className={`px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap ${
                                      numeric ? 'text-right' : ''
                                    }`}
                                  >
                                    {col}
                                  </th>
                                );
                              })}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-outline-variant">
                            {result.rows.map((row, rIdx) => (
                              <tr
                                key={rIdx}
                                className="hover:bg-surface-container/60 transition-colors duration-state-change"
                              >
                                {result.columns.map((col) => {
                                  const numeric = typeof row[col] === 'number';
                                  return (
                                    <td
                                      key={col}
                                      className={`px-md py-sm whitespace-nowrap ${
                                        numeric
                                          ? 'font-mono text-mono-md text-on-surface text-right tabular-nums'
                                          : 'font-body text-body-md text-on-surface'
                                      }`}
                                    >
                                      {formatCellValue(row[col])}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </Card>
            );
          })}
        </section>
      )}
    </AppShell>
  );
}

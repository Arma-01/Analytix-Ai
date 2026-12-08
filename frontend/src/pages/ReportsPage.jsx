import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  deleteReport,
  generateDatasetReport,
  getAnalysisReport,
  getDatasetReportOperations,
  getReport,
  getReportDownloadUrl,
  listReports,
  regenerateReport,
} from '../api/client';
import { AnalysisChart } from '../components/charts/AnalysisChart';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const REPORT_SECTIONS = [
  { key: 'executive_summary', label: 'Executive Summary' },
  { key: 'dataset_overview', label: 'Dataset Overview' },
  { key: 'exploratory_data_analysis', label: 'Exploratory Data Analysis' },
  { key: 'analysis_results', label: 'Analysis Results' },
  { key: 'visualizations', label: 'Visualizations' },
  { key: 'key_insights', label: 'Key Insights' },
  { key: 'data_quality', label: 'Data Quality and Cleaning Summary' },
  { key: 'conclusion_recommendations', label: 'Conclusion and Recommendations' },
];

const ALL_SECTION_KEYS = REPORT_SECTIONS.map((s) => s.key);

const VALIDATION_BADGE_MAP = {
  passed: { variant: 'success', icon: 'check_circle', label: 'Verified' },
  needs_review: { variant: 'warning', icon: 'warning', label: 'Needs Review' },
  failed: { variant: 'error', icon: 'gpp_bad', label: 'Validation Failed' },
  pending: { variant: 'neutral', icon: 'hourglass_top', label: 'Pending' },
};

const REPORT_STATUS_BADGE = {
  ready: { variant: 'success', icon: 'check_circle', label: 'Ready' },
  needs_review: { variant: 'warning', icon: 'warning', label: 'Needs Review' },
  partial: { variant: 'neutral', icon: 'info', label: 'Partial' },
};

const FINDING_TONE_STYLES = {
  success: 'border-l-2 border-l-success',
  warning: 'border-l-2 border-l-warning',
  error: 'border-l-2 border-l-error',
  secondary: 'border-l-2 border-l-secondary',
  primary: 'border-l-2 border-l-primary',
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

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(2)} ${units[idx]}`;
}

export function ReportsPage() {
  const { reportId: routeReportId, analysisId: routeAnalysisId } = useParams();
  const navigate = useNavigate();
  const {
    datasets,
    loadingDatasets,
    activeDataset,
    setActiveDataset,
    preferences,
    refreshStatus,
  } = useApp();

  const [selectedDatasetId, setSelectedDatasetId] = useState(
    activeDataset?.id || datasets[0]?.id || ''
  );
  const [customTitle, setCustomTitle] = useState('');
  const [selectedSections, setSelectedSections] = useState(ALL_SECTION_KEYS);

  // Operations multi-select state (preserved per dataset while configuring)
  const [datasetOperations, setDatasetOperations] = useState([]);
  const [loadingOperations, setLoadingOperations] = useState(false);
  const [selectedOpsByDataset, setSelectedOpsByDataset] = useState({});
  const [opsDropdownOpen, setOpsDropdownOpen] = useState(false);
  const [opsSearch, setOpsSearch] = useState('');
  const dropdownRef = useRef(null);

  // Report History & Active Preview
  const [reportHistory, setReportHistory] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [activeReport, setActiveReport] = useState(null);
  const [loadingReport, setLoadingReport] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);

  // Sync initial dataset once datasets load
  useEffect(() => {
    if (!selectedDatasetId && (activeDataset?.id || datasets[0]?.id)) {
      setSelectedDatasetId(activeDataset?.id || datasets[0]?.id);
    }
  }, [selectedDatasetId, activeDataset?.id, datasets]);

  // Close operations multi-select when clicking outside
  useEffect(() => {
    function handleOutsideClick(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setOpsDropdownOpen(false);
      }
    }
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const res = await listReports();
      setReportHistory(res.reports || []);
    } catch (err) {
      setErrorMessage(err.message || 'Unable to load report history.');
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  const loadOperationsForDataset = useCallback(async (datasetId) => {
    if (!datasetId) {
      setDatasetOperations([]);
      return;
    }
    setLoadingOperations(true);
    try {
      const res = await getDatasetReportOperations(datasetId);
      setDatasetOperations(res.operations || []);
    } catch (err) {
      setDatasetOperations([]);
      setErrorMessage(err.message || 'Failed to load AI Workspace operations for dataset.');
    } finally {
      setLoadingOperations(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    if (selectedDatasetId) {
      loadOperationsForDataset(selectedDatasetId);
    }
  }, [selectedDatasetId, loadOperationsForDataset]);

  // Handle deep-link routes: /reports/:reportId or /reports/analysis/:analysisId
  useEffect(() => {
    let cancelled = false;

    async function syncRoute() {
      if (routeAnalysisId) {
        setLoadingReport(true);
        setErrorMessage(null);
        try {
          const rep = await getAnalysisReport(routeAnalysisId, preferences.analystName);
          if (cancelled) return;
          setActiveReport(rep);
          setSelectedDatasetId(rep.dataset_id);
          setSelectedOpsByDataset((prev) => ({
            ...prev,
            [rep.dataset_id]: rep.selected_operation_ids || [routeAnalysisId],
          }));
          await loadHistory();
          refreshStatus(true);
        } catch (err) {
          if (!cancelled) {
            setErrorMessage(err.message || 'Unable to generate report for this analysis.');
          }
        } finally {
          if (!cancelled) setLoadingReport(false);
        }
        return;
      }

      if (routeReportId) {
        setLoadingReport(true);
        setErrorMessage(null);
        try {
          const rep = await getReport(routeReportId);
          if (cancelled) return;
          setActiveReport(rep);
          setSelectedDatasetId(rep.dataset_id);
        } catch (err) {
          if (!cancelled) {
            setErrorMessage(err.message || 'Requested report could not be loaded.');
            setActiveReport(null);
          }
        } finally {
          if (!cancelled) setLoadingReport(false);
        }
        return;
      }

      setActiveReport(null);
    }

    syncRoute();
    return () => {
      cancelled = true;
    };
  }, [routeReportId, routeAnalysisId, preferences.analystName, loadHistory, refreshStatus]);

  const selectedOperationIds = useMemo(
    () => selectedOpsByDataset[selectedDatasetId] || [],
    [selectedOpsByDataset, selectedDatasetId]
  );

  const selectedOperationObjects = useMemo(() => {
    const map = new Map(datasetOperations.map((op) => [op.analysis_id, op]));
    return selectedOperationIds.map((id) => map.get(id)).filter(Boolean);
  }, [datasetOperations, selectedOperationIds]);

  const filteredOperations = useMemo(() => {
    const q = opsSearch.trim().toLowerCase();
    if (!q) return datasetOperations;
    return datasetOperations.filter(
      (op) =>
        op.operation_title.toLowerCase().includes(q) ||
        op.question.toLowerCase().includes(q) ||
        op.description.toLowerCase().includes(q)
    );
  }, [datasetOperations, opsSearch]);

  const handleDatasetChange = (nextId) => {
    setSelectedDatasetId(nextId);
    setOpsSearch('');
    setOpsDropdownOpen(false);
    setErrorMessage(null);
    const matched = datasets.find((d) => d.id === nextId);
    if (matched) setActiveDataset(matched);
  };

  const toggleSection = (sectionKey) => {
    setSelectedSections((prev) =>
      prev.includes(sectionKey)
        ? prev.filter((k) => k !== sectionKey)
        : ALL_SECTION_KEYS.filter((k) => prev.includes(k) || k === sectionKey)
    );
  };

  const toggleOperation = (analysisId) => {
    if (!selectedDatasetId) return;
    setSelectedOpsByDataset((prev) => {
      const current = prev[selectedDatasetId] || [];
      const next = current.includes(analysisId)
        ? current.filter((id) => id !== analysisId)
        : [...current, analysisId];
      return { ...prev, [selectedDatasetId]: next };
    });
  };

  const handleSelectAllOperations = () => {
    if (!selectedDatasetId) return;
    setSelectedOpsByDataset((prev) => ({
      ...prev,
      [selectedDatasetId]: datasetOperations.map((op) => op.analysis_id),
    }));
  };

  const handleClearOperations = () => {
    if (!selectedDatasetId) return;
    setSelectedOpsByDataset((prev) => ({
      ...prev,
      [selectedDatasetId]: [],
    }));
  };

  const handleGenerateReport = async () => {
    if (!selectedDatasetId) {
      setErrorMessage('Please select a dataset before generating a report.');
      return;
    }
    if (selectedSections.length === 0) {
      setErrorMessage('Select at least one report section to include.');
      return;
    }
    setGenerating(true);
    setErrorMessage(null);
    try {
      const rep = await generateDatasetReport(selectedDatasetId, {
        title: customTitle.trim() || null,
        author: preferences.analystName,
        sections: selectedSections,
        selected_operation_ids: selectedOperationIds,
      });
      setActiveReport(rep);
      await loadHistory();
      refreshStatus(true);
      navigate(`/reports/${rep.id}`);
    } catch (err) {
      setErrorMessage(err.message || 'Failed to generate report.');
    } finally {
      setGenerating(false);
    }
  };

  const handleRegenerate = async () => {
    if (!activeReport || regenerating) return;
    setRegenerating(true);
    setErrorMessage(null);
    try {
      const rep = await regenerateReport(activeReport.id, {
        title: activeReport.title,
        author: preferences.analystName,
        sections: activeReport.selected_sections,
        selected_operation_ids: activeReport.selected_operation_ids,
      });
      setActiveReport(rep);
      await loadHistory();
      refreshStatus(true);
    } catch (err) {
      setErrorMessage(err.message || 'Failed to regenerate report.');
    } finally {
      setRegenerating(false);
    }
  };

  const handleDeleteReport = async (reportId) => {
    if (!reportId || deletingId) return;
    setDeletingId(reportId);
    setErrorMessage(null);
    try {
      await deleteReport(reportId);
      await loadHistory();
      refreshStatus(true);
      if (activeReport?.id === reportId) {
        setActiveReport(null);
        navigate('/reports', { replace: true });
      }
    } catch (err) {
      setErrorMessage(err.message || 'Failed to delete report.');
    } finally {
      setDeletingId(null);
    }
  };

  const handleBackToReports = () => {
    setActiveReport(null);
    setErrorMessage(null);
    navigate('/reports');
  };

  // Helper for canonical visible section numbers in preview
  const visibleSectionNumber = useMemo(() => {
    const map = {};
    (activeReport?.selected_sections || []).forEach((key, idx) => {
      map[key] = idx + 1;
    });
    return map;
  }, [activeReport]);

  if (loadingDatasets && datasets.length === 0) {
    return (
      <AppShell
        title="Reports"
        subtitle="Generate professional AI-powered reports from your dataset."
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

  // Document-Style Report Preview Mode
  if (activeReport || loadingReport) {
    const valBadge =
      VALIDATION_BADGE_MAP[activeReport?.metadata?.validation_status || 'pending'] ||
      VALIDATION_BADGE_MAP.pending;
    const selectedSet = new Set(activeReport?.selected_sections || []);

    return (
      <AppShell
        title="Reports"
        subtitle="Generate professional AI-powered reports from your dataset."
      >
        {/* Top Action Bar */}
        <Card className="flex flex-wrap items-center justify-between gap-md no-print">
          <div className="flex items-center gap-sm">
            <Button variant="secondary" icon="arrow_back" onClick={handleBackToReports}>
              Back to Reports
            </Button>
            {activeReport && (
              <Badge variant={valBadge.variant} icon={valBadge.icon}>
                {valBadge.label}
              </Badge>
            )}
          </div>

          {activeReport && (
            <div className="flex flex-wrap items-center gap-sm">
              <Button
                variant="secondary"
                icon={regenerating ? 'sync' : 'refresh'}
                disabled={regenerating}
                onClick={handleRegenerate}
              >
                {regenerating ? 'Regenerating...' : 'Regenerate Report'}
              </Button>
              <a
                href={getReportDownloadUrl(activeReport.id, 'markdown')}
                download
                className="inline-flex items-center gap-xs px-md py-sm rounded bg-surface-container text-on-surface border border-outline-variant font-label text-label-lg hover:border-primary"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  description
                </span>
                <span>Markdown</span>
              </a>
              <a
                href={getReportDownloadUrl(activeReport.id, 'pdf')}
                download
                className="inline-flex items-center gap-sm px-md py-sm rounded bg-primary text-on-primary font-label text-label-lg hover:bg-secondary transition-colors duration-state-change"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  picture_as_pdf
                </span>
                <span>Download PDF</span>
              </a>
            </div>
          )}
        </Card>

        {errorMessage && (
          <Card className="bg-error-container border-error flex items-start gap-sm">
            <span className="material-symbols-outlined text-on-error-container text-title-lg" aria-hidden="true">
              error
            </span>
            <p className="font-body text-body-md text-on-error-container">{errorMessage}</p>
          </Card>
        )}

        {loadingReport && (
          <Card className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
              sync
            </span>
            <p className="font-body text-body-md text-on-surface-variant">
              Loading report preview...
            </p>
          </Card>
        )}

        {!loadingReport && activeReport && (
          <article className="max-w-5xl w-full mx-auto flex flex-col gap-lg">
            {/* Document Cover Header */}
            <Card className="flex flex-col gap-md">
              <div className="flex flex-wrap items-start justify-between gap-md">
                <div className="flex flex-col gap-xs min-w-0">
                  <span className="font-label text-label-sm text-secondary uppercase tracking-wider">
                    Automated BI Report • {activeReport.metadata.report_code}
                  </span>
                  <h2 className="font-headline text-headline-lg text-on-surface">
                    {activeReport.title}
                  </h2>
                  <p className="font-body text-body-md text-on-surface-muted">
                    Generated {activeReport.metadata.generated_at} by Analytix AI • Author:{' '}
                    {activeReport.metadata.author}
                  </p>
                </div>
                <Badge variant={valBadge.variant} icon={valBadge.icon}>
                  {valBadge.label}
                </Badge>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-md pt-md border-t border-outline-variant">
                <div>
                  <p className="font-label text-label-sm text-on-surface-muted">Source Dataset</p>
                  <p className="font-mono text-mono-sm text-on-surface mt-xs truncate">
                    {activeReport.dataset_filename}
                  </p>
                </div>
                <div>
                  <p className="font-label text-label-sm text-on-surface-muted">Dimensions</p>
                  <p className="font-mono text-mono-sm text-on-surface tabular-nums mt-xs">
                    {activeReport.metadata.total_dataset_rows.toLocaleString()} rows ×{' '}
                    {activeReport.metadata.total_dataset_columns} cols
                  </p>
                </div>
                <div>
                  <p className="font-label text-label-sm text-on-surface-muted">
                    Workspace Operations
                  </p>
                  <p className="font-mono text-mono-sm text-on-surface tabular-nums mt-xs">
                    {activeReport.metadata.selected_operations_count} included
                  </p>
                </div>
                <div>
                  <p className="font-label text-label-sm text-on-surface-muted">Sections</p>
                  <p className="font-mono text-mono-sm text-secondary tabular-nums mt-xs">
                    {activeReport.selected_sections.length} / {ALL_SECTION_KEYS.length} active
                  </p>
                </div>
              </div>
            </Card>

            {/* Section 1: Executive Summary */}
            {selectedSet.has('executive_summary') && activeReport.executive_summary && (
              <Card className="flex flex-col gap-md">
                <h3 className="font-headline text-headline-md text-on-surface">
                  {visibleSectionNumber.executive_summary}. Executive Summary
                </h3>
                <p className="font-body text-body-md text-on-surface-variant leading-relaxed">
                  {activeReport.executive_summary}
                </p>
                {activeReport.validation_summary && (
                  <div
                    className={`rounded p-md border ${
                      activeReport.metadata.validation_status === 'failed'
                        ? 'bg-error-container/30 border-error'
                        : activeReport.metadata.validation_status === 'needs_review'
                        ? 'bg-warning-container/30 border-warning'
                        : 'bg-success-container/20 border-success/50'
                    }`}
                  >
                    <p className="font-label text-label-sm text-on-surface uppercase">
                      Validation &amp; Integrity Status
                    </p>
                    <p className="font-body text-body-md text-on-surface mt-xs">
                      {activeReport.validation_summary}
                    </p>
                  </div>
                )}
              </Card>
            )}

            {/* Section 2: Dataset Overview */}
            {selectedSet.has('dataset_overview') && activeReport.dataset_overview && (
              <Card className="flex flex-col gap-md">
                <h3 className="font-headline text-headline-md text-on-surface">
                  {visibleSectionNumber.dataset_overview}. Dataset Overview
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-sm">
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Rows</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.dataset_overview.row_count.toLocaleString()}
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Columns</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.dataset_overview.column_count}
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">File Size</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {formatBytes(activeReport.dataset_overview.file_size_bytes)}
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Missing Cells</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.dataset_overview.missing_cells.toLocaleString()} (
                      {activeReport.dataset_overview.missing_pct}%)
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Duplicates</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.dataset_overview.duplicate_rows.toLocaleString()}
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Encoding</p>
                    <p className="font-mono text-mono-md text-on-surface">
                      {activeReport.dataset_overview.encoding}
                    </p>
                  </div>
                </div>

                {activeReport.dataset_overview.columns.length > 0 && (
                  <div className="w-full overflow-x-auto border border-outline-variant rounded">
                    <table className="w-full text-left border-collapse">
                      <thead className="bg-surface-container border-b border-outline-variant">
                        <tr>
                          <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase">
                            Column
                          </th>
                          <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase">
                            Inferred Type
                          </th>
                          <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase">
                            Dtype
                          </th>
                          <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                            Unique
                          </th>
                          <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                            Missing
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-outline-variant">
                        {activeReport.dataset_overview.columns.map((col) => (
                          <tr key={col.name} className="hover:bg-surface-container/60">
                            <td className="px-md py-sm font-mono text-mono-sm text-on-surface">
                              {col.name}
                            </td>
                            <td className="px-md py-sm font-body text-body-md text-secondary">
                              {col.inferred_type}
                            </td>
                            <td className="px-md py-sm font-mono text-mono-sm text-on-surface-muted">
                              {col.dtype}
                            </td>
                            <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                              {col.unique_count.toLocaleString()}
                            </td>
                            <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                              {col.missing_count.toLocaleString()} ({col.missing_pct}%)
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            )}

            {/* Section 3: Exploratory Data Analysis */}
            {selectedSet.has('exploratory_data_analysis') &&
              activeReport.exploratory_data_analysis && (
                <Card className="flex flex-col gap-md">
                  <h3 className="font-headline text-headline-md text-on-surface">
                    {visibleSectionNumber.exploratory_data_analysis}. Exploratory Data Analysis
                  </h3>

                  {activeReport.exploratory_data_analysis.numeric_stats.length > 0 && (
                    <div className="flex flex-col gap-xs">
                      <h4 className="font-title text-title-md text-on-surface">
                        Numeric Summary Statistics
                      </h4>
                      <div className="w-full overflow-x-auto border border-outline-variant rounded">
                        <table className="w-full text-left border-collapse">
                          <thead className="bg-surface-container border-b border-outline-variant">
                            <tr>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase">
                                Column
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Mean
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Median
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Mode
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Std Dev
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Min
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Max
                              </th>
                              <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase text-right">
                                Outliers
                              </th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-outline-variant">
                            {activeReport.exploratory_data_analysis.numeric_stats.map((ns) => (
                              <tr key={ns.column} className="hover:bg-surface-container/60">
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface">
                                  {ns.column}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.mean)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.median)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.mode)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.std)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.min)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-on-surface text-right tabular-nums">
                                  {formatCellValue(ns.max)}
                                </td>
                                <td className="px-md py-sm font-mono text-mono-sm text-secondary text-right tabular-nums">
                                  {ns.outlier_count.toLocaleString()}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {activeReport.exploratory_data_analysis.categorical_stats.length > 0 && (
                    <div className="flex flex-col gap-xs">
                      <h4 className="font-title text-title-md text-on-surface">
                        Categorical Distributions
                      </h4>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-sm">
                        {activeReport.exploratory_data_analysis.categorical_stats.map((cs) => (
                          <div
                            key={cs.column}
                            className="bg-surface-container border border-outline-variant rounded p-md flex flex-col gap-xs"
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-mono text-mono-sm text-on-surface">
                                {cs.column}
                              </span>
                              <span className="font-mono text-mono-sm text-on-surface-muted tabular-nums">
                                {cs.unique_count.toLocaleString()} unique
                              </span>
                            </div>
                            <p className="font-body text-body-md text-on-surface-variant">
                              Mode: <span className="text-on-surface">{formatCellValue(cs.mode)}</span>
                            </p>
                            {cs.top_values.length > 0 && (
                              <p className="font-mono text-mono-sm text-on-surface-muted">
                                Top:{' '}
                                {cs.top_values
                                  .map((tv) => `${tv.value} (${Number(tv.count).toLocaleString()})`)
                                  .join(', ')}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {activeReport.exploratory_data_analysis.outlier_observations.length > 0 && (
                    <ul className="list-disc list-inside font-body text-body-md text-on-surface-variant">
                      {activeReport.exploratory_data_analysis.outlier_observations.map((obs, idx) => (
                        <li key={idx}>{obs}</li>
                      ))}
                    </ul>
                  )}
                </Card>
              )}

            {/* Section 4: Analysis Results — Selected AI Workspace Operations */}
            {selectedSet.has('analysis_results') && activeReport.analysis_results && (
              <Card className="flex flex-col gap-md">
                <div className="flex flex-wrap items-center justify-between gap-sm">
                  <h3 className="font-headline text-headline-md text-on-surface">
                    {visibleSectionNumber.analysis_results}. Analysis Results
                  </h3>
                  <Badge variant="info" icon="checklist">
                    Selected AI Workspace Operations:{' '}
                    {activeReport.analysis_results.selected_operations.length}
                  </Badge>
                </div>

                {activeReport.analysis_results.selected_operations.length === 0 ? (
                  <p className="font-body text-body-md text-on-surface-muted">
                    {activeReport.analysis_results.empty_message ||
                      'No AI Workspace operations were selected for this report.'}
                  </p>
                ) : (
                  <div className="flex flex-col gap-md">
                    {activeReport.analysis_results.selected_operations.map((op, idx) => {
                      const opBadge =
                        VALIDATION_BADGE_MAP[op.validation_status] || VALIDATION_BADGE_MAP.pending;
                      return (
                        <div
                          key={op.analysis_id}
                          className="bg-surface-container border border-outline-variant rounded-md p-md flex flex-col gap-sm"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-sm">
                            <h4 className="font-title text-title-lg text-on-surface">
                              {idx + 1}. {op.operation_title}
                            </h4>
                            <div className="flex items-center gap-xs">
                              <Badge variant="info">{op.analysis_type}</Badge>
                              <Badge variant={opBadge.variant} icon={opBadge.icon}>
                                {opBadge.label}
                              </Badge>
                            </div>
                          </div>

                          <p className="font-body text-body-md text-on-surface-muted">
                            <strong className="text-on-surface">Original Query:</strong> &ldquo;
                            {op.question}&rdquo;
                          </p>
                          <p className="font-mono text-mono-sm text-secondary">
                            Result: {op.result_summary}
                          </p>
                          <p className="font-body text-body-md text-on-surface-variant">
                            {op.explanation}
                          </p>

                          {op.rows.length > 0 && op.columns.length > 0 && (
                            <div className="w-full overflow-x-auto max-h-64 border border-outline-variant rounded bg-surface">
                              <table className="w-full text-left border-collapse">
                                <thead className="bg-surface-container border-b border-outline-variant sticky top-0">
                                  <tr>
                                    {op.columns.map((col) => (
                                      <th
                                        key={col}
                                        className="px-md py-xs font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap"
                                      >
                                        {col}
                                      </th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-outline-variant">
                                  {op.rows.slice(0, 20).map((r, rIdx) => (
                                    <tr key={rIdx}>
                                      {op.columns.map((col) => (
                                        <td
                                          key={col}
                                          className="px-md py-xs font-mono text-mono-sm text-on-surface whitespace-nowrap"
                                        >
                                          {formatCellValue(r[col])}
                                        </td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}

                          {op.chart && (
                            <AnalysisChart
                              chart={op.chart}
                              analysisId={op.analysis_id}
                              height={280}
                              showTypeSwitcher={false}
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </Card>
            )}

            {/* Section 5: Visualizations */}
            {selectedSet.has('visualizations') && activeReport.visualizations && (
              <Card className="flex flex-col gap-md">
                <h3 className="font-headline text-headline-md text-on-surface">
                  {visibleSectionNumber.visualizations}. Visualizations
                </h3>
                {activeReport.visualizations.charts.length === 0 ? (
                  <p className="font-body text-body-md text-on-surface-muted">
                    {activeReport.visualizations.empty_message ||
                      'No visualizations available for the selected dataset or operations.'}
                  </p>
                ) : (
                  <div className="flex flex-col gap-lg">
                    {activeReport.visualizations.charts.map((viz, idx) => (
                      <div
                        key={`${viz.analysis_id}-${idx}`}
                        className="flex flex-col gap-sm pb-md border-b last:border-b-0 border-outline-variant"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-sm">
                          <h4 className="font-title text-title-lg text-on-surface">{viz.title}</h4>
                          <div className="flex items-center gap-xs">
                            <Badge variant="neutral">{viz.chart_type}</Badge>
                            {viz.columns_used.length > 0 && (
                              <span className="font-mono text-mono-sm text-on-surface-muted">
                                Columns: {viz.columns_used.join(', ')}
                              </span>
                            )}
                          </div>
                        </div>
                        <AnalysisChart
                          chart={viz.chart}
                          analysisId={viz.analysis_id}
                          height={320}
                          showTypeSwitcher={false}
                        />
                        <p className="font-body text-body-md text-on-surface-variant">
                          {viz.explanation}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {/* Section 6: Key Insights */}
            {selectedSet.has('key_insights') && (
              <Card className="flex flex-col gap-md">
                <h3 className="font-headline text-headline-md text-on-surface">
                  {visibleSectionNumber.key_insights}. Key Insights
                </h3>
                {activeReport.key_insights.length === 0 ? (
                  <p className="font-body text-body-md text-on-surface-muted">
                    No key insights were recorded.
                  </p>
                ) : (
                  <div className="flex flex-col gap-sm">
                    {activeReport.key_insights.map((ins, idx) => (
                      <div
                        key={`${ins.category}-${idx}`}
                        className={`bg-surface-container rounded p-md flex flex-col gap-xs ${
                          FINDING_TONE_STYLES[ins.tone] || FINDING_TONE_STYLES.primary
                        }`}
                      >
                        <span className="font-label text-label-sm text-secondary uppercase">
                          {ins.category}
                        </span>
                        <h4 className="font-title text-title-md text-on-surface">
                          {idx + 1}. {ins.title}
                        </h4>
                        <p className="font-body text-body-md text-on-surface-variant">
                          {ins.detail}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}

            {/* Section 7: Data Quality and Cleaning Summary */}
            {selectedSet.has('data_quality') && activeReport.data_quality && (
              <Card className="flex flex-col gap-md">
                <h3 className="font-headline text-headline-md text-on-surface">
                  {visibleSectionNumber.data_quality}. Data Quality and Cleaning Summary
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-sm">
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Missing Cells</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.data_quality.missing_cells.toLocaleString()} (
                      {activeReport.data_quality.missing_pct}%)
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">Duplicate Rows</p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.data_quality.duplicate_rows.toLocaleString()} (
                      {activeReport.data_quality.duplicate_pct}%)
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">
                      Records Before Cleaning
                    </p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.data_quality.records_before_cleaning.toLocaleString()}
                    </p>
                  </div>
                  <div className="bg-surface-container rounded p-sm">
                    <p className="font-label text-label-sm text-on-surface-muted">
                      Records After Cleaning
                    </p>
                    <p className="font-mono text-mono-md text-on-surface tabular-nums">
                      {activeReport.data_quality.records_after_cleaning.toLocaleString()}
                    </p>
                  </div>
                </div>
                <p className="font-body text-body-md text-on-surface-variant">
                  {activeReport.data_quality.cleaning_summary}
                </p>
                {activeReport.data_quality.warnings.length > 0 && (
                  <ul className="list-disc list-inside font-mono text-mono-sm text-warning">
                    {activeReport.data_quality.warnings.map((w, idx) => (
                      <li key={idx}>{w}</li>
                    ))}
                  </ul>
                )}
              </Card>
            )}

            {/* Section 8: Conclusion and Recommendations */}
            {selectedSet.has('conclusion_recommendations') &&
              activeReport.conclusion_recommendations && (
                <Card className="flex flex-col gap-md">
                  <h3 className="font-headline text-headline-md text-on-surface">
                    {visibleSectionNumber.conclusion_recommendations}. Conclusion and
                    Recommendations
                  </h3>
                  <p className="font-body text-body-md text-on-surface-variant leading-relaxed">
                    {activeReport.conclusion_recommendations.overall_conclusion}
                  </p>

                  {activeReport.conclusion_recommendations.data_supported_recommendations.length >
                    0 && (
                    <div className="bg-surface-container rounded p-md flex flex-col gap-xs">
                      <h4 className="font-title text-title-md text-secondary">
                        Data-Supported Recommendations
                      </h4>
                      <ul className="list-disc list-inside font-body text-body-md text-on-surface-variant flex flex-col gap-xs">
                        {activeReport.conclusion_recommendations.data_supported_recommendations.map(
                          (rec, idx) => (
                            <li key={idx}>{rec}</li>
                          )
                        )}
                      </ul>
                    </div>
                  )}

                  {activeReport.conclusion_recommendations.general_suggestions.length > 0 && (
                    <div className="bg-surface-container rounded p-md flex flex-col gap-xs">
                      <h4 className="font-title text-title-md text-on-surface">
                        General Analytical Suggestions
                      </h4>
                      <ul className="list-disc list-inside font-body text-body-md text-on-surface-muted flex flex-col gap-xs">
                        {activeReport.conclusion_recommendations.general_suggestions.map(
                          (sug, idx) => (
                            <li key={idx}>{sug}</li>
                          )
                        )}
                      </ul>
                    </div>
                  )}
                </Card>
              )}
          </article>
        )}
      </AppShell>
    );
  }

  // Main Report Dashboard, Customizer, AI Workspace Operations Selector & History
  return (
    <AppShell
      title="Reports"
      subtitle="Generate professional AI-powered reports from your dataset."
    >
      {errorMessage && (
        <Card className="bg-error-container border-error flex items-start gap-sm">
          <span className="material-symbols-outlined text-on-error-container text-title-lg" aria-hidden="true">
            error
          </span>
          <p className="font-body text-body-md text-on-error-container">{errorMessage}</p>
        </Card>
      )}

      {datasets.length === 0 ? (
        <Card className="max-w-2xl flex flex-col gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-headline-md" aria-hidden="true">
              description
            </span>
            <h2 className="font-headline text-headline-md text-on-surface">
              Upload a Dataset to Generate Reports
            </h2>
          </div>
          <p className="font-body text-body-md text-on-surface-variant">
            Upload a CSV dataset first to compile statistical overviews, selected AI Workspace results, embedded charts, and downloadable PDFs.
          </p>
          <div>
            <Link to="/upload">
              <Button variant="primary" icon="upload_file">
                Upload CSV Dataset
              </Button>
            </Link>
          </div>
        </Card>
      ) : (
        <div className="flex flex-col gap-xl">
          {/* Report Generator Card */}
          <Card className="flex flex-col gap-lg">
            <div className="flex flex-wrap items-end justify-between gap-md">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-md flex-1 min-w-0">
                <label className="flex flex-col gap-xs">
                  <span className="font-label text-label-sm text-on-surface-muted uppercase">
                    Select Dataset
                  </span>
                  <select
                    aria-label="Select Dataset"
                    value={selectedDatasetId}
                    onChange={(e) => handleDatasetChange(e.target.value)}
                    className="w-full bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-body text-body-md focus:outline-none focus:border-primary"
                  >
                    {datasets.map((ds) => (
                      <option key={ds.id} value={ds.id}>
                        {ds.filename} ({ds.row_count.toLocaleString()} rows × {ds.column_count} cols)
                      </option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-xs">
                  <span className="font-label text-label-sm text-on-surface-muted uppercase">
                    Report Title (Optional)
                  </span>
                  <input
                    type="text"
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    maxLength={200}
                    placeholder="Auto-generated from dataset & selected operations"
                    className="w-full bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-body text-body-md placeholder:text-on-surface-muted focus:outline-none focus:border-primary"
                  />
                </label>
              </div>

              <Button
                variant="primary"
                icon={generating ? 'sync' : 'auto_awesome'}
                disabled={!selectedDatasetId || generating || selectedSections.length === 0}
                onClick={handleGenerateReport}
              >
                {generating ? 'Generating Report...' : 'Generate Report'}
              </Button>
            </div>

            {/* Customize Report Sections */}
            <div className="pt-md border-t border-outline-variant flex flex-col gap-sm">
              <div className="flex flex-wrap items-center justify-between gap-sm">
                <div>
                  <h2 className="font-title text-title-lg text-on-surface">Customize Report</h2>
                  <p className="font-body text-body-md text-on-surface-muted">
                    Select which sections to include in the report preview and exported PDF.
                  </p>
                </div>
                <div className="flex items-center gap-xs">
                  <button
                    type="button"
                    onClick={() => setSelectedSections(ALL_SECTION_KEYS)}
                    className="font-label text-label-sm text-secondary hover:underline px-sm py-xs"
                  >
                    Select All
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedSections([])}
                    className="font-label text-label-sm text-on-surface-muted hover:text-on-surface px-sm py-xs"
                  >
                    Clear
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-sm">
                {REPORT_SECTIONS.map((sec) => {
                  const checked = selectedSections.includes(sec.key);
                  return (
                    <label
                      key={sec.key}
                      className={`flex items-center gap-sm px-md py-sm rounded border cursor-pointer transition-colors duration-state-change ${
                        checked
                          ? 'bg-primary-container/30 border-primary/60 text-on-surface'
                          : 'bg-surface-container border-outline-variant text-on-surface-muted'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSection(sec.key)}
                        className="w-4 h-4 rounded bg-surface-void border-outline text-primary focus:ring-primary"
                      />
                      <span className="font-label text-label-lg">{sec.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            {/* Select AI Workspace Operations */}
            <div className="pt-md border-t border-outline-variant flex flex-col gap-sm">
              <div className="flex flex-wrap items-center justify-between gap-sm">
                <div>
                  <h2 className="font-title text-title-lg text-on-surface">
                    Select AI Workspace Operations
                  </h2>
                  <p className="font-body text-body-md text-on-surface-muted">
                    Choose the analysis operations and results from your AI workspace that you want to include in this report.
                  </p>
                </div>
                <Badge variant="info" icon="checklist">
                  {selectedOperationIds.length} selected
                </Badge>
              </div>

              <div ref={dropdownRef} className="relative max-w-2xl">
                <button
                  type="button"
                  aria-haspopup="listbox"
                  aria-expanded={opsDropdownOpen}
                  onClick={() => setOpsDropdownOpen((prev) => !prev)}
                  className="w-full flex items-center justify-between gap-sm px-md py-sm rounded bg-surface-container border border-outline-variant text-on-surface hover:border-primary focus:outline-none focus:border-primary"
                >
                  <span className="font-body text-body-md truncate">
                    Select Operations{' '}
                    {selectedOperationIds.length > 0
                      ? `(${selectedOperationIds.length} selected)`
                      : loadingOperations
                      ? '(Loading...)'
                      : `(${datasetOperations.length} available)`}
                  </span>
                  <span className="material-symbols-outlined text-title-lg text-on-surface-muted" aria-hidden="true">
                    {opsDropdownOpen ? 'expand_less' : 'expand_more'}
                  </span>
                </button>

                {opsDropdownOpen && (
                  <div className="absolute left-0 right-0 mt-xs z-30 bg-surface border border-outline rounded-md shadow-xl flex flex-col overflow-hidden">
                    <div className="p-sm border-b border-outline-variant flex flex-col gap-sm bg-surface-container">
                      <div className="relative flex items-center">
                        <span
                          className="material-symbols-outlined text-on-surface-muted absolute left-2.5 text-title-lg pointer-events-none"
                          aria-hidden="true"
                        >
                          search
                        </span>
                        <input
                          type="search"
                          value={opsSearch}
                          onChange={(e) => setOpsSearch(e.target.value)}
                          placeholder="Search operations by query or type..."
                          aria-label="Search AI Workspace operations"
                          className="w-full rounded bg-surface-void border border-outline-variant pl-9 pr-sm py-xs font-body text-body-md text-on-surface placeholder:text-on-surface-muted focus:outline-none focus:border-primary"
                        />
                      </div>

                      <div className="flex items-center justify-between text-xs">
                        <div className="flex items-center gap-sm">
                          <button
                            type="button"
                            onClick={handleSelectAllOperations}
                            disabled={datasetOperations.length === 0}
                            className="font-label text-label-sm text-secondary hover:underline disabled:opacity-50"
                          >
                            Select All
                          </button>
                          <button
                            type="button"
                            onClick={handleClearOperations}
                            disabled={selectedOperationIds.length === 0}
                            className="font-label text-label-sm text-on-surface-muted hover:text-on-surface disabled:opacity-50"
                          >
                            Clear Selection
                          </button>
                        </div>
                        <span className="font-mono text-mono-sm text-on-surface-muted tabular-nums">
                          {selectedOperationIds.length} / {datasetOperations.length}
                        </span>
                      </div>
                    </div>

                    <div className="max-h-64 overflow-y-auto divide-y divide-outline-variant">
                      {loadingOperations ? (
                        <div className="p-md font-body text-body-md text-on-surface-muted">
                          Loading AI Workspace operations...
                        </div>
                      ) : filteredOperations.length === 0 ? (
                        <div className="p-md font-body text-body-md text-on-surface-muted">
                          {datasetOperations.length === 0
                            ? 'No AI Workspace operations have been run on this dataset yet.'
                            : 'No operations match your search query.'}
                        </div>
                      ) : (
                        filteredOperations.map((op) => {
                          const checked = selectedOperationIds.includes(op.analysis_id);
                          return (
                            <label
                              key={op.analysis_id}
                              className="flex items-start gap-sm px-md py-sm hover:bg-surface-container cursor-pointer"
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleOperation(op.analysis_id)}
                                className="mt-1 w-4 h-4 rounded bg-surface-void border-outline text-primary focus:ring-primary shrink-0"
                              />
                              <div className="min-w-0 flex-1">
                                <p className="font-title text-title-md text-on-surface truncate">
                                  {op.operation_title}
                                </p>
                                <p className="font-body text-body-md text-on-surface-muted text-xs truncate">
                                  {op.description}
                                </p>
                              </div>
                            </label>
                          );
                        })
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* Selected Operations Removable Chips */}
              {selectedOperationObjects.length > 0 && (
                <div className="flex flex-wrap items-center gap-xs pt-xs">
                  {selectedOperationObjects.map((op) => (
                    <span
                      key={op.analysis_id}
                      className="inline-flex items-center gap-xs px-sm py-xs rounded-full bg-primary-container text-on-primary-container border border-primary/50 font-label text-label-sm"
                    >
                      <span className="max-w-[260px] truncate">{op.operation_title}</span>
                      <button
                        type="button"
                        onClick={() => toggleOperation(op.analysis_id)}
                        aria-label={`Remove ${op.operation_title}`}
                        className="hover:text-on-surface flex items-center"
                      >
                        <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                          close
                        </span>
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </Card>

          {/* Report History Section */}
          <section aria-label="Report history" className="flex flex-col gap-md">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <div>
                <h2 className="font-headline text-headline-md text-on-surface">Report History</h2>
                <p className="font-body text-body-md text-on-surface-muted">
                  Previously generated reports stored in SQLite with downloadable PDF exports.
                </p>
              </div>
              <Button
                variant="secondary"
                icon={loadingHistory ? 'sync' : 'refresh'}
                disabled={loadingHistory}
                onClick={loadHistory}
              >
                Refresh
              </Button>
            </div>

            {loadingHistory && reportHistory.length === 0 ? (
              <Card className="flex items-center gap-sm">
                <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
                  sync
                </span>
                <p className="font-body text-body-md text-on-surface-variant">
                  Loading report history...
                </p>
              </Card>
            ) : reportHistory.length === 0 ? (
              <Card className="flex flex-col gap-sm">
                <p className="font-body text-body-md text-on-surface-muted">
                  No reports have been generated yet. Configure your sections and click{' '}
                  <strong className="text-on-surface">Generate Report</strong> above to create your first BI report.
                </p>
              </Card>
            ) : (
              <div className="w-full overflow-x-auto bg-surface border border-outline-variant rounded-md">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-surface-container border-b border-outline-variant">
                    <tr>
                      <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                        Report Title
                      </th>
                      <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                        Dataset Name
                      </th>
                      <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                        Generated Date
                      </th>
                      <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                        Status
                      </th>
                      <th className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                        Actions
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline-variant">
                    {reportHistory.map((item) => {
                      const statusMeta =
                        REPORT_STATUS_BADGE[item.status] || REPORT_STATUS_BADGE.ready;
                      return (
                        <tr
                          key={item.id}
                          className="hover:bg-surface-container transition-colors duration-state-change"
                        >
                          <td className="px-md py-md font-title text-title-md text-on-surface max-w-md">
                            <p className="truncate" title={item.title}>
                              {item.title}
                            </p>
                            <p className="font-mono text-mono-sm text-on-surface-muted mt-0.5">
                              {item.selected_sections.length} sections •{' '}
                              {item.selected_operations_count} operation(s)
                            </p>
                          </td>
                          <td className="px-md py-md font-mono text-mono-sm text-secondary whitespace-nowrap">
                            {item.dataset_filename}
                          </td>
                          <td className="px-md py-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap tabular-nums">
                            {item.created_at}
                          </td>
                          <td className="px-md py-md whitespace-nowrap">
                            <Badge variant={statusMeta.variant} icon={statusMeta.icon}>
                              {statusMeta.label}
                            </Badge>
                          </td>
                          <td className="px-md py-md text-right whitespace-nowrap">
                            <div className="inline-flex items-center justify-end gap-xs">
                              <Link
                                to={`/reports/${item.id}`}
                                className="inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container text-on-surface border border-outline-variant font-label text-label-sm hover:border-primary"
                              >
                                View Report
                              </Link>
                              <a
                                href={getReportDownloadUrl(item.id, 'pdf')}
                                download
                                className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container text-on-primary-container border border-primary/50 font-label text-label-sm hover:border-primary"
                              >
                                Download PDF
                              </a>
                              <button
                                type="button"
                                disabled={deletingId === item.id}
                                onClick={() => handleDeleteReport(item.id)}
                                aria-label={`Delete report ${item.title}`}
                                className="inline-flex items-center justify-center w-8 h-8 rounded bg-surface-container text-on-surface-muted border border-outline-variant hover:text-error hover:border-error disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                                  delete
                                </span>
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </AppShell>
  );
}

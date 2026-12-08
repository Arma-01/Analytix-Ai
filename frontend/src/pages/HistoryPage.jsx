import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { deleteHistoryItem, listHistory } from '../api/client';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const VALIDATION_BADGES = {
  passed: { variant: 'success', icon: 'check_circle', label: 'Passed' },
  needs_review: { variant: 'warning', icon: 'warning', label: 'Needs review' },
  failed: { variant: 'error', icon: 'error', label: 'Failed' },
  pending: { variant: 'neutral', icon: 'hourglass_top', label: 'Pending' },
};

export function HistoryPage() {
  const { datasets, refreshStatus } = useApp();

  const [searchText, setSearchText] = useState('');
  const [selectedDatasetId, setSelectedDatasetId] = useState('');
  const [selectedValidation, setSelectedValidation] = useState('');
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState({ passed: 0, needs_review: 0, failed: 0, pending: 0 });
  const [loading, setLoading] = useState(true);
  const [deletingId, setDeletingId] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);

  const fetchHistory = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const data = await listHistory({
        search: searchText.trim(),
        datasetId: selectedDatasetId,
        validationStatus: selectedValidation,
        limit: 150,
      });
      setItems(data.items || []);
      setTotal(data.total || 0);
      setSummary(data.summary || { passed: 0, needs_review: 0, failed: 0, pending: 0 });
    } catch (err) {
      setErrorMessage(err.message || 'Unable to load analysis history.');
      setItems([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [searchText, selectedDatasetId, selectedValidation]);

  useEffect(() => {
    const timer = setTimeout(() => {
      fetchHistory();
    }, 150);
    return () => clearTimeout(timer);
  }, [fetchHistory]);

  const handleDelete = async (analysisId) => {
    if (!analysisId || deletingId) return;
    setDeletingId(analysisId);
    setErrorMessage(null);
    try {
      await deleteHistoryItem(analysisId);
      await fetchHistory();
      refreshStatus(true);
    } catch (err) {
      setErrorMessage(err.message || 'Failed to delete analysis record.');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <AppShell
      title="Analysis History"
      subtitle="Audit log of previous AI analysis sessions, datasets, and validation outcomes."
    >
      {/* Search, Filters & New Analysis CTA */}
      <Card className="flex flex-col gap-md">
        <div className="flex flex-wrap items-center justify-between gap-md">
          <div className="relative flex items-center w-full sm:max-w-sm">
            <span
              className="material-symbols-outlined text-on-surface-muted absolute left-3 pointer-events-none text-title-lg"
              aria-hidden="true"
            >
              search
            </span>
            <input
              type="search"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="Search queries or datasets..."
              aria-label="Search history"
              className="w-full rounded bg-surface-container border border-outline-variant pl-10 pr-md py-sm font-body text-body-md text-on-surface placeholder:text-on-surface-muted focus:border-primary focus:ring-1 focus:ring-primary focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center gap-sm">
            <select
              aria-label="Filter by dataset"
              value={selectedDatasetId}
              onChange={(e) => setSelectedDatasetId(e.target.value)}
              className="bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-body text-body-md focus:outline-none focus:border-primary"
            >
              <option value="">All Datasets</option>
              {datasets.map((ds) => (
                <option key={ds.id} value={ds.id}>
                  {ds.filename}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by validation status"
              value={selectedValidation}
              onChange={(e) => setSelectedValidation(e.target.value)}
              className="bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-body text-body-md focus:outline-none focus:border-primary"
            >
              <option value="">All Validation States</option>
              <option value="passed">Passed</option>
              <option value="needs_review">Needs review</option>
              <option value="failed">Failed</option>
              <option value="pending">Pending</option>
            </select>

            <Link to="/analysis">
              <Button variant="primary" icon="auto_awesome">
                New Analysis
              </Button>
            </Link>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-sm pt-sm border-t border-outline-variant">
          <span className="font-mono text-mono-sm text-on-surface-muted tabular-nums">
            Showing {items.length} of {total} recorded {total === 1 ? 'session' : 'sessions'}
          </span>
          <div className="flex flex-wrap items-center gap-xs">
            <Badge variant="success" icon="check_circle">
              Passed: {summary.passed || 0}
            </Badge>
            <Badge variant="warning" icon="warning">
              Needs review: {summary.needs_review || 0}
            </Badge>
            <Badge variant="error" icon="error">
              Failed: {summary.failed || 0}
            </Badge>
          </div>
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

      {loading && items.length === 0 ? (
        <Card className="flex items-center gap-sm">
          <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
            sync
          </span>
          <p className="font-body text-body-md text-on-surface-variant">
            Loading persisted analysis history...
          </p>
        </Card>
      ) : items.length === 0 ? (
        <Card className="max-w-2xl flex flex-col gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-headline-md" aria-hidden="true">
              history
            </span>
            <h2 className="font-headline text-headline-md text-on-surface">
              No Matching Analysis Sessions
            </h2>
          </div>
          <p className="font-body text-body-md text-on-surface-variant">
            {searchText || selectedDatasetId || selectedValidation
              ? 'No analysis sessions match your current search or filter criteria.'
              : 'Ask questions in the AI Workspace to build an auditable history of plans, computations, and validation results.'}
          </p>
          <div className="flex flex-wrap gap-sm">
            {(searchText || selectedDatasetId || selectedValidation) && (
              <Button
                variant="secondary"
                onClick={() => {
                  setSearchText('');
                  setSelectedDatasetId('');
                  setSelectedValidation('');
                }}
              >
                Clear Filters
              </Button>
            )}
            <Link to="/analysis">
              <Button variant="primary" icon="auto_awesome">
                Open AI Workspace
              </Button>
            </Link>
          </div>
        </Card>
      ) : (
        <div className="w-full overflow-x-auto bg-surface border border-outline-variant rounded-md">
          <table className="w-full text-left border-collapse">
            <thead className="bg-surface-container border-b border-outline-variant">
              <tr>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                  Query
                </th>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                  Dataset Name
                </th>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                  Type
                </th>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                  Date
                </th>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                  Validation Status
                </th>
                <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {items.map((item) => {
                const valMeta =
                  VALIDATION_BADGES[item.validation_status] || VALIDATION_BADGES.pending;
                const isExecuted = item.status === 'executed';
                const resultsTarget = isExecuted
                  ? `/results/${item.analysis_id}`
                  : `/analysis/${item.dataset_id}`;

                return (
                  <tr key={item.analysis_id} className="hover:bg-surface-container transition-colors duration-state-change">
                    <td className="px-md py-md font-title text-title-md text-on-surface max-w-md">
                      <p className="truncate" title={item.question}>
                        {item.question}
                      </p>
                      {item.intent_summary && (
                        <p className="font-body text-body-md text-on-surface-muted truncate text-xs mt-0.5">
                          {item.intent_summary}
                        </p>
                      )}
                    </td>
                    <td className="px-md py-md font-mono text-mono-sm text-secondary whitespace-nowrap">
                      <Link to={`/datasets/${item.dataset_id}`} className="hover:underline">
                        {item.dataset_filename}
                      </Link>
                    </td>
                    <td className="px-md py-md font-mono text-mono-sm text-on-surface-variant whitespace-nowrap">
                      {item.analysis_type}
                    </td>
                    <td className="px-md py-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap tabular-nums">
                      {item.created_at}
                    </td>
                    <td className="px-md py-md whitespace-nowrap">
                      <Badge variant={valMeta.variant} icon={valMeta.icon}>
                        {valMeta.label}
                      </Badge>
                    </td>
                    <td className="px-md py-md text-right whitespace-nowrap">
                      <div className="inline-flex items-center justify-end gap-xs">
                        <Link
                          to={resultsTarget}
                          className="inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container text-on-surface border border-outline-variant font-label text-label-sm hover:border-primary"
                        >
                          {isExecuted ? 'View Results' : 'Open Workspace'}
                        </Link>
                        {isExecuted && (
                          <Link
                            to={`/reports/analysis/${item.analysis_id}`}
                            className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container text-on-primary-container border border-primary/50 font-label text-label-sm hover:border-primary"
                          >
                            Report
                          </Link>
                        )}
                        <button
                          type="button"
                          disabled={deletingId === item.analysis_id}
                          onClick={() => handleDelete(item.analysis_id)}
                          aria-label={`Delete analysis ${item.question}`}
                          title="Delete analysis record"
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
    </AppShell>
  );
}

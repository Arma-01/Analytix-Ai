import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { getDatasetPreview, getDatasetProfile } from '../api/client';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const PREVIEW_PAGE_SIZE = 25;

const TYPE_BADGE_STYLES = {
  numeric: 'bg-success-container text-on-success-container',
  datetime: 'bg-secondary-container text-on-secondary-container',
  categorical: 'bg-primary-container text-on-primary-container',
  boolean: 'bg-warning-container text-on-warning-container',
  string: 'bg-surface-container-high text-on-surface-variant',
};

function formatNumber(val) {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    return Number.isInteger(val) ? val.toLocaleString() : val.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  return String(val);
}

function formatStatPair(col) {
  if (col.inferred_type === 'numeric') {
    return {
      primary: col.mean !== null ? `Mean: ${formatNumber(col.mean)}` : '—',
      secondary: col.median !== null ? `Median: ${formatNumber(col.median)} • Std: ${formatNumber(col.std)}` : null,
      bounds: col.min !== null && col.max !== null ? `${formatNumber(col.min)} — ${formatNumber(col.max)}` : '—',
    };
  }
  if (col.inferred_type === 'datetime') {
    return {
      primary: col.mode !== null ? String(col.mode) : '—',
      secondary: 'Most frequent date',
      bounds: col.min && col.max ? `${col.min} — ${col.max}` : '—',
    };
  }
  return {
    primary: col.mode !== null ? String(col.mode) : '—',
    secondary: col.top_values?.[0] ? `Top count: ${col.top_values[0].count.toLocaleString()}` : null,
    bounds: `${col.unique_count.toLocaleString()} unique`,
  };
}

function formatTypeSummary(breakdown) {
  if (!breakdown) return '';
  return Object.entries(breakdown)
    .filter(([, count]) => count > 0)
    .map(([kind, count]) => `${count} ${kind}`)
    .join(' • ');
}

export function DatasetsPage() {
  const { datasetId: routeDatasetId } = useParams();
  const navigate = useNavigate();
  const {
    datasets,
    loadingDatasets,
    activeDataset,
    setActiveDataset,
    removeDataset,
  } = useApp();

  const [profile, setProfile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [offset, setOffset] = useState(0);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [detailError, setDetailError] = useState(null);
  const [columnSearch, setColumnSearch] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const selectedDatasetId = routeDatasetId || activeDataset?.id || datasets[0]?.id || null;

  useEffect(() => {
    if (!routeDatasetId || datasets.length === 0) return;
    const found = datasets.find((d) => d.id === routeDatasetId);
    if (found && found.id !== activeDataset?.id) {
      setActiveDataset(found);
    }
  }, [routeDatasetId, datasets, activeDataset?.id, setActiveDataset]);

  const loadDatasetDetails = useCallback(async (id) => {
    if (!id) {
      setProfile(null);
      setPreview(null);
      return;
    }

    setLoadingDetail(true);
    setDetailError(null);
    setOffset(0);
    setConfirmDelete(false);

    try {
      const [profileData, previewData] = await Promise.all([
        getDatasetProfile(id),
        getDatasetPreview(id, 0, PREVIEW_PAGE_SIZE),
      ]);
      setProfile(profileData);
      setPreview(previewData);
    } catch (err) {
      setDetailError(err.message || 'Failed to load dataset profile.');
      setProfile(null);
      setPreview(null);
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    loadDatasetDetails(selectedDatasetId);
  }, [selectedDatasetId, loadDatasetDetails]);

  const handlePageChange = async (nextOffset) => {
    if (!selectedDatasetId) return;
    setLoadingPreview(true);
    try {
      const previewData = await getDatasetPreview(selectedDatasetId, nextOffset, PREVIEW_PAGE_SIZE);
      setPreview(previewData);
      setOffset(nextOffset);
    } catch (err) {
      setDetailError(err.message || 'Failed to load preview page.');
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleSelectDataset = (id) => {
    const target = datasets.find((d) => d.id === id);
    if (target) {
      setActiveDataset(target);
      navigate(`/datasets/${target.id}`);
    }
  };

  const handleDelete = async () => {
    if (!selectedDatasetId) return;
    setDeleting(true);
    try {
      await removeDataset(selectedDatasetId);
      setConfirmDelete(false);
      navigate('/datasets');
    } catch (err) {
      setDetailError(err.message || 'Failed to delete dataset.');
    } finally {
      setDeleting(false);
    }
  };

  const filteredColumns = useMemo(() => {
    if (!profile?.columns) return [];
    const term = columnSearch.trim().toLowerCase();
    if (!term) return profile.columns;
    return profile.columns.filter(
      (c) => c.name.toLowerCase().includes(term) || c.inferred_type.toLowerCase().includes(term)
    );
  }, [profile, columnSearch]);

  if (!loadingDatasets && datasets.length === 0) {
    return (
      <AppShell
        title="Dataset Overview"
        subtitle="Inspect schema, missing values, duplicates, and descriptive statistics."
      >
        <Card className="max-w-3xl flex flex-col gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-headline-md" aria-hidden="true">
              database
            </span>
            <h2 className="font-headline text-headline-md text-on-surface">No Datasets Uploaded Yet</h2>
          </div>
          <p className="font-body text-body-md text-on-surface-variant">
            Upload a CSV file to automatically inspect its column schema, missing values, duplicate rows, descriptive statistics, and tabular preview.
          </p>
          <div>
            <Link to="/upload">
              <Button variant="primary" icon="upload_file">
                Upload First CSV Dataset
              </Button>
            </Link>
          </div>
        </Card>
      </AppShell>
    );
  }

  const quality = profile?.quality;
  const pageStart = preview && preview.total_rows > 0 ? offset + 1 : 0;
  const pageEnd = preview ? Math.min(offset + preview.rows.length, preview.total_rows) : 0;

  return (
    <AppShell
      title={profile?.filename || activeDataset?.filename || 'Dataset Overview'}
      subtitle="Dataset profile, schema types, data quality checks, and tabular preview."
    >
      {/* Dataset Selector & Action Bar */}
      <Card className="flex flex-wrap items-center justify-between gap-md">
        <div className="flex flex-wrap items-center gap-md">
          <label className="flex items-center gap-sm">
            <span className="font-label text-label-sm text-on-surface-muted uppercase">Dataset</span>
            <select
              value={selectedDatasetId || ''}
              onChange={(e) => handleSelectDataset(e.target.value)}
              className="bg-surface-container text-on-surface border border-outline-variant rounded px-md py-sm font-mono text-mono-sm focus:outline-none focus:border-primary"
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename} ({d.row_count.toLocaleString()} rows × {d.column_count} cols)
                </option>
              ))}
            </select>
          </label>

          {quality && (
            <Badge
              variant={quality.status === 'passed' ? 'success' : 'warning'}
              icon={quality.status === 'passed' ? 'check_circle' : 'warning'}
            >
              {quality.status === 'passed' ? 'Quality Passed' : 'Needs Review'}
            </Badge>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-sm">
          {selectedDatasetId && (
            <Link to={`/analysis/${selectedDatasetId}`}>
              <Button variant="primary" icon="auto_awesome">
                Analyze with AI
              </Button>
            </Link>
          )}
          {!confirmDelete ? (
            <Button
              variant="secondary"
              icon="delete"
              disabled={!selectedDatasetId || loadingDetail}
              onClick={() => setConfirmDelete(true)}
            >
              Delete Dataset
            </Button>
          ) : (
            <div className="flex items-center gap-xs bg-error-container border border-error rounded px-sm py-xs">
              <span className="font-label text-label-sm text-on-error-container">Confirm delete?</span>
              <Button variant="ghost" onClick={() => setConfirmDelete(false)} disabled={deleting}>
                Cancel
              </Button>
              <button
                type="button"
                onClick={handleDelete}
                disabled={deleting}
                className="px-sm py-xs rounded bg-error text-on-surface font-label text-label-sm hover:opacity-90 disabled:opacity-50"
              >
                {deleting ? 'Deleting...' : 'Delete'}
              </button>
            </div>
          )}

          <Link to="/analysis">
            <Button variant="primary" icon="auto_awesome">
              Analyze with AI
            </Button>
          </Link>
        </div>
      </Card>

      {detailError && (
        <Card className="bg-error-container border-error">
          <p className="font-body text-body-md text-on-error-container">{detailError}</p>
        </Card>
      )}

      {loadingDetail && (
        <Card>
          <p className="font-body text-body-md text-on-surface-muted">Loading dataset profile and preview...</p>
        </Card>
      )}

      {profile && !loadingDetail && (
        <>
          {/* Summary Metrics */}
          <section aria-label="Dataset summary metrics" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-md">
            <Card className="flex flex-col justify-between gap-xs">
              <p className="font-label text-label-sm text-on-surface-muted">Total Rows</p>
              <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
                {profile.row_count.toLocaleString()}
              </p>
              <p className="font-label text-label-sm text-on-surface-variant">
                Encoding: <span className="font-mono">{profile.encoding.toUpperCase()}</span>
              </p>
            </Card>

            <Card className="flex flex-col justify-between gap-xs">
              <p className="font-label text-label-sm text-on-surface-muted">Total Columns</p>
              <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
                {profile.column_count.toLocaleString()}
              </p>
              <p className="font-label text-label-sm text-secondary truncate">
                {formatTypeSummary(profile.type_breakdown)}
              </p>
            </Card>

            <Card className="flex flex-col justify-between gap-xs">
              <p className="font-label text-label-sm text-on-surface-muted">Missing Values</p>
              <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
                {quality.missing_cells.toLocaleString()}
              </p>
              <p
                className={`font-label text-label-sm ${
                  quality.missing_cells > 0 ? 'text-warning' : 'text-success'
                }`}
              >
                {quality.missing_pct}% of {quality.total_cells.toLocaleString()} total cells
              </p>
            </Card>

            <Card className="flex flex-col justify-between gap-xs">
              <p className="font-label text-label-sm text-on-surface-muted">Duplicate Records</p>
              <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
                {quality.duplicate_rows.toLocaleString()}
              </p>
              <p
                className={`font-label text-label-sm ${
                  quality.duplicate_rows > 0 ? 'text-warning' : 'text-success'
                }`}
              >
                {quality.duplicate_rows > 0
                  ? `${quality.duplicate_pct}% duplicate rows`
                  : 'No exact duplicate rows'}
              </p>
            </Card>
          </section>

          {/* Data Quality Findings */}
          {quality.warnings.length > 0 && (
            <Card className="flex flex-col gap-sm">
              <div className="flex items-center gap-sm">
                <span className="material-symbols-outlined text-warning text-title-lg" aria-hidden="true">
                  fact_check
                </span>
                <h2 className="font-title text-title-lg text-on-surface">Data Quality Findings</h2>
              </div>
              <ul className="grid grid-cols-1 md:grid-cols-2 gap-sm">
                {quality.warnings.map((warning) => (
                  <li
                    key={warning}
                    className="bg-surface-container border border-outline-variant rounded px-md py-sm font-body text-body-md text-on-surface-variant flex items-start gap-xs"
                  >
                    <span className="text-warning font-mono">•</span>
                    <span>{warning}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {/* Column Schema & Statistical Summary */}
          <section aria-label="Column schema and statistical summary" className="flex flex-col gap-md">
            <div className="flex flex-wrap items-center justify-between gap-md">
              <div>
                <h2 className="font-headline text-headline-md text-on-surface">
                  Column Schema &amp; Statistical Summary
                </h2>
                <p className="font-body text-body-md text-on-surface-muted">
                  Inferred data types, null counts, cardinality, and descriptive statistics per column.
                </p>
              </div>
              <input
                type="search"
                value={columnSearch}
                onChange={(e) => setColumnSearch(e.target.value)}
                placeholder="Filter columns or type..."
                className="bg-surface-container text-on-surface placeholder-on-surface-muted border border-outline-variant rounded px-md py-sm font-body text-body-md focus:outline-none focus:border-primary w-full sm:w-64"
              />
            </div>

            <div className="w-full overflow-x-auto bg-surface border border-outline-variant rounded-md">
              <table className="w-full text-left border-collapse">
                <thead className="bg-surface-container border-b border-outline-variant">
                  <tr>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                      Column Name
                    </th>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap">
                      Data Type
                    </th>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                      Missing
                    </th>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                      Unique
                    </th>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                      Mean / Mode
                    </th>
                    <th scope="col" className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap text-right">
                      Min / Max
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-outline-variant">
                  {filteredColumns.map((col) => {
                    const stats = formatStatPair(col);
                    const badgeClass = TYPE_BADGE_STYLES[col.inferred_type] || TYPE_BADGE_STYLES.string;
                    return (
                      <tr key={col.name} className="hover:bg-surface-container">
                        <td className="px-md py-sm whitespace-nowrap">
                          <div className="font-mono text-mono-md text-on-surface">{col.name}</div>
                          <div className="font-mono text-mono-sm text-on-surface-muted">{col.dtype}</div>
                        </td>
                        <td className="px-md py-sm whitespace-nowrap">
                          <span className={`px-sm py-xs rounded font-mono text-mono-sm ${badgeClass}`}>
                            {col.inferred_type}
                          </span>
                        </td>
                        <td className="px-md py-sm font-mono text-mono-md text-right tabular-nums whitespace-nowrap">
                          <span className={col.missing_count > 0 ? 'text-warning' : 'text-on-surface-variant'}>
                            {col.missing_count.toLocaleString()}
                          </span>
                          {col.missing_count > 0 && (
                            <span className="text-on-surface-muted text-mono-sm ml-xs">({col.missing_pct}%)</span>
                          )}
                        </td>
                        <td className="px-md py-sm font-mono text-mono-md text-on-surface text-right tabular-nums whitespace-nowrap">
                          {col.unique_count.toLocaleString()}
                        </td>
                        <td className="px-md py-sm text-right whitespace-nowrap">
                          <div className="font-mono text-mono-md text-on-surface tabular-nums">{stats.primary}</div>
                          {stats.secondary && (
                            <div className="font-mono text-mono-sm text-on-surface-muted tabular-nums">
                              {stats.secondary}
                            </div>
                          )}
                        </td>
                        <td className="px-md py-sm font-mono text-mono-md text-on-surface-muted text-right tabular-nums whitespace-nowrap">
                          {stats.bounds}
                        </td>
                      </tr>
                    );
                  })}
                  {filteredColumns.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-md py-lg text-center font-body text-body-md text-on-surface-muted">
                        No columns match "{columnSearch}".
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Tabular Data Preview */}
          {preview && (
            <section aria-label="Dataset rows preview" className="flex flex-col gap-md">
              <div className="flex flex-wrap items-center justify-between gap-md">
                <div>
                  <h2 className="font-headline text-headline-md text-on-surface">Dataset Preview</h2>
                  <p className="font-body text-body-md text-on-surface-muted tabular-nums">
                    Showing rows {pageStart.toLocaleString()}–{pageEnd.toLocaleString()} of{' '}
                    {preview.total_rows.toLocaleString()}. Scroll horizontally to inspect all columns.
                  </p>
                </div>

                <div className="flex items-center gap-sm">
                  <Button
                    variant="secondary"
                    icon="chevron_left"
                    disabled={offset === 0 || loadingPreview}
                    onClick={() => handlePageChange(Math.max(0, offset - PREVIEW_PAGE_SIZE))}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="secondary"
                    icon="chevron_right"
                    disabled={offset + PREVIEW_PAGE_SIZE >= preview.total_rows || loadingPreview}
                    onClick={() => handlePageChange(offset + PREVIEW_PAGE_SIZE)}
                  >
                    Next
                  </Button>
                </div>
              </div>

              <div className="w-full overflow-x-auto bg-surface border border-outline-variant rounded-md">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-surface-container border-b border-outline-variant">
                    <tr>
                      <th scope="col" className="px-md py-sm font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                        #
                      </th>
                      {preview.columns.map((colName) => (
                        <th
                          key={colName}
                          scope="col"
                          className="px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap"
                        >
                          {colName}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline-variant">
                    {preview.rows.map((row, idx) => (
                      <tr key={offset + idx} className="hover:bg-surface-container">
                        <td className="px-md py-sm font-mono text-mono-sm text-on-surface-muted tabular-nums whitespace-nowrap">
                          {offset + idx + 1}
                        </td>
                        {preview.columns.map((colName) => {
                          const cellValue = row[colName];
                          const isNull = cellValue === null || cellValue === undefined || cellValue === '';
                          return (
                            <td
                              key={colName}
                              className="px-md py-sm font-mono text-mono-md whitespace-nowrap max-w-xs truncate"
                              title={isNull ? 'null' : String(cellValue)}
                            >
                              {isNull ? (
                                <span className="text-on-surface-muted italic">null</span>
                              ) : (
                                <span className="text-on-surface-variant">{String(cellValue)}</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </AppShell>
  );
}

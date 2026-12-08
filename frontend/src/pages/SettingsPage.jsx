import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getWorkspaceDiagnostics } from '../api/client';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let value = bytes;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  return `${value >= 10 || unitIdx === 0 ? value.toFixed(0) : value.toFixed(2)} ${units[unitIdx]}`;
}

function getInitials(name) {
  const parts = (name || 'AA').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'AA';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function SettingsPage() {
  const { preferences, updatePreferences, purgeWorkspace } = useApp();

  const [analystName, setAnalystName] = useState(preferences.analystName);
  const [analystRole, setAnalystRole] = useState(preferences.analystRole);
  const [showPlanByDefault, setShowPlanByDefault] = useState(preferences.showPlanByDefault);
  const [savedNotice, setSavedNotice] = useState(false);

  const [diagnostics, setDiagnostics] = useState(null);
  const [loadingDiagnostics, setLoadingDiagnostics] = useState(true);
  const [errorMessage, setErrorMessage] = useState(null);

  const [confirmPurgeOpen, setConfirmPurgeOpen] = useState(false);
  const [purging, setPurging] = useState(false);
  const [purgeSummary, setPurgeSummary] = useState(null);

  const loadDiagnostics = useCallback(async () => {
    setLoadingDiagnostics(true);
    setErrorMessage(null);
    try {
      const data = await getWorkspaceDiagnostics();
      setDiagnostics(data);
    } catch (err) {
      setErrorMessage(err.message || 'Unable to load workspace diagnostics.');
    } finally {
      setLoadingDiagnostics(false);
    }
  }, []);

  useEffect(() => {
    loadDiagnostics();
  }, [loadDiagnostics]);

  const handleSaveSettings = (event) => {
    event.preventDefault();
    updatePreferences({
      analystName: analystName.trim() || 'Analytix AI Analyst',
      analystRole: analystRole.trim() || 'Data Analyst',
      showPlanByDefault,
    });
    setSavedNotice(true);
    setTimeout(() => setSavedNotice(false), 2500);
  };

  const handleConfirmPurge = async () => {
    if (purging) return;
    setPurging(true);
    setErrorMessage(null);
    try {
      const res = await purgeWorkspace();
      setPurgeSummary(res);
      setConfirmPurgeOpen(false);
      await loadDiagnostics();
    } catch (err) {
      setErrorMessage(err.message || 'Failed to purge workspace data.');
    } finally {
      setPurging(false);
    }
  };

  return (
    <AppShell
      title="Settings"
      subtitle="Manage your analyst profile, autonomous AI engine diagnostics, preferences, and stored datasets."
    >
      <form onSubmit={handleSaveSettings} className="max-w-4xl flex flex-col gap-xl">
        {/* Top Save Action Strip */}
        <Card className="flex flex-wrap items-center justify-between gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-title-lg" aria-hidden="true">
              settings
            </span>
            <p className="font-body text-body-md text-on-surface-variant">
              Analyst metadata is embedded in generated reports; API credentials remain strictly server-side in{' '}
              <code className="font-mono text-mono-sm text-secondary">backend/.env</code>.
            </p>
          </div>
          <div className="flex items-center gap-sm">
            {savedNotice && (
              <Badge variant="success" icon="check_circle">
                Saved
              </Badge>
            )}
            <Button type="submit" variant="primary" icon="save">
              Save Changes
            </Button>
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

        {purgeSummary && (
          <Card className="bg-success-container/30 border-success flex items-start gap-sm">
            <span className="material-symbols-outlined text-success text-title-lg" aria-hidden="true">
              check_circle
            </span>
            <p className="font-body text-body-md text-on-surface">
              Workspace cleared: removed {purgeSummary.deleted_datasets} dataset(s),{' '}
              {purgeSummary.deleted_analyses} analysis record(s), and{' '}
              {purgeSummary.deleted_reports} report(s) ({formatBytes(purgeSummary.freed_bytes)} freed).
            </p>
          </Card>
        )}

        {/* 1. Profile Settings */}
        <Card className="flex flex-col gap-md">
          <h2 className="font-headline text-headline-md text-on-surface">Profile Settings</h2>
          <div className="flex items-center gap-md pb-md border-b border-outline-variant">
            <div className="w-12 h-12 rounded-full bg-surface-container-high border border-outline flex items-center justify-center font-headline text-headline-md text-secondary shrink-0">
              {getInitials(analystName)}
            </div>
            <div>
              <p className="font-title text-title-lg text-on-surface">
                {analystName.trim() || 'Analytix AI Analyst'}
              </p>
              <p className="font-body text-body-md text-on-surface-muted">
                {analystRole.trim() || 'Data Analyst'} • Local Analytical Workbench
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-md">
            <label className="flex flex-col gap-xs">
              <span className="font-label text-label-lg text-on-surface">Full Name</span>
              <input
                type="text"
                value={analystName}
                onChange={(e) => setAnalystName(e.target.value)}
                maxLength={120}
                className="w-full rounded bg-surface-container border border-outline-variant px-md py-sm font-body text-body-md text-on-surface focus:border-primary focus:ring-1 focus:ring-primary focus:outline-none"
              />
            </label>
            <label className="flex flex-col gap-xs">
              <span className="font-label text-label-lg text-on-surface">Role Title</span>
              <input
                type="text"
                value={analystRole}
                onChange={(e) => setAnalystRole(e.target.value)}
                maxLength={120}
                className="w-full rounded bg-surface-container border border-outline-variant px-md py-sm font-body text-body-md text-on-surface focus:border-primary focus:ring-1 focus:ring-primary focus:outline-none"
              />
            </label>
          </div>
        </Card>

        {/* 2. AI Configuration & Server Diagnostics */}
        <Card className="flex flex-col gap-md">
          <div className="flex items-center justify-between gap-sm">
            <div className="flex items-center gap-sm">
              <span className="material-symbols-outlined text-primary text-title-lg" aria-hidden="true">
                tune
              </span>
              <h2 className="font-headline text-headline-md text-on-surface">
                AI Engine &amp; Server Diagnostics
              </h2>
            </div>
            {loadingDiagnostics ? (
              <Badge variant="neutral" icon="sync">
                Checking
              </Badge>
            ) : diagnostics?.gemini_configured ? (
              <Badge variant="success" icon="check_circle">
                Gemini Key Configured
              </Badge>
            ) : (
              <Badge variant="warning" icon="warning">
                API Key Pending
              </Badge>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-md">
            <div className="bg-surface-container border border-outline-variant rounded p-md">
              <p className="font-label text-label-sm text-on-surface-muted uppercase">
                Active Gemini Model
              </p>
              <p className="font-mono text-mono-sm text-on-surface mt-xs">
                {diagnostics?.gemini_model || '—'}
              </p>
            </div>
            <div className="bg-surface-container border border-outline-variant rounded p-md">
              <p className="font-label text-label-sm text-on-surface-muted uppercase">
                Validation Mode
              </p>
              <p className="font-mono text-mono-sm text-success mt-xs">
                Strict Independent Cross-Check
              </p>
            </div>
            <div className="bg-surface-container border border-outline-variant rounded p-md">
              <p className="font-label text-label-sm text-on-surface-muted uppercase">
                Max CSV Upload Limit
              </p>
              <p className="font-mono text-mono-sm text-on-surface tabular-nums mt-xs">
                {diagnostics ? `${diagnostics.max_upload_mb} MB` : '—'}
              </p>
            </div>
          </div>

          <label className="flex items-center justify-between gap-md pt-sm border-t border-outline-variant cursor-pointer">
            <div>
              <p className="font-title text-title-md text-on-surface">
                Expand AI-generated analysis plan by default
              </p>
              <p className="font-label text-label-sm text-on-surface-muted">
                Automatically expands structured plan steps, validation checks, and JSON in AI Workspace.
              </p>
            </div>
            <input
              type="checkbox"
              checked={showPlanByDefault}
              onChange={(e) => setShowPlanByDefault(e.target.checked)}
              className="w-5 h-5 rounded bg-surface-container border-outline text-primary focus:ring-primary"
            />
          </label>
        </Card>

        {/* 3. Application Preferences */}
        <Card className="flex flex-col gap-md">
          <h2 className="font-headline text-headline-md text-on-surface">
            Application Preferences
          </h2>
          <div className="flex flex-col gap-md">
            <div className="flex items-center justify-between gap-md">
              <div>
                <p className="font-title text-title-md text-on-surface">Default Chart Library</p>
                <p className="font-label text-label-sm text-on-surface-muted">
                  Interactive Plotly charts with PNG/CSV export and validation gating.
                </p>
              </div>
              <span className="px-md py-xs rounded bg-surface-container border border-outline-variant font-mono text-mono-sm text-secondary">
                Plotly Interactive
              </span>
            </div>

            <div className="flex items-center justify-between gap-md pt-sm border-t border-outline-variant">
              <div>
                <p className="font-title text-title-md text-on-surface">High-Contrast Dark Mode</p>
                <p className="font-label text-label-sm text-on-surface-muted">
                  Locked to Analytix AI Dark (#000000 / #111111).
                </p>
              </div>
              <Badge variant="info" icon="dark_mode">
                Active
              </Badge>
            </div>
          </div>
        </Card>

        {/* 4. Data Management */}
        <Card className="flex flex-col gap-md">
          <h2 className="font-headline text-headline-md text-on-surface">Data Management</h2>
          <div className="flex flex-wrap items-center justify-between gap-md bg-surface-container rounded p-md">
            <div>
              <p className="font-title text-title-md text-on-surface">Workspace Storage Usage</p>
              <p className="font-mono text-mono-sm text-on-surface-muted tabular-nums mt-xs">
                {diagnostics
                  ? `${diagnostics.counts.datasets} datasets • ${formatBytes(
                      diagnostics.storage_bytes
                    )} used • ${diagnostics.counts.analyses} analyses • ${
                      diagnostics.counts.reports
                    } reports`
                  : 'Loading storage metrics...'}
              </p>
            </div>
            <Link to="/datasets">
              <Button variant="secondary" icon="database">
                Manage Datasets
              </Button>
            </Link>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-md pt-md border-t border-outline-variant">
            <div>
              <p className="font-title text-title-md text-error">
                Clear Analysis History &amp; Cached Datasets
              </p>
              <p className="font-label text-label-sm text-on-surface-muted">
                Permanently removes uploaded CSVs, conversations, analyses, and reports from this workspace.
              </p>
            </div>
            <Button
              type="button"
              variant="danger"
              icon="delete"
              onClick={() => setConfirmPurgeOpen(true)}
            >
              Purge Workspace Data
            </Button>
          </div>
        </Card>
      </form>

      {/* Purge Confirmation Dialog */}
      {confirmPurgeOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="purge-workspace-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-md bg-surface-void/80"
        >
          <div className="w-full max-w-md bg-surface border border-outline rounded-md p-lg flex flex-col gap-md shadow-xl">
            <div className="flex items-start gap-sm">
              <span className="material-symbols-outlined text-error text-headline-md shrink-0" aria-hidden="true">
                warning
              </span>
              <div className="flex flex-col gap-xs">
                <h2 id="purge-workspace-title" className="font-headline text-headline-md text-on-surface">
                  Purge Workspace Data
                </h2>
                <p className="font-body text-body-md text-on-surface-variant">
                  This will permanently delete all uploaded CSV files, analysis history, conversations, and generated reports from SQLite and disk.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-sm pt-xs">
              <Button
                variant="secondary"
                disabled={purging}
                onClick={() => setConfirmPurgeOpen(false)}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                icon="delete"
                disabled={purging}
                onClick={handleConfirmPurge}
              >
                {purging ? 'Purging...' : 'Confirm Purge'}
              </Button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

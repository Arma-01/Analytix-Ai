import { Link } from 'react-router-dom';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const WORKFLOW_PIPELINE = [
  {
    step: '01',
    title: 'AI Plans',
    description: 'Gemini converts natural language questions into a strict JSON analysis plan.',
    status: 'Phase 3 Ready',
    to: '/analysis',
  },
  {
    step: '02',
    title: 'Python Computes',
    description: 'Allow-listed Pandas & NumPy functions execute deterministic calculations.',
    status: 'Phase 4 Ready',
    to: '/analysis',
  },
  {
    step: '03',
    title: 'Validation Checks',
    description: 'Independent cross-checks verify counts, rankings, and finite numeric outputs.',
    status: 'Phase 5 Ready',
    to: '/analysis',
  },
  {
    step: '04',
    title: 'Visualization Presents',
    description: 'Plotly renders interactive charts with insights grounded in verified data.',
    status: 'Phase 6 Ready',
    to: '/results',
  },
];

export function DashboardPage() {
  const { backendStatus, loadingStatus, statusError, refreshStatus, datasets, setActiveDataset } = useApp();

  const counts = backendStatus?.counts || { datasets: 0, analyses: 0, reports: 0 };

  return (
    <AppShell
      title="Dashboard Overview"
      subtitle="Autonomous intelligence across your uploaded datasets and validated queries."
    >
      {/* Live Foundation Status Banner */}
      <Card className="flex flex-wrap items-center justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <div className="flex items-center gap-sm">
            <h2 className="font-headline text-headline-md text-on-surface">System Foundation</h2>
            {loadingStatus ? (
              <Badge variant="neutral" icon="sync">
                Connecting
              </Badge>
            ) : statusError ? (
              <Badge variant="error" icon="error">
                Disconnected
              </Badge>
            ) : (
              <Badge variant="success" icon="check_circle">
                {backendStatus?.phase || 'Phase 1 - Foundation'}
              </Badge>
            )}
          </div>
          <p className="font-body text-body-md text-on-surface-muted">
            {statusError
              ? statusError
              : backendStatus
              ? `FastAPI backend and SQLite database (${backendStatus.database}) are active. Gemini API key: ${
                  backendStatus.gemini_configured ? 'configured' : 'not set in backend/.env'
                }.`
              : 'Verifying connection between React frontend and FastAPI backend...'}
          </p>
        </div>

        <div className="flex items-center gap-sm">
          <Button variant="secondary" icon="refresh" onClick={refreshStatus} disabled={loadingStatus}>
            Refresh Status
          </Button>
          <Link to="/reports">
            <Button variant="secondary" icon="description">
              Reports
            </Button>
          </Link>
          <Link to="/upload">
            <Button variant="primary" icon="upload_file">
              Upload Dataset
            </Button>
          </Link>
        </div>
      </Card>

      {/* Real Database Metrics (no dummy numbers) */}
      <section aria-label="Platform metrics" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-md">
        <Card className="flex flex-col justify-between gap-sm">
          <header className="flex items-center justify-between gap-sm">
            <h2 className="font-title text-title-md text-on-surface-variant">Uploaded Datasets</h2>
            <span className="material-symbols-outlined text-primary text-title-lg" aria-hidden="true">
              database
            </span>
          </header>
          <div>
            <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
              {counts.datasets}
            </p>
            <p className="font-label text-label-sm text-on-surface-muted mt-xs">Stored in SQLite</p>
          </div>
        </Card>

        <Card className="flex flex-col justify-between gap-sm">
          <header className="flex items-center justify-between gap-sm">
            <h2 className="font-title text-title-md text-on-surface-variant">Analyses Run</h2>
            <span className="material-symbols-outlined text-secondary text-title-lg" aria-hidden="true">
              analytics
            </span>
          </header>
          <div>
            <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
              {counts.analyses}
            </p>
            <p className="font-label text-label-sm text-on-surface-muted mt-xs">Validated computations</p>
          </div>
        </Card>

        <Card className="flex flex-col justify-between gap-sm">
          <header className="flex items-center justify-between gap-sm">
            <h2 className="font-title text-title-md text-on-surface-variant">Generated Reports</h2>
            <span className="material-symbols-outlined text-primary text-title-lg" aria-hidden="true">
              description
            </span>
          </header>
          <div>
            <p className="font-display text-display-lg-mobile lg:text-display-lg text-on-surface tabular-nums">
              {counts.reports}
            </p>
            <p className="font-label text-label-sm text-on-surface-muted mt-xs">Exportable summaries</p>
          </div>
        </Card>

        <Card className="flex flex-col justify-between gap-sm">
          <header className="flex items-center justify-between gap-sm">
            <h2 className="font-title text-title-md text-on-surface-variant">Gemini AI Planner</h2>
            <span className="material-symbols-outlined text-secondary text-title-lg" aria-hidden="true">
              auto_awesome
            </span>
          </header>
          <div>
            <p className="font-headline text-headline-md text-on-surface">
              {backendStatus?.gemini_configured ? 'Key Configured' : 'Pending Key'}
            </p>
            <p className="font-label text-label-sm text-on-surface-muted mt-xs">
              Server-side .env only
            </p>
          </div>
        </Card>
      </section>

      {/* Uploaded Datasets Quick Access */}
      {datasets.length > 0 && (
        <section aria-label="Uploaded datasets" className="flex flex-col gap-md">
          <div className="flex flex-wrap items-center justify-between gap-sm">
            <div>
              <h2 className="font-headline text-headline-md text-on-surface">Recent Datasets</h2>
              <p className="font-body text-body-md text-on-surface-muted">
                Select an uploaded CSV dataset to inspect its automated profile and tabular preview.
              </p>
            </div>
            <Link to="/datasets">
              <Button variant="secondary" icon="database">
                View All Datasets
              </Button>
            </Link>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-md">
            {datasets.slice(0, 3).map((ds) => (
              <Link
                key={ds.id}
                to={`/datasets/${ds.id}`}
                onClick={() => setActiveDataset(ds)}
                className="block h-full"
              >
                <Card interactive className="h-full flex flex-col justify-between gap-md">
                  <div className="flex items-start justify-between gap-sm">
                    <div className="min-w-0">
                      <h3 className="font-title text-title-lg text-on-surface truncate">{ds.filename}</h3>
                      <p className="font-mono text-mono-sm text-on-surface-muted tabular-nums mt-xs">
                        {ds.row_count.toLocaleString()} rows × {ds.column_count} cols
                      </p>
                    </div>
                    <Badge
                      variant={ds.quality_status === 'passed' ? 'success' : 'warning'}
                      icon={ds.quality_status === 'passed' ? 'check_circle' : 'warning'}
                    >
                      {ds.quality_status === 'passed' ? 'Passed' : 'Needs Review'}
                    </Badge>
                  </div>
                  <div className="flex items-center justify-between font-mono text-mono-sm text-on-surface-muted tabular-nums pt-sm border-t border-outline-variant">
                    <span>Missing: {ds.missing_pct}%</span>
                    <span>Duplicates: {ds.duplicate_rows.toLocaleString()}</span>
                  </div>
                </Card>
              </Link>
            ))}
          </div>
        </section>
      )}

      {/* Core Architecture Workflow */}
      <section aria-label="Core analytical pipeline" className="flex flex-col gap-md">
        <div>
          <h2 className="font-headline text-headline-md text-on-surface">Core Analytical Workflow</h2>
          <p className="font-body text-body-md text-on-surface-muted">
            Every query follows a strict four-stage verification pipeline without unrestricted code execution.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-md">
          {WORKFLOW_PIPELINE.map((item) => (
            <Link key={item.step} to={item.to} className="block h-full">
              <Card interactive className="h-full flex flex-col justify-between gap-md">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-mono-sm text-secondary">{item.step}</span>
                  <Badge variant="neutral">{item.status}</Badge>
                </div>
                <div className="flex flex-col gap-xs">
                  <h3 className="font-title text-title-lg text-on-surface">{item.title}</h3>
                  <p className="font-body text-body-md text-on-surface-muted">{item.description}</p>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      </section>
    </AppShell>
  );
}

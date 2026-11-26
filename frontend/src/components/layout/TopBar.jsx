import { Link } from 'react-router-dom';
import { useApp } from '../../context/AppContext';
import { Badge } from '../ui/Badge';

export function TopBar({ title, subtitle }) {
  const { backendStatus, loadingStatus, statusError, activeDataset } = useApp();

  return (
    <header className="sticky top-0 z-10 bg-surface-void border-b border-outline-variant px-lg py-md flex flex-wrap items-center justify-between gap-md">
      <div className="min-w-0">
        <h1 className="font-headline text-headline-lg text-on-surface">{title}</h1>
        {subtitle && <p className="font-body text-body-md text-on-surface-muted">{subtitle}</p>}
      </div>

      <div className="flex flex-wrap items-center gap-sm">
        {loadingStatus ? (
          <Badge variant="neutral" icon="sync">
            Checking API...
          </Badge>
        ) : statusError ? (
          <Badge variant="error" icon="cloud_off">
            Backend Offline
          </Badge>
        ) : (
          <Badge variant="success" icon="check_circle">
            API Connected
          </Badge>
        )}

        <span className="inline-flex items-center gap-xs px-sm py-xs rounded-full bg-surface-container border border-outline-variant font-mono text-mono-sm text-on-surface-variant">
          <span className="material-symbols-outlined text-secondary text-label-lg" aria-hidden="true">
            table_chart
          </span>
          <span>{activeDataset ? activeDataset.filename : 'No active dataset'}</span>
        </span>

        {backendStatus && (
          <Link
            to="/upload"
            className="inline-flex items-center justify-center gap-sm px-md py-sm rounded bg-primary text-on-primary font-label text-label-lg hover:bg-secondary transition-colors duration-state-change"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              upload_file
            </span>
            <span>Upload CSV</span>
          </Link>
        )}
      </div>
    </header>
  );
}

import { NavLink } from 'react-router-dom';
import { useApp } from '../../context/AppContext';

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: 'dashboard', end: true },
  { to: '/datasets', label: 'Datasets', icon: 'database' },
  { to: '/upload', label: 'Upload CSV', icon: 'upload_file' },
  { to: '/analysis', label: 'AI Workspace', icon: 'auto_awesome' },
  { to: '/results', label: 'Visualizations', icon: 'bar_chart' },
  { to: '/reports', label: 'Reports', icon: 'description' },
  { to: '/history', label: 'History', icon: 'history' },
  { to: '/settings', label: 'Settings', icon: 'settings' },
];

export function BrandLogo() {
  return (
    <div className="flex items-center gap-sm">
      <svg className="w-7 h-7 text-primary shrink-0" viewBox="0 0 28 28" fill="none" aria-hidden="true">
        <rect x="2" y="2" width="24" height="24" rx="6" stroke="currentColor" strokeWidth="2" />
        <path
          d="M8 19L12.5 11L16.5 15.5L20 9"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="20" cy="9" r="2" fill="currentColor" />
      </svg>
      <span className="font-headline text-headline-md text-on-surface">Analytix AI</span>
    </div>
  );
}

export function Sidebar({ isOpen, onClose }) {
  const { backendStatus } = useApp();

  return (
    <>
      {isOpen && (
        <div
          className="fixed inset-0 z-20 bg-surface-void/70 lg:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        aria-label="Sidebar Navigation"
        className={`${
          isOpen ? 'fixed inset-y-0 left-0 flex h-full' : 'hidden'
        } lg:flex lg:flex-col lg:h-full w-60 shrink-0 bg-surface border-r border-outline-variant z-30 overflow-hidden no-print`}
      >
        <div className="shrink-0 px-lg py-md border-b border-outline-variant flex items-center justify-between">
          <BrandLogo />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="lg:hidden text-on-surface-muted hover:text-on-surface"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              close
            </span>
          </button>
        </div>

        <nav aria-label="Primary Navigation" className="flex-1 min-h-0 px-sm py-md flex flex-col gap-xs overflow-y-auto">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              onClick={onClose}
              className={({ isActive }) =>
                `flex items-center gap-sm px-md py-sm rounded font-label text-label-lg border transition-colors duration-state-change ${
                  isActive
                    ? 'bg-primary-container text-on-primary-container border-primary'
                    : 'text-on-surface-variant hover:bg-surface-container hover:text-on-surface border-transparent'
                }`
              }
            >
              <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                {item.icon}
              </span>
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="shrink-0 p-md border-t border-outline-variant flex items-center justify-between gap-sm">
          <div className="min-w-0">
            <p className="font-title text-title-md text-on-surface truncate">Analytix Core</p>
            <p className="font-mono text-mono-sm text-on-surface-muted truncate">
              {backendStatus?.phase || 'Phase 7 • Local'}
            </p>
          </div>
          <span className="w-2.5 h-2.5 rounded-full bg-primary shrink-0" title="Foundation Active" />
        </div>
      </aside>
    </>
  );
}

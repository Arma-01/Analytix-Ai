import { useState } from 'react';
import { BrandLogo, Sidebar } from './Sidebar';
import { TopBar } from './TopBar';

export function AppShell({ title, subtitle, fullHeight = false, children }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  return (
    <div className="h-screen h-dvh overflow-hidden bg-surface-void text-on-surface flex flex-col lg:flex-row print-reset">
      <div className="lg:hidden shrink-0 z-30 bg-surface border-b border-outline-variant px-md py-sm flex items-center justify-between no-print">
        <BrandLogo />
        <button
          type="button"
          onClick={() => setSidebarOpen((prev) => !prev)}
          aria-label="Toggle navigation"
          className="inline-flex items-center justify-center w-9 h-9 rounded bg-surface-container text-on-surface-variant border border-outline-variant"
        >
          <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
            menu
          </span>
        </button>
      </div>

      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <div className="flex-1 min-w-0 min-h-0 flex flex-col print-reset">
        <TopBar title={title} subtitle={subtitle} />
        {fullHeight ? (
          <main className="flex-1 min-h-0 p-md lg:p-lg max-w-7xl w-full mx-auto flex flex-col gap-md overflow-hidden print-reset">
            {children}
          </main>
        ) : (
          <div className="flex-1 min-h-0 overflow-y-auto print-reset">
            <main className="p-lg lg:p-xl max-w-7xl w-full mx-auto flex flex-col gap-xl print-reset">
              {children}
            </main>
          </div>
        )}
      </div>
    </div>
  );
}

import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppProvider } from './context/AppContext';
import { DashboardPage } from './pages/DashboardPage';
import { DatasetsPage } from './pages/DatasetsPage';
import { PlaceholderPage } from './pages/PlaceholderPage';
import { UploadPage } from './pages/UploadPage';

export function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/datasets" element={<DatasetsPage />} />
          <Route path="/datasets/:datasetId" element={<DatasetsPage />} />
          <Route path="/upload" element={<UploadPage />} />
          <Route
            path="/analysis"
            element={
              <PlaceholderPage
                title="AI Analysis Workspace"
                subtitle="Ask natural-language questions and inspect Gemini's structured analysis plan."
                phase="Phases 3–4"
                description="Natural language query parsing, Gemini structured JSON planning, and allow-listed Pandas/NumPy execution will be implemented in Phases 3 and 4."
              />
            }
          />
          <Route
            path="/results"
            element={
              <PlaceholderPage
                title="Visualization & Results"
                subtitle="Independent validation status, interactive Plotly charts, and grounded insights."
                phase="Phases 5–6"
                description="Validation verification checks and interactive Plotly visualizations will be implemented in Phases 5 and 6."
              />
            }
          />
          <Route
            path="/reports"
            element={
              <PlaceholderPage
                title="Analytical Reports"
                subtitle="Generate and download structured analytical reports."
                phase="Phase 7"
                description="Report generation and export will be implemented in Phase 7."
              />
            }
          />
          <Route
            path="/history"
            element={
              <PlaceholderPage
                title="Analysis History"
                subtitle="Review previous queries, plans, and validation records."
                phase="Phase 7"
                description="Persistent analysis history and quick re-opening of past results will be implemented in Phase 7."
              />
            }
          />
          <Route
            path="/settings"
            element={
              <PlaceholderPage
                title="Settings"
                subtitle="Platform configuration and environment status."
                phase="Phase 7"
                description="Application preferences and server configuration diagnostics will be finalized in Phase 7."
              />
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AppProvider>
  );
}

export default App;

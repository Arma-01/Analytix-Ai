const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(message, status, details = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.details = details;
  }
}

export async function apiRequest(path, options = {}) {
  const url = `${API_BASE_URL}${path}`;
  const isFormData = options.body instanceof FormData;

  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...(options.headers || {}),
  };

  let response;
  try {
    response = await fetch(url, { ...options, headers });
  } catch (networkError) {
    throw new ApiError(
      'Unable to reach the Analytix AI backend service. Ensure FastAPI is running on port 8000.',
      0,
      networkError.message
    );
  }

  let payload = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    payload = await response.json();
  } else {
    payload = await response.text();
  }

  if (!response.ok) {
    const message =
      (payload && typeof payload === 'object' && payload.detail) ||
      `Request failed with status ${response.status}`;
    throw new ApiError(message, response.status, payload);
  }

  return payload;
}

export function fetchHealth() {
  return apiRequest('/health');
}

export function fetchStatus() {
  return apiRequest('/api/status');
}

export function validateCsvFile(file) {
  const formData = new FormData();
  formData.append('file', file);
  return apiRequest('/api/upload/validate', {
    method: 'POST',
    body: formData,
  });
}

export function uploadDataset(file) {
  const formData = new FormData();
  formData.append('file', file);
  return apiRequest('/api/upload', {
    method: 'POST',
    body: formData,
  });
}

export function listDatasets() {
  return apiRequest('/api/datasets');
}

export function getDatasetProfile(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/profile`);
}

export function getDatasetPreview(datasetId, offset = 0, limit = 25) {
  const params = new URLSearchParams({
    offset: String(offset),
    limit: String(limit),
  });
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/preview?${params.toString()}`);
}

export function deleteDataset(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}`, {
    method: 'DELETE',
  });
}

export function getSuggestedQuestions(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/suggestions`);
}

export function submitDatasetQuery(datasetId, question, conversationId = null) {
  const payload = { question };
  if (conversationId) {
    payload.conversation_id = conversationId;
  }
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/query`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function listDatasetAnalyses(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/analyses`);
}

export function listDatasetConversations(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/conversations`);
}

export function listConversationAnalyses(conversationId) {
  return apiRequest(`/api/conversation/${encodeURIComponent(conversationId)}/analyses`);
}

export function renameConversation(conversationId, title) {
  return apiRequest(`/api/conversation/${encodeURIComponent(conversationId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ title }),
  });
}

export function deleteConversation(conversationId) {
  return apiRequest(`/api/conversation/${encodeURIComponent(conversationId)}`, {
    method: 'DELETE',
  });
}

export function getAnalysis(analysisId) {
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}`);
}

export function executeAnalysis(analysisId) {
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/execute`, {
    method: 'POST',
  });
}

export function getAnalysisValidation(analysisId) {
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/validation`);
}

export function validateAnalysis(analysisId) {
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/validate`, {
    method: 'POST',
  });
}

export function getAnalysisVisualization(analysisId, chartType = null) {
  const query = chartType ? `?chart_type=${encodeURIComponent(chartType)}` : '';
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/visualization${query}`);
}

export function getAnalysisReport(analysisId, author = null) {
  const query = author ? `?author=${encodeURIComponent(author)}` : '';
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/report${query}`);
}

export function generateAnalysisReport(analysisId, payload = {}) {
  return apiRequest(`/api/analysis/${encodeURIComponent(analysisId)}/report`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getDatasetReportOperations(datasetId) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/report-operations`);
}

export function generateDatasetReport(datasetId, payload = {}) {
  return apiRequest(`/api/dataset/${encodeURIComponent(datasetId)}/report`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function regenerateReport(reportId, payload = {}) {
  return apiRequest(`/api/reports/${encodeURIComponent(reportId)}/regenerate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function listReports(datasetId = null) {
  const query = datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : '';
  return apiRequest(`/api/reports${query}`);
}

export function getReport(reportId) {
  return apiRequest(`/api/reports/${encodeURIComponent(reportId)}`);
}

export function getReportDownloadUrl(reportId, format = 'pdf') {
  return `${API_BASE_URL}/api/reports/${encodeURIComponent(reportId)}/download?format=${encodeURIComponent(
    format
  )}`;
}

export function deleteReport(reportId) {
  return apiRequest(`/api/reports/${encodeURIComponent(reportId)}`, {
    method: 'DELETE',
  });
}

export function listHistory({
  search = '',
  datasetId = '',
  validationStatus = '',
  status = '',
  limit = 100,
  offset = 0,
} = {}) {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (datasetId) params.set('dataset_id', datasetId);
  if (validationStatus) params.set('validation_status', validationStatus);
  if (status) params.set('status', status);
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  return apiRequest(`/api/history?${params.toString()}`);
}

export function deleteHistoryItem(analysisId) {
  return apiRequest(`/api/history/${encodeURIComponent(analysisId)}`, {
    method: 'DELETE',
  });
}

export function getWorkspaceDiagnostics() {
  return apiRequest('/api/workspace/diagnostics');
}

export function purgeWorkspaceData() {
  return apiRequest('/api/workspace/purge', {
    method: 'POST',
  });
}

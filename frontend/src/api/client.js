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

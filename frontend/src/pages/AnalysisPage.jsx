import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  deleteConversation,
  executeAnalysis,
  getSuggestedQuestions,
  listConversationAnalyses,
  listDatasetConversations,
  renameConversation,
  submitDatasetQuery,
} from '../api/client';
import { AnalysisChart } from '../components/charts/AnalysisChart';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

const STATUS_BADGES = {
  executed: { variant: 'success', icon: 'check_circle', label: 'Executed' },
  planned: { variant: 'info', icon: 'schedule', label: 'Plan Validated' },
  unsupported: { variant: 'warning', icon: 'warning', label: 'Unsupported Query' },
  invalid_plan: { variant: 'error', icon: 'error', label: 'Plan Rejected' },
  execution_failed: { variant: 'error', icon: 'error', label: 'Execution Failed' },
};

const VALIDATION_BADGES = {
  passed: { variant: 'success', icon: 'verified', label: 'Verified' },
  needs_review: { variant: 'warning', icon: 'warning', label: 'Needs Review' },
  failed: { variant: 'error', icon: 'gpp_bad', label: 'Validation Failed' },
  pending: { variant: 'neutral', icon: 'hourglass_top', label: 'Validation Pending' },
};

function formatAggLabel(agg) {
  const base = `${agg.operation}(${agg.column})`;
  return agg.alias ? `${base} → ${agg.alias}` : base;
}

function formatFilterLabel(flt) {
  if (flt.operator === 'is_null' || flt.operator === 'not_null') {
    return `${flt.column} ${flt.operator}`;
  }
  const valueStr = Array.isArray(flt.value) ? `[${flt.value.join(', ')}]` : String(flt.value ?? '');
  return `${flt.column} ${flt.operator} ${valueStr}`;
}

function formatCellValue(value) {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') {
    return Number.isInteger(value)
      ? value.toLocaleString()
      : value.toLocaleString(undefined, { maximumFractionDigits: 4 });
  }
  if (typeof value === 'boolean') return value ? 'True' : 'False';
  return String(value);
}

function isNumericColumn(rows, colName) {
  for (const row of rows) {
    const val = row[colName];
    if (val !== null && val !== undefined) {
      return typeof val === 'number';
    }
  }
  return false;
}

export function AnalysisPage() {
  const { datasetId: routeDatasetId } = useParams();
  const navigate = useNavigate();
  const {
    datasets,
    loadingDatasets,
    activeDataset,
    setActiveDataset,
    backendStatus,
    refreshStatus,
    preferences,
  } = useApp();

  const selectedDatasetId = routeDatasetId || activeDataset?.id || datasets[0]?.id || null;
  const currentDataset =
    datasets.find((d) => d.id === selectedDatasetId) || activeDataset || null;

  const [suggestions, setSuggestions] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [analyses, setAnalyses] = useState([]);
  const [loadingWorkspace, setLoadingWorkspace] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [questionInput, setQuestionInput] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [executingId, setExecutingId] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);

  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [desktopHistoryOpen, setDesktopHistoryOpen] = useState(() => {
    try {
      const saved = localStorage.getItem('analytix_chat_history_open');
      return saved === null ? true : saved === 'true';
    } catch {
      return true;
    }
  });
  const [conversationToDelete, setConversationToDelete] = useState(null);
  const [deletingConversation, setDeletingConversation] = useState(false);
  const [deleteError, setDeleteError] = useState(null);
  const [renamingId, setRenamingId] = useState(null);
  const [renameSource, setRenameSource] = useState(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [savingRename, setSavingRename] = useState(false);

  const [showScrollToBottom, setShowScrollToBottom] = useState(false);
  const chatScrollRef = useRef(null);
  const chatContentRef = useRef(null);
  const pendingScrollBehaviorRef = useRef(null);

  useEffect(() => {
    if (!routeDatasetId || datasets.length === 0) return;
    const found = datasets.find((d) => d.id === routeDatasetId);
    if (found && found.id !== activeDataset?.id) {
      setActiveDataset(found);
    }
  }, [routeDatasetId, datasets, activeDataset?.id, setActiveDataset]);

  const updateScrollButtonVisibility = useCallback(() => {
    const el = chatScrollRef.current;
    if (!el) {
      setShowScrollToBottom(false);
      return;
    }
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const hasScrollableOverflow = el.scrollHeight - el.clientHeight > 24;
    setShowScrollToBottom(hasScrollableOverflow && distanceFromBottom > 80);
  }, []);

  const scrollToBottom = useCallback((behavior = 'smooth') => {
    const el = chatScrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior });
  }, []);

  useEffect(() => {
    const scrollEl = chatScrollRef.current;
    const contentEl = chatContentRef.current;
    if (!scrollEl || typeof ResizeObserver === 'undefined') return;

    const observer = new ResizeObserver(() => {
      updateScrollButtonVisibility();
    });
    observer.observe(scrollEl);
    if (contentEl) {
      observer.observe(contentEl);
    }
    return () => observer.disconnect();
  }, [updateScrollButtonVisibility, selectedDatasetId]);

  useEffect(() => {
    const behavior = pendingScrollBehaviorRef.current;
    if (behavior) {
      pendingScrollBehaviorRef.current = null;
      requestAnimationFrame(() => {
        scrollToBottom(behavior);
        updateScrollButtonVisibility();
      });
    } else {
      requestAnimationFrame(() => {
        updateScrollButtonVisibility();
      });
    }
  }, [analyses, submitting, scrollToBottom, updateScrollButtonVisibility]);

  const loadConversationMessages = useCallback(async (conversationId) => {
    if (!conversationId) {
      setAnalyses([]);
      return;
    }
    setLoadingConversation(true);
    setErrorMessage(null);
    try {
      const data = await listConversationAnalyses(conversationId);
      pendingScrollBehaviorRef.current = 'auto';
      setAnalyses([...(data.analyses || [])].reverse());
    } catch (err) {
      setErrorMessage(err.message || 'Failed to load messages for this conversation.');
      setAnalyses([]);
    } finally {
      setLoadingConversation(false);
    }
  }, []);

  const loadWorkspaceData = useCallback(async (datasetId) => {
    if (!datasetId) {
      setSuggestions([]);
      setConversations([]);
      setActiveConversationId(null);
      setAnalyses([]);
      return;
    }

    setLoadingWorkspace(true);
    setErrorMessage(null);
    setConversationToDelete(null);
    setDeleteError(null);
    setRenamingId(null);
    setRenameSource(null);
    setRenameDraft('');
    try {
      const [suggestionsData, conversationsData] = await Promise.all([
        getSuggestedQuestions(datasetId),
        listDatasetConversations(datasetId),
      ]);
      const convList = conversationsData.conversations || [];
      setSuggestions(suggestionsData.suggestions || []);
      setConversations(convList);

      if (convList.length > 0) {
        const firstConvId = convList[0].id;
        setActiveConversationId(firstConvId);
        const analysesData = await listConversationAnalyses(firstConvId);
        pendingScrollBehaviorRef.current = 'auto';
        setAnalyses([...(analysesData.analyses || [])].reverse());
      } else {
        setActiveConversationId(null);
        setAnalyses([]);
      }
    } catch (err) {
      setErrorMessage(err.message || 'Failed to load workspace data for this dataset.');
      setSuggestions([]);
      setConversations([]);
      setActiveConversationId(null);
      setAnalyses([]);
    } finally {
      setLoadingWorkspace(false);
    }
  }, []);

  useEffect(() => {
    loadWorkspaceData(selectedDatasetId);
  }, [selectedDatasetId, loadWorkspaceData]);

  const handleSelectDataset = (id) => {
    const found = datasets.find((d) => d.id === id);
    if (found) {
      setActiveDataset(found);
      navigate(`/analysis/${found.id}`);
    }
  };

  const handleSelectConversation = async (conversationId) => {
    setMobileHistoryOpen(false);
    if (conversationId === activeConversationId) return;
    setRenamingId(null);
    setRenameSource(null);
    setRenameDraft('');
    setActiveConversationId(conversationId);
    await loadConversationMessages(conversationId);
  };

  const handleNewChat = () => {
    setMobileHistoryOpen(false);
    setRenamingId(null);
    setRenameSource(null);
    setRenameDraft('');
    setActiveConversationId(null);
    setAnalyses([]);
    setErrorMessage(null);
    setShowScrollToBottom(false);
  };

  const toggleDesktopHistory = useCallback(() => {
    setDesktopHistoryOpen((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('analytix_chat_history_open', String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  }, []);

  const handleRequestDeleteConversation = (event, conversation) => {
    event.stopPropagation();
    setDeleteError(null);
    setConversationToDelete(conversation);
  };

  const handleStartRename = (event, conversation, source = 'list') => {
    event.stopPropagation();
    if (savingRename) return;
    setErrorMessage(null);
    setRenamingId(conversation.id);
    setRenameSource(source);
    setRenameDraft(conversation.title || '');
  };

  const handleCancelRename = () => {
    if (savingRename) return;
    setRenamingId(null);
    setRenameSource(null);
    setRenameDraft('');
  };

  const handleConfirmRename = async (event, conversationId) => {
    event.preventDefault();
    if (savingRename) return;
    const trimmed = renameDraft.trim();
    const existing = conversations.find((c) => c.id === conversationId);
    if (!trimmed || (existing && trimmed === existing.title)) {
      handleCancelRename();
      return;
    }

    setSavingRename(true);
    setErrorMessage(null);
    try {
      const updated = await renameConversation(conversationId, trimmed);
      setConversations((prev) =>
        prev.map((c) => (c.id === conversationId ? { ...c, title: updated.title } : c))
      );
      setRenamingId(null);
      setRenameSource(null);
      setRenameDraft('');
    } catch (err) {
      setErrorMessage(err.message || 'Failed to rename conversation.');
    } finally {
      setSavingRename(false);
    }
  };

  const handleCancelDelete = () => {
    if (deletingConversation) return;
    setConversationToDelete(null);
    setDeleteError(null);
  };

  const handleConfirmDeleteConversation = async () => {
    if (!conversationToDelete || deletingConversation) return;
    const targetId = conversationToDelete.id;
    setDeletingConversation(true);
    setDeleteError(null);

    try {
      await deleteConversation(targetId);
      const remaining = conversations.filter((conv) => conv.id !== targetId);
      setConversations(remaining);
      setConversationToDelete(null);

      if (activeConversationId === targetId) {
        if (remaining.length > 0) {
          const nextConvId = remaining[0].id;
          setActiveConversationId(nextConvId);
          await loadConversationMessages(nextConvId);
        } else {
          setActiveConversationId(null);
          setAnalyses([]);
          setShowScrollToBottom(false);
        }
      }

      await refreshStatus(true);
    } catch (err) {
      setDeleteError(err.message || 'Failed to delete conversation. Please try again.');
    } finally {
      setDeletingConversation(false);
    }
  };

  const handleSubmitQuestion = async (event) => {
    event.preventDefault();
    const trimmed = questionInput.trim();
    if (!trimmed || !selectedDatasetId || submitting) return;

    setSubmitting(true);
    setErrorMessage(null);
    pendingScrollBehaviorRef.current = 'smooth';

    try {
      const created = await submitDatasetQuery(
        selectedDatasetId,
        trimmed,
        activeConversationId
      );
      pendingScrollBehaviorRef.current = 'smooth';
      setAnalyses((prev) => [...prev, created]);
      setQuestionInput('');

      const resolvedConvId = created.conversation_id || activeConversationId;
      if (!activeConversationId && resolvedConvId) {
        setActiveConversationId(resolvedConvId);
        const newConv = {
          id: resolvedConvId,
          dataset_id: selectedDatasetId,
          title: created.question,
          message_count: 1,
          created_at: created.created_at,
          updated_at: created.created_at,
        };
        setConversations((prev) => [newConv, ...prev]);
      } else if (resolvedConvId) {
        setConversations((prev) => {
          const updated = prev.map((c) =>
            c.id === resolvedConvId
              ? {
                  ...c,
                  message_count: (c.message_count || 0) + 1,
                  updated_at: created.created_at,
                }
              : c
          );
          const target = updated.find((c) => c.id === resolvedConvId);
          const others = updated.filter((c) => c.id !== resolvedConvId);
          return target ? [target, ...others] : updated;
        });
      }

      await refreshStatus(true);
    } catch (err) {
      setErrorMessage(
        err.message || 'Unable to generate and execute an analysis plan for this question.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleExecuteSaved = async (analysisId) => {
    setExecutingId(analysisId);
    setErrorMessage(null);
    try {
      const updated = await executeAnalysis(analysisId);
      setAnalyses((prev) =>
        prev.map((item) => (item.analysis_id === analysisId ? updated : item))
      );
    } catch (err) {
      setErrorMessage(err.message || 'Failed to execute analysis plan.');
    } finally {
      setExecutingId(null);
    }
  };

  const renderConversationHistoryContent = ({ showDesktopClose = false } = {}) => (
    <>
      <div className="shrink-0 px-md py-sm border-b border-outline-variant flex items-center justify-between gap-xs">
        <div className="flex items-center gap-xs min-w-0">
          <span className="material-symbols-outlined text-secondary text-title-lg" aria-hidden="true">
            forum
          </span>
          <h2 className="font-title text-title-md text-on-surface truncate">Chat History</h2>
        </div>
        <div className="flex items-center gap-xs shrink-0">
          <button
            type="button"
            onClick={handleNewChat}
            className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container text-on-primary-container border border-primary font-label text-label-sm hover:bg-primary hover:text-on-primary transition-colors duration-state-change shrink-0"
          >
            <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
              add
            </span>
            <span>New Chat</span>
          </button>
          {showDesktopClose && (
            <button
              type="button"
              onClick={toggleDesktopHistory}
              aria-label="Hide chat history"
              title="Hide chat history"
              className="hidden lg:inline-flex items-center justify-center w-7 h-7 rounded text-on-surface-muted hover:text-on-surface hover:bg-surface-container transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
            >
              <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                left_panel_close
              </span>
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto p-xs flex flex-col gap-xs">
        {loadingWorkspace ? (
          <p className="px-sm py-md font-body text-body-md text-on-surface-muted">
            Loading conversations...
          </p>
        ) : conversations.length === 0 ? (
          <p className="px-sm py-md font-body text-body-md text-on-surface-muted">
            No saved conversations yet. Ask a question to start a new chat.
          </p>
        ) : (
          conversations.map((conv) => {
            const isActive = conv.id === activeConversationId;
            const isRenamingHere = renamingId === conv.id && renameSource === 'list';

            return (
              <div
                key={conv.id}
                className={`group flex items-center gap-xs rounded border transition-colors duration-state-change ${
                  isActive
                    ? 'bg-primary-container text-on-primary-container border-primary'
                    : 'bg-transparent text-on-surface-variant border-transparent hover:bg-surface-container hover:text-on-surface'
                }`}
              >
                {isRenamingHere ? (
                  <form
                    onSubmit={(e) => handleConfirmRename(e, conv.id)}
                    onClick={(e) => e.stopPropagation()}
                    className="flex-1 min-w-0 flex items-center gap-xs px-xs py-xs"
                  >
                    <input
                      type="text"
                      autoFocus
                      value={renameDraft}
                      maxLength={120}
                      disabled={savingRename}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') {
                          e.preventDefault();
                          handleCancelRename();
                        }
                      }}
                      aria-label="Rename conversation title"
                      className="flex-1 min-w-0 bg-surface-void text-on-surface border border-primary rounded px-sm py-xs font-label text-label-sm focus:outline-none focus:ring-1 focus:ring-secondary disabled:opacity-60"
                    />
                    <button
                      type="submit"
                      disabled={savingRename || !renameDraft.trim()}
                      aria-label="Save conversation title"
                      title="Save"
                      className="shrink-0 w-7 h-7 rounded flex items-center justify-center text-success hover:bg-success-container/50 disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                        check
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={savingRename}
                      onClick={handleCancelRename}
                      aria-label="Cancel rename"
                      title="Cancel"
                      className="shrink-0 w-7 h-7 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-container-high disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                        close
                      </span>
                    </button>
                  </form>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => handleSelectConversation(conv.id)}
                      className="flex-1 min-w-0 text-left px-sm py-sm rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                    >
                      <p className="font-label text-label-lg truncate">{conv.title}</p>
                      <p
                        className={`font-mono text-mono-sm truncate mt-0.5 ${
                          isActive ? 'text-on-primary-container/75' : 'text-on-surface-muted'
                        }`}
                      >
                        {conv.message_count} {conv.message_count === 1 ? 'query' : 'queries'}
                      </p>
                    </button>

                    <div className="shrink-0 mr-xs flex items-center gap-0.5">
                      <button
                        type="button"
                        onClick={(e) => handleStartRename(e, conv, 'list')}
                        aria-label={`Rename conversation ${conv.title}`}
                        title="Rename conversation"
                        className={`w-7 h-7 rounded flex items-center justify-center transition-opacity duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary opacity-100 lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100 focus-visible:opacity-100 ${
                          isActive
                            ? 'text-on-primary-container/80 hover:text-on-primary-container hover:bg-primary/25'
                            : 'text-on-surface-muted hover:text-on-surface hover:bg-surface-container-high'
                        }`}
                      >
                        <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                          edit
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={(e) => handleRequestDeleteConversation(e, conv)}
                        aria-label={`Delete conversation ${conv.title}`}
                        title="Delete conversation"
                        className={`w-7 h-7 rounded flex items-center justify-center transition-opacity duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error opacity-100 lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100 focus-visible:opacity-100 ${
                          isActive
                            ? 'text-on-primary-container/80 hover:text-on-error-container hover:bg-error-container/70'
                            : 'text-on-surface-muted hover:text-error hover:bg-error-container/40'
                        }`}
                      >
                        <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                          delete
                        </span>
                      </button>
                    </div>
                  </>
                )}
              </div>
            );
          })
        )}
      </div>
    </>
  );

  if (loadingDatasets && datasets.length === 0) {
    return (
      <AppShell
        title="AI Workspace"
        subtitle="Ask natural-language questions, inspect Gemini's plan, and compute deterministic Python results."
      >
        <Card className="flex items-center gap-sm">
          <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
            sync
          </span>
          <p className="font-body text-body-md text-on-surface-variant">Loading datasets...</p>
        </Card>
      </AppShell>
    );
  }

  if (datasets.length === 0) {
    return (
      <AppShell
        title="AI Workspace"
        subtitle="Ask natural-language questions, inspect Gemini's plan, and compute deterministic Python results."
      >
        <Card className="max-w-3xl flex flex-col gap-md">
          <div className="flex items-center gap-sm">
            <span className="material-symbols-outlined text-primary text-headline-md" aria-hidden="true">
              auto_awesome
            </span>
            <h2 className="font-headline text-headline-md text-on-surface">
              Upload a Dataset to Start Analyzing
            </h2>
          </div>
          <p className="font-body text-body-md text-on-surface-variant">
            Analytix AI grounds every natural-language question in your CSV schema, validates the Gemini analysis plan, and executes allow-listed Pandas &amp; NumPy computations.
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

  const geminiReady = Boolean(backendStatus?.gemini_configured);
  const activeConversation =
    conversations.find((c) => c.id === activeConversationId) || null;

  return (
    <AppShell
      fullHeight
      title="AI Workspace"
      subtitle="Ask natural-language questions, validate Gemini's plan, and run deterministic Pandas & NumPy computations."
    >
      {/* Dataset Context & Planner Status Bar */}
      <Card className="shrink-0 flex flex-wrap items-center justify-between gap-md !p-md">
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

          {geminiReady ? (
            <Badge variant="success" icon="auto_awesome">
              Gemini + Python Engine Ready
            </Badge>
          ) : (
            <Badge variant="warning" icon="key">
              Gemini API Key Missing
            </Badge>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-sm">
          {currentDataset && (
            <Link to={`/datasets/${currentDataset.id}`}>
              <Button variant="secondary" icon="table_chart">
                Inspect Schema
              </Button>
            </Link>
          )}
        </div>
      </Card>

      {/* Mobile Chat History Drawer */}
      {mobileHistoryOpen && (
        <div className="lg:hidden fixed inset-0 z-40 flex">
          <div
            className="fixed inset-0 bg-surface-void/75"
            onClick={() => setMobileHistoryOpen(false)}
            aria-hidden="true"
          />
          <aside
            aria-label="Mobile Chat History"
            className="relative z-50 w-72 max-w-[85vw] h-full bg-surface border-r border-outline-variant flex flex-col"
          >
            <div className="shrink-0 px-md py-sm border-b border-outline-variant flex items-center justify-between">
              <span className="font-title text-title-md text-on-surface">Conversations</span>
              <button
                type="button"
                onClick={() => setMobileHistoryOpen(false)}
                aria-label="Close chat history"
                className="text-on-surface-muted hover:text-on-surface"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  close
                </span>
              </button>
            </div>
            {renderConversationHistoryContent()}
          </aside>
        </div>
      )}

      {/* Split Chat History + Conversational Workspace */}
      <div className="flex-1 min-h-0 flex gap-md">
        {/* Desktop Toggleable Chat History Side Panel */}
        {desktopHistoryOpen && (
          <aside
            aria-label="Chat history"
            className="hidden lg:flex lg:flex-col w-64 shrink-0 bg-surface border border-outline-variant rounded-md overflow-hidden min-h-0"
          >
            {renderConversationHistoryContent({ showDesktopClose: true })}
          </aside>
        )}

        {/* Main Chat Area */}
        <div className="flex-1 min-w-0 min-h-0 flex flex-col gap-md">
          {/* Chat Section Header Bar (Toggle History + Active Conversation + Delete) */}
          <div className="shrink-0 bg-surface border border-outline-variant rounded-md px-md py-sm flex items-center justify-between gap-sm">
            <div className="flex items-center gap-sm min-w-0">
              {/* Desktop Chat History Panel Toggle */}
              <button
                type="button"
                onClick={toggleDesktopHistory}
                aria-label={desktopHistoryOpen ? 'Hide chat history' : 'Open chat history'}
                title={desktopHistoryOpen ? 'Hide chat history' : 'Open chat history'}
                className="hidden lg:inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container border border-outline-variant text-on-surface-variant hover:text-on-surface hover:border-primary transition-colors duration-state-change shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  {desktopHistoryOpen ? 'left_panel_close' : 'left_panel_open'}
                </span>
                {!desktopHistoryOpen && (
                  <span className="font-label text-label-sm">
                    History ({conversations.length})
                  </span>
                )}
              </button>

              {/* Mobile Chat History Drawer Toggle */}
              <button
                type="button"
                onClick={() => setMobileHistoryOpen(true)}
                aria-label="Open chat history"
                className="lg:hidden inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container border border-outline-variant text-on-surface-variant hover:text-on-surface hover:border-primary transition-colors duration-state-change shrink-0"
              >
                <span className="material-symbols-outlined text-title-lg text-secondary" aria-hidden="true">
                  left_panel_open
                </span>
                <span className="font-label text-label-sm">({conversations.length})</span>
              </button>

              <div className="min-w-0 flex items-center gap-sm flex-1">
                {activeConversation && renamingId === activeConversation.id && renameSource === 'header' ? (
                  <form
                    onSubmit={(e) => handleConfirmRename(e, activeConversation.id)}
                    className="flex items-center gap-xs flex-1 min-w-0 max-w-md"
                  >
                    <input
                      type="text"
                      autoFocus
                      value={renameDraft}
                      maxLength={120}
                      disabled={savingRename}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') {
                          e.preventDefault();
                          handleCancelRename();
                        }
                      }}
                      aria-label="Rename current conversation title"
                      className="flex-1 min-w-0 bg-surface-void text-on-surface border border-primary rounded px-sm py-xs font-title text-title-md focus:outline-none focus:ring-1 focus:ring-secondary disabled:opacity-60"
                    />
                    <button
                      type="submit"
                      disabled={savingRename || !renameDraft.trim()}
                      aria-label="Save conversation title"
                      title="Save"
                      className="shrink-0 w-7 h-7 rounded flex items-center justify-center text-success hover:bg-success-container/50 disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                        check
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={savingRename}
                      onClick={handleCancelRename}
                      aria-label="Cancel rename"
                      title="Cancel"
                      className="shrink-0 w-7 h-7 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-container disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                        close
                      </span>
                    </button>
                  </form>
                ) : (
                  <>
                    <h2 className="font-title text-title-md text-on-surface truncate">
                      {activeConversation ? activeConversation.title : 'New Chat'}
                    </h2>
                    {activeConversation && (
                      <span className="hidden sm:inline-flex shrink-0 px-sm py-0.5 rounded-full bg-surface-container border border-outline-variant font-mono text-mono-sm text-on-surface-muted">
                        {activeConversation.message_count}{' '}
                        {activeConversation.message_count === 1 ? 'query' : 'queries'}
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>

            <div className="flex items-center gap-xs shrink-0">
              {(!desktopHistoryOpen || activeConversation) && (
                <button
                  type="button"
                  onClick={handleNewChat}
                  className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container text-on-primary-container border border-primary font-label text-label-sm hover:bg-primary hover:text-on-primary transition-colors duration-state-change"
                >
                  <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                    add
                  </span>
                  <span className="hidden sm:inline">New Chat</span>
                </button>
              )}

              {activeConversation && !(renamingId === activeConversation.id && renameSource === 'header') && (
                <button
                  type="button"
                  onClick={(e) => handleStartRename(e, activeConversation, 'header')}
                  aria-label="Rename current conversation"
                  title="Rename conversation"
                  className="inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container border border-outline-variant text-on-surface-variant hover:text-on-surface hover:border-primary font-label text-label-sm transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                >
                  <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                    edit
                  </span>
                  <span className="hidden sm:inline">Rename</span>
                </button>
              )}

              {activeConversation && (
                <button
                  type="button"
                  onClick={(e) => handleRequestDeleteConversation(e, activeConversation)}
                  aria-label="Delete current conversation"
                  title="Delete conversation"
                  className="inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container border border-outline-variant text-on-surface-variant hover:text-error hover:border-error hover:bg-error-container/30 font-label text-label-sm transition-colors duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error"
                >
                  <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                    delete
                  </span>
                  <span className="hidden sm:inline">Delete</span>
                </button>
              )}
            </div>
          </div>

          {/* Scrollable Chat Messages Container + Floating Scroll-to-Bottom Arrow */}
          <div className="relative flex-1 min-h-0 flex flex-col">
            <div
              ref={chatScrollRef}
              onScroll={updateScrollButtonVisibility}
              className="flex-1 min-h-0 overflow-y-auto pr-xs pb-md"
            >
              <div ref={chatContentRef} className="max-w-5xl w-full mx-auto flex flex-col gap-lg">
                {/* Suggested Questions Bar */}
                {suggestions.length > 0 && (
                  <section aria-label="Suggested questions" className="flex flex-col gap-sm">
                    <p className="font-label text-label-sm text-on-surface-muted uppercase tracking-wider">
                      Optional Example Questions for {currentDataset?.filename}
                    </p>
                    <div className="flex flex-wrap gap-sm">
                      {suggestions.map((suggestion) => (
                        <button
                          key={suggestion}
                          type="button"
                          onClick={() => setQuestionInput(suggestion)}
                          className="px-md py-xs rounded-full bg-surface border border-outline-variant font-label text-label-sm text-on-surface-variant hover:border-primary hover:text-on-surface transition-colors duration-state-change text-left"
                        >
                          {suggestion}
                        </button>
                      ))}
                    </div>
                  </section>
                )}

                {/* Error Banner */}
                {errorMessage && (
                  <Card className="bg-error-container border-error flex items-start gap-sm">
                    <span className="material-symbols-outlined text-on-error-container text-title-lg" aria-hidden="true">
                      error
                    </span>
                    <div className="flex flex-col gap-xs">
                      <h2 className="font-title text-title-md text-on-error-container">
                        Analysis Error
                      </h2>
                      <p className="font-body text-body-md text-on-error-container">{errorMessage}</p>
                    </div>
                  </Card>
                )}

                {/* Loading Saved Analyses */}
                {(loadingWorkspace || loadingConversation) && (
                  <Card className="flex items-center gap-sm">
                    <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
                      sync
                    </span>
                    <p className="font-body text-body-md text-on-surface-variant">
                      Loading saved analyses...
                    </p>
                  </Card>
                )}

                {/* Empty / New Chat Guidance */}
                {!loadingWorkspace && !loadingConversation && analyses.length === 0 && (
                  <Card className="flex flex-col gap-sm">
                    <h2 className="font-headline text-headline-md text-on-surface">
                      Ask a Question About {currentDataset?.filename}
                    </h2>
                    <p className="font-body text-body-md text-on-surface-variant">
                      Select a suggested question above or ask your own below. Gemini will generate a structured JSON plan, validate columns and operations, and the Python Analysis Engine will compute real results using Pandas &amp; NumPy.
                    </p>
                  </Card>
                )}

                {/* Persisted Question + Execution Result + Plan Cards */}
                {analyses.map((item) => {
                  const badgeMeta = STATUS_BADGES[item.status] || STATUS_BADGES.invalid_plan;
                  const valBadgeMeta =
                    VALIDATION_BADGES[item.validation_status] || VALIDATION_BADGES.pending;
                  const {
                    plan,
                    plan_validation: validation,
                    parsed_query: parsed,
                    result,
                  } = item;

                  return (
                    <div key={item.analysis_id} className="flex flex-col gap-md">
                      {/* User Query Bubble */}
                      <div className="flex justify-end">
                        <div className="bg-primary-container border border-primary rounded-md px-lg py-md max-w-2xl flex flex-col gap-xs">
                          <p className="font-body text-body-lg text-on-primary-container">{item.question}</p>
                          <span className="font-mono text-mono-sm text-on-primary-container/75 text-right">
                            {item.created_at}
                          </span>
                        </div>
                      </div>

                      {/* Analysis Result & Plan Card */}
                      <section
                        aria-label="Analysis result"
                        className="bg-surface border border-outline-variant rounded-md p-lg flex flex-col gap-md"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-sm">
                          <div className="flex items-center gap-sm flex-wrap">
                            <h2 className="font-headline text-headline-md text-on-surface">
                              Analysis Result
                            </h2>
                            <Badge variant={badgeMeta.variant} icon={badgeMeta.icon}>
                              {badgeMeta.label}
                            </Badge>
                            {item.status === 'executed' && (
                              <Badge variant={valBadgeMeta.variant} icon={valBadgeMeta.icon}>
                                {valBadgeMeta.label}
                              </Badge>
                            )}
                          </div>

                          <div className="flex items-center gap-xs flex-wrap">
                            <Badge variant="info" icon="category">
                              {plan.analysis_type}
                            </Badge>
                            <Badge variant="neutral" icon="bar_chart">
                              {plan.recommended_chart}
                            </Badge>
                            <span className="px-sm py-xs rounded-full bg-surface-container border border-outline-variant font-mono text-mono-sm text-on-surface-muted">
                              {item.planner_source}
                            </span>
                            {item.status === 'executed' && (
                              <>
                                <Link
                                  to={`/results/${item.analysis_id}`}
                                  className="inline-flex items-center gap-xs px-sm py-xs rounded bg-surface-container border border-outline-variant text-secondary hover:border-primary hover:text-on-surface font-label text-label-sm transition-colors duration-state-change"
                                >
                                  <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                                    open_in_new
                                  </span>
                                  <span>Visualizations</span>
                                </Link>
                                <Link
                                  to={`/reports/analysis/${item.analysis_id}`}
                                  className="inline-flex items-center gap-xs px-sm py-xs rounded bg-primary-container border border-primary/50 text-on-primary-container hover:border-primary font-label text-label-sm transition-colors duration-state-change"
                                >
                                  <span className="material-symbols-outlined text-label-lg" aria-hidden="true">
                                    description
                                  </span>
                                  <span>Report</span>
                                </Link>
                              </>
                            )}
                          </div>
                        </div>

                        {/* Computed Explanation / Intent Summary / Validation Failure */}
                        {item.status === 'executed' && item.explanation ? (
                          <div className="bg-primary-container/30 border border-primary/40 rounded p-md">
                            <p className="font-body text-body-md text-on-surface">{item.explanation}</p>
                          </div>
                        ) : (
                          <p className="font-body text-body-md text-on-surface-variant">
                            {plan.supported
                              ? plan.intent_summary
                              : plan.unsupported_reason || plan.intent_summary}
                          </p>
                        )}

                        {(item.status === 'invalid_plan' || item.status === 'unsupported') &&
                          validation?.errors?.length > 0 && (
                            <div className="bg-error-container border border-error rounded p-md flex flex-col gap-xs">
                              <p className="font-title text-title-md text-on-error-container">
                                {item.status === 'unsupported' ? 'Unsupported Query' : 'Plan Validation Error'}
                              </p>
                              <p className="font-body text-body-md text-on-error-container">
                                {validation.errors.join(' ')}
                              </p>
                            </div>
                          )}

                        {item.execution_error && (
                          <div className="bg-error-container border border-error rounded p-md">
                            <p className="font-body text-body-md text-on-error-container">
                              {item.execution_error}
                            </p>
                          </div>
                        )}

                        {/* Run Engine CTA for older Phase 3 planned-only records */}
                        {item.status === 'planned' && !result && (
                          <div>
                            <Button
                              variant="primary"
                              icon={executingId === item.analysis_id ? 'sync' : 'play_arrow'}
                              disabled={executingId === item.analysis_id}
                              onClick={() => handleExecuteSaved(item.analysis_id)}
                            >
                              {executingId === item.analysis_id ? 'Executing...' : 'Run Analysis Engine'}
                            </Button>
                          </div>
                        )}

                        {/* Computed Python Results */}
                        {result && (
                          <div className="flex flex-col gap-md">
                            {/* Execution Telemetry Bar */}
                            <div className="flex flex-wrap items-center justify-between gap-sm px-md py-sm rounded bg-surface-container border border-outline-variant">
                              <span className="font-mono text-mono-sm text-on-surface-variant tabular-nums">
                                {result.filtered_row_count.toLocaleString()} /{' '}
                                {result.total_input_rows.toLocaleString()} rows processed •{' '}
                                {result.execution_time_ms} ms
                              </span>
                              <span className="font-mono text-mono-sm text-secondary">
                                {result.operations_executed.join(' • ')}
                              </span>
                            </div>

                            {/* Empty Filtered Result */}
                            {result.result_type === 'empty' && (
                              <div className="bg-surface-container border border-outline-variant rounded p-md">
                                <p className="font-body text-body-md text-on-surface-muted">
                                  No rows matched the specified filters or valid values in this dataset.
                                </p>
                              </div>
                            )}

                            {/* Computed KPI Strip */}
                            {result.metrics.length > 0 && (
                              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-md">
                                {result.metrics.map((metric, idx) => (
                                  <article
                                    key={`${metric.label}-${idx}`}
                                    className="bg-surface-container border border-outline-variant rounded-md p-md flex flex-col gap-xs"
                                  >
                                    <p className="font-label text-label-sm text-on-surface-muted">
                                      {metric.label}
                                    </p>
                                    <p className="font-headline text-headline-lg text-on-surface tabular-nums break-words">
                                      {metric.formatted_value ?? formatCellValue(metric.value)}
                                    </p>
                                    <p className="font-mono text-mono-sm text-secondary">
                                      {metric.operation}({metric.column})
                                    </p>
                                  </article>
                                ))}
                              </div>
                            )}

                            {/* Computed Plotly Chart Generated from Validated Data */}
                            {item.chart && (
                              <AnalysisChart
                                chart={item.chart}
                                analysisId={item.analysis_id}
                                height={320}
                              />
                            )}

                            {/* Computed Result Table */}
                            {result.rows.length > 0 && result.result_type !== 'scalar' && (
                              <div className="flex flex-col gap-xs">
                                <div className="w-full overflow-x-auto border border-outline-variant rounded">
                                  <table className="w-full text-left border-collapse">
                                    <thead className="bg-surface-container border-b border-outline-variant">
                                      <tr>
                                        {result.columns.map((col) => {
                                          const numeric = isNumericColumn(result.rows, col);
                                          return (
                                            <th
                                              key={col}
                                              scope="col"
                                              className={`px-md py-sm font-label text-label-sm text-on-surface-muted uppercase whitespace-nowrap ${
                                                numeric ? 'text-right' : ''
                                              }`}
                                            >
                                              {col}
                                            </th>
                                          );
                                        })}
                                      </tr>
                                    </thead>
                                    <tbody className="divide-y divide-outline-variant">
                                      {result.rows.map((row, rIdx) => (
                                        <tr
                                          key={rIdx}
                                          className="hover:bg-surface-container/60 transition-colors duration-state-change"
                                        >
                                          {result.columns.map((col) => {
                                            const numeric = typeof row[col] === 'number';
                                            return (
                                              <td
                                                key={col}
                                                className={`px-md py-sm whitespace-nowrap ${
                                                  numeric
                                                    ? 'font-mono text-mono-md text-on-surface text-right tabular-nums'
                                                    : 'font-body text-body-md text-on-surface'
                                                }`}
                                              >
                                                {formatCellValue(row[col])}
                                              </td>
                                            );
                                          })}
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                </div>
                                {result.truncated && (
                                  <p className="font-label text-label-sm text-on-surface-muted">
                                    Showing top {result.returned_row_count.toLocaleString()} rows.
                                  </p>
                                )}
                              </div>
                            )}
                          </div>
                        )}

                        {/* Collapsible Plan & Validation Inspector */}
                        <details
                          open={preferences?.showPlanByDefault || undefined}
                          className="bg-surface-container border border-outline-variant rounded p-md"
                        >
                          <summary className="cursor-pointer font-label text-label-sm text-secondary">
                            Inspect AI Analysis Plan, Validation Checks &amp; Raw JSON
                          </summary>
                          <div className="mt-md flex flex-col gap-md">
                            {(parsed.matched_columns?.length > 0 || parsed.detected_intents?.length > 0) && (
                              <div className="flex flex-wrap items-center gap-md">
                                {parsed.matched_columns?.length > 0 && (
                                  <div className="flex items-center gap-xs flex-wrap">
                                    <span className="font-label text-label-sm text-on-surface-muted uppercase">
                                      Matched Columns:
                                    </span>
                                    {parsed.matched_columns.map((col) => (
                                      <span
                                        key={col}
                                        className="px-sm py-xs rounded bg-surface-container-high font-mono text-mono-sm text-secondary"
                                      >
                                        {col}
                                      </span>
                                    ))}
                                  </div>
                                )}
                                {parsed.detected_intents?.length > 0 && (
                                  <div className="flex items-center gap-xs flex-wrap">
                                    <span className="font-label text-label-sm text-on-surface-muted uppercase">
                                      Intents:
                                    </span>
                                    {parsed.detected_intents.map((intent) => (
                                      <span
                                        key={intent}
                                        className="px-sm py-xs rounded bg-surface-container-high font-mono text-mono-sm text-on-surface-variant"
                                      >
                                        {intent}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}

                            {plan.supported && (
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-md">
                                <div className="bg-surface border border-outline-variant rounded p-md flex flex-col gap-xs">
                                  <span className="font-label text-label-sm text-on-surface-muted uppercase">
                                    Required Columns &amp; Grouping
                                  </span>
                                  <div className="flex flex-wrap gap-xs">
                                    {plan.required_columns.map((col) => (
                                      <span
                                        key={col}
                                        className="px-sm py-xs rounded bg-surface-container border border-outline-variant font-mono text-mono-sm text-on-surface"
                                      >
                                        {col}
                                      </span>
                                    ))}
                                  </div>
                                  {plan.group_by.length > 0 && (
                                    <p className="font-mono text-mono-sm text-secondary mt-xs">
                                      GROUP BY: {plan.group_by.join(', ')}
                                    </p>
                                  )}
                                  {plan.time_column && (
                                    <p className="font-mono text-mono-sm text-secondary">
                                      TIME: {plan.time_column} ({plan.time_granularity || 'raw'})
                                    </p>
                                  )}
                                </div>

                                <div className="bg-surface border border-outline-variant rounded p-md flex flex-col gap-xs">
                                  <span className="font-label text-label-sm text-on-surface-muted uppercase">
                                    Operations, Filters &amp; Sorting
                                  </span>
                                  {plan.aggregations.length > 0 && (
                                    <ul className="flex flex-col gap-xs">
                                      {plan.aggregations.map((agg, idx) => (
                                        <li
                                          key={`${agg.column}-${agg.operation}-${idx}`}
                                          className="font-mono text-mono-sm text-on-surface"
                                        >
                                          {formatAggLabel(agg)}
                                        </li>
                                      ))}
                                    </ul>
                                  )}
                                  {plan.filters.length > 0 && (
                                    <p className="font-mono text-mono-sm text-on-surface-variant">
                                      FILTERS: {plan.filters.map(formatFilterLabel).join(' AND ')}
                                    </p>
                                  )}
                                  {(plan.sort || plan.limit) && (
                                    <p className="font-mono text-mono-sm text-on-surface-muted">
                                      {plan.sort ? `SORT: ${plan.sort.by} ${plan.sort.direction.toUpperCase()}` : ''}
                                      {plan.sort && plan.limit ? ' • ' : ''}
                                      {plan.limit ? `LIMIT: ${plan.limit}` : ''}
                                    </p>
                                  )}
                                </div>
                              </div>
                            )}

                            {plan.steps.length > 0 && (
                              <ol className="list-decimal list-inside flex flex-col gap-xs bg-surface border border-outline-variant rounded p-md">
                                {plan.steps.map((step, idx) => (
                                  <li key={idx} className="font-body text-body-md text-on-surface-variant">
                                    {step}
                                  </li>
                                ))}
                              </ol>
                            )}

                            <div className="grid grid-cols-1 md:grid-cols-2 gap-sm">
                              {validation.checks.map((chk) => (
                                <div
                                  key={chk.name}
                                  className="flex items-start gap-sm bg-surface border border-outline-variant rounded p-sm"
                                >
                                  <span
                                    className={`material-symbols-outlined text-title-lg shrink-0 ${
                                      chk.passed ? 'text-success' : 'text-error'
                                    }`}
                                    aria-hidden="true"
                                  >
                                    {chk.passed ? 'check_circle' : 'cancel'}
                                  </span>
                                  <div className="min-w-0">
                                    <p className="font-title text-title-md text-on-surface">{chk.name}</p>
                                    <p className="font-body text-body-md text-on-surface-muted">
                                      {chk.detail}
                                    </p>
                                  </div>
                                </div>
                              ))}
                            </div>

                            <pre className="overflow-x-auto bg-surface border border-outline-variant rounded p-md font-mono text-mono-sm text-on-surface-variant">
                              {JSON.stringify(plan, null, 2)}
                            </pre>
                          </div>
                        </details>
                      </section>
                    </div>
                  );
                })}

                {/* Active Query Processing Indicator */}
                {submitting && (
                  <Card className="flex items-center gap-sm border-primary">
                    <span className="material-symbols-outlined text-primary animate-spin" aria-hidden="true">
                      sync
                    </span>
                    <p className="font-body text-body-md text-on-surface-variant">
                      Planning query with AI, executing Pandas &amp; NumPy computations, and verifying results...
                    </p>
                  </Card>
                )}
              </div>
            </div>

            {/* ChatGPT-Style Floating Scroll-to-Bottom Button */}
            {showScrollToBottom && (
              <div className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 z-20">
                <button
                  type="button"
                  onClick={() => scrollToBottom('smooth')}
                  aria-label="Scroll to latest message"
                  title="Scroll to bottom"
                  className="pointer-events-auto w-9 h-9 rounded-full bg-surface-container-high text-on-surface border border-outline shadow-lg hover:bg-surface-container hover:border-primary flex items-center justify-center transition-all duration-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-secondary"
                >
                  <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                    arrow_downward
                  </span>
                </button>
              </div>
            )}
          </div>

          {/* Chat-Style Natural Language Input */}
          <form
            onSubmit={handleSubmitQuestion}
            className="shrink-0 max-w-5xl w-full mx-auto bg-surface border border-outline rounded-md p-sm flex items-center gap-sm"
          >
            <span className="material-symbols-outlined text-secondary pl-sm text-title-lg" aria-hidden="true">
              auto_awesome
            </span>
            <input
              id="ai-prompt"
              type="text"
              value={questionInput}
              onChange={(e) => setQuestionInput(e.target.value)}
              disabled={submitting}
              placeholder={`Ask anything about ${currentDataset?.filename || 'your dataset'}...`}
              aria-label="Ask anything about your dataset"
              className="flex-1 min-w-0 bg-transparent border-0 px-sm py-sm font-body text-body-md text-on-surface placeholder:text-on-surface-muted focus:ring-0 focus:outline-none disabled:opacity-60"
            />
            <Button
              type="submit"
              variant="primary"
              icon={submitting ? 'sync' : 'send'}
              disabled={submitting || !questionInput.trim()}
            >
              {submitting ? 'Analyzing...' : 'Run Analysis'}
            </Button>
          </form>
        </div>
      </div>

      {/* Delete Conversation Confirmation Dialog */}
      {conversationToDelete && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-conversation-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-md bg-surface-void/80"
        >
          <div className="w-full max-w-md bg-surface border border-outline rounded-md p-lg flex flex-col gap-md shadow-xl">
            <div className="flex items-start gap-sm">
              <span className="material-symbols-outlined text-error text-headline-md shrink-0" aria-hidden="true">
                delete_forever
              </span>
              <div className="min-w-0 flex flex-col gap-xs">
                <h2
                  id="delete-conversation-title"
                  className="font-headline text-headline-md text-on-surface"
                >
                  Delete Conversation
                </h2>
                <p className="font-body text-body-md text-on-surface-variant">
                  Are you sure you want to delete this conversation?
                </p>
                <p className="font-mono text-mono-sm text-on-surface-muted truncate">
                  {conversationToDelete.title}
                </p>
              </div>
            </div>

            {deleteError && (
              <div className="bg-error-container border border-error rounded p-sm">
                <p className="font-body text-body-md text-on-error-container">{deleteError}</p>
              </div>
            )}

            <div className="flex items-center justify-end gap-sm pt-xs">
              <Button
                variant="secondary"
                onClick={handleCancelDelete}
                disabled={deletingConversation}
              >
                Cancel
              </Button>
              <button
                type="button"
                onClick={handleConfirmDeleteConversation}
                disabled={deletingConversation}
                className="inline-flex items-center justify-center gap-xs px-md py-sm rounded bg-error text-on-surface font-label text-label-lg hover:opacity-90 transition-opacity duration-state-change disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-error"
              >
                {deletingConversation ? 'Deleting...' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

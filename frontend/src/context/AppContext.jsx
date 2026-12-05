import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { deleteDataset as deleteDatasetApi, fetchStatus, listDatasets } from '../api/client';

const ACTIVE_DATASET_STORAGE_KEY = 'analytix_active_dataset_id';
const AppContext = createContext(null);

export function AppProvider({ children }) {
  const [backendStatus, setBackendStatus] = useState(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [statusError, setStatusError] = useState(null);

  const [datasets, setDatasets] = useState([]);
  const [loadingDatasets, setLoadingDatasets] = useState(false);
  const [activeDataset, setActiveDatasetState] = useState(null);

  const setActiveDataset = useCallback((dataset) => {
    setActiveDatasetState(dataset || null);
    try {
      if (dataset?.id) {
        localStorage.setItem(ACTIVE_DATASET_STORAGE_KEY, dataset.id);
      } else {
        localStorage.removeItem(ACTIVE_DATASET_STORAGE_KEY);
      }
    } catch {
      // Ignore storage failures in restricted browsers
    }
  }, []);

  const refreshDatasets = useCallback(
    async (preferredId = null) => {
      setLoadingDatasets(true);
      try {
        const data = await listDatasets();
        const items = data.datasets || [];
        setDatasets(items);

        let savedId = preferredId;
        if (!savedId) {
          try {
            savedId = localStorage.getItem(ACTIVE_DATASET_STORAGE_KEY);
          } catch {
            savedId = null;
          }
        }

        setActiveDatasetState((current) => {
          const targetId = preferredId || current?.id || savedId;
          const matched = items.find((d) => d.id === targetId);
          const next = matched || items[0] || null;
          try {
            if (next?.id) {
              localStorage.setItem(ACTIVE_DATASET_STORAGE_KEY, next.id);
            } else {
              localStorage.removeItem(ACTIVE_DATASET_STORAGE_KEY);
            }
          } catch {
            // Ignore storage errors
          }
          return next;
        });

        return items;
      } catch {
        return [];
      } finally {
        setLoadingDatasets(false);
      }
    },
    []
  );

  const refreshStatus = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadingStatus(true);
    }
    setStatusError(null);
    try {
      const data = await fetchStatus();
      setBackendStatus(data);
      await refreshDatasets();
    } catch (error) {
      setBackendStatus(null);
      setStatusError(error.message || 'Backend connection failed.');
    } finally {
      if (!silent) {
        setLoadingStatus(false);
      }
    }
  }, [refreshDatasets]);

  const removeDataset = useCallback(
    async (datasetId) => {
      await deleteDatasetApi(datasetId);
      await refreshDatasets();
      const status = await fetchStatus();
      setBackendStatus(status);
    },
    [refreshDatasets]
  );

  useEffect(() => {
    refreshStatus();
  }, [refreshStatus]);

  return (
    <AppContext.Provider
      value={{
        backendStatus,
        loadingStatus,
        statusError,
        refreshStatus,
        datasets,
        loadingDatasets,
        refreshDatasets,
        activeDataset,
        setActiveDataset,
        removeDataset,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error('useApp must be used inside AppProvider');
  }
  return ctx;
}

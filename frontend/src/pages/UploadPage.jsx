import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { uploadDataset, validateCsvFile } from '../api/client';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { useApp } from '../context/AppContext';

function formatBytes(bytes) {
  if (!bytes && bytes !== 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function UploadPage() {
  const { setActiveDataset, refreshDatasets, refreshStatus } = useApp();
  const uploadInputRef = useRef(null);
  const validateInputRef = useRef(null);

  const [isDragging, setIsDragging] = useState(false);
  const [stagedFile, setStagedFile] = useState(null);
  const [isValidating, setIsValidating] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);
  const [validationResult, setValidationResult] = useState(null);
  const [uploadResult, setUploadResult] = useState(null);

  const handleUploadFile = async (file) => {
    if (!file) return;
    setStagedFile(file);
    setErrorMessage(null);
    setValidationResult(null);
    setUploadResult(null);
    setIsUploading(true);

    try {
      const result = await uploadDataset(file);
      setUploadResult(result);
      setActiveDataset(result.dataset);
      await Promise.all([refreshDatasets(result.dataset.id), refreshStatus()]);
    } catch (err) {
      setErrorMessage(err.message || 'CSV upload failed. Please check the file and try again.');
    } finally {
      setIsUploading(false);
    }
  };

  const handleVerifyOnly = async (file) => {
    if (!file) return;
    setStagedFile(file);
    setErrorMessage(null);
    setUploadResult(null);
    setValidationResult(null);
    setIsValidating(true);

    try {
      const result = await validateCsvFile(file);
      setValidationResult(result);
    } catch (err) {
      setErrorMessage(err.message || 'CSV validation failed.');
    } finally {
      setIsValidating(false);
    }
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      handleUploadFile(file);
    }
  };

  const checksToShow = uploadResult?.validation_checks || validationResult?.validation_checks || [];
  const profile = uploadResult?.profile;
  const dataset = uploadResult?.dataset;

  return (
    <AppShell
      title="Upload Dataset"
      subtitle="Import structured CSV files for schema profiling and autonomous AI analysis."
    >
      <div className="max-w-5xl w-full flex flex-col gap-xl">
        {/* Top Action Link */}
        <div className="flex flex-wrap items-center justify-between gap-md">
          <p className="font-body text-body-md text-on-surface-muted">
            Files are validated server-side for encoding, delimiter structure, headers, and size limits before profiling.
          </p>
          <Link to="/datasets">
            <Button variant="secondary" icon="database">
              View Existing Datasets
            </Button>
          </Link>
        </div>

        {/* Drag-and-Drop CSV Upload Area */}
        <section
          aria-label="CSV upload dropzone"
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          className={`bg-surface border-2 border-dashed rounded-lg p-xl lg:p-2xl flex flex-col items-center justify-center text-center gap-md transition-colors duration-state-change ${
            isDragging ? 'border-primary bg-primary-container/20' : 'border-outline hover:border-primary'
          }`}
        >
          <div className="w-14 h-14 rounded-full bg-primary-container border border-primary flex items-center justify-center text-on-primary-container">
            <span className="material-symbols-outlined text-headline-lg" aria-hidden="true">
              cloud_upload
            </span>
          </div>

          <div className="flex flex-col gap-xs max-w-md">
            <h2 className="font-headline text-headline-md text-on-surface">
              Drag and drop your CSV file here
            </h2>
            <p className="font-body text-body-md text-on-surface-variant">
              Analytix AI automatically profiles column types, missing values, and duplicate rows on ingestion.
            </p>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-md mt-xs">
            <input
              ref={uploadInputRef}
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = '';
                if (file) handleUploadFile(file);
              }}
            />
            <input
              ref={validateInputRef}
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = '';
                if (file) handleVerifyOnly(file);
              }}
            />

            <Button
              variant="primary"
              icon="folder_open"
              disabled={isUploading || isValidating}
              onClick={() => uploadInputRef.current?.click()}
            >
              {isUploading ? 'Uploading & Profiling...' : 'Browse & Upload CSV'}
            </Button>

            <Button
              variant="secondary"
              icon="verified"
              disabled={isUploading || isValidating}
              onClick={() => {
                if (stagedFile && !uploadResult) {
                  handleVerifyOnly(stagedFile);
                } else {
                  validateInputRef.current?.click();
                }
              }}
            >
              {isValidating ? 'Verifying...' : 'Verify CSV Format'}
            </Button>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-md pt-sm text-on-surface-muted font-label text-label-sm">
            <span>
              Supported format: <strong className="text-on-surface font-mono">CSV (.csv)</strong>
            </span>
            <span aria-hidden="true">•</span>
            <span>UTF-8 / UTF-16 / Latin-1</span>
            <span aria-hidden="true">•</span>
            <span>Max file size: 25 MB</span>
          </div>
        </section>

        {/* Error Banner */}
        {errorMessage && (
          <Card className="bg-error-container border-error flex items-start justify-between gap-md">
            <div className="flex items-start gap-sm">
              <span className="material-symbols-outlined text-error text-title-lg mt-0.5" aria-hidden="true">
                error
              </span>
              <div className="flex flex-col gap-xs">
                <h3 className="font-title text-title-md text-on-error-container">
                  CSV Validation Error
                </h3>
                <p className="font-body text-body-md text-on-error-container">{errorMessage}</p>
              </div>
            </div>
            <Button variant="ghost" icon="close" onClick={() => setErrorMessage(null)}>
              Dismiss
            </Button>
          </Card>
        )}

        {/* Loading / Progress & Validation Status */}
        {(isUploading || isValidating || validationResult || uploadResult) && (
          <Card className="flex flex-col gap-lg">
            <div className="flex flex-wrap items-center justify-between gap-md">
              <div className="flex items-center gap-md min-w-0">
                <div className="w-10 h-10 rounded bg-surface-container border border-outline-variant flex items-center justify-center text-secondary shrink-0">
                  <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                    table_chart
                  </span>
                </div>
                <div className="min-w-0">
                  <h3 className="font-title text-title-lg text-on-surface truncate">
                    {dataset?.filename || validationResult?.filename || stagedFile?.name}
                  </h3>
                  <p className="font-mono text-mono-sm text-on-surface-muted tabular-nums">
                    {formatBytes(
                      dataset?.file_size_bytes || validationResult?.file_size_bytes || stagedFile?.size
                    )}
                    {dataset?.created_at ? ` • Uploaded ${dataset.created_at} UTC` : ''}
                  </p>
                </div>
              </div>

              {isUploading || isValidating ? (
                <Badge variant="info" icon="sync">
                  {isUploading ? 'Profiling Dataset' : 'Checking CSV'}
                </Badge>
              ) : (
                <Badge variant="success" icon="check_circle">
                  {uploadResult ? 'Validation Passed' : 'Format Verified'}
                </Badge>
              )}
            </div>

            {/* Progress Bar */}
            <div className="flex flex-col gap-xs">
              <div className="flex items-center justify-between">
                <span className="font-label text-label-lg text-on-surface-variant">
                  Ingestion &amp; Schema Verification
                </span>
                <span className="font-mono text-mono-sm text-secondary tabular-nums">
                  {isUploading || isValidating ? 'Processing...' : '100%'}
                </span>
              </div>
              <div className="w-full h-2 rounded-full bg-surface-container overflow-hidden">
                <div
                  className={`h-full bg-primary rounded-full transition-all duration-surface-enter ${
                    isUploading || isValidating ? 'w-2/3 animate-pulse' : 'w-full'
                  }`}
                />
              </div>
            </div>

            {/* Validation Checks */}
            {checksToShow.length > 0 && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-md pt-sm border-t border-outline-variant">
                {checksToShow.map((check) => (
                  <div key={check.name} className="bg-surface-container rounded p-md flex items-center gap-sm">
                    <span
                      className={`material-symbols-outlined text-title-lg ${
                        check.passed ? 'text-success' : 'text-error'
                      }`}
                      aria-hidden="true"
                    >
                      {check.passed ? 'check_circle' : 'error'}
                    </span>
                    <div className="min-w-0">
                      <p className="font-title text-title-md text-on-surface">{check.name}</p>
                      <p className="font-label text-label-sm text-on-surface-muted truncate">
                        {check.detail}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* If verified only, offer one-click upload */}
            {validationResult && !uploadResult && stagedFile && (
              <div className="flex justify-end pt-sm border-t border-outline-variant">
                <Button
                  variant="primary"
                  icon="upload_file"
                  onClick={() => handleUploadFile(stagedFile)}
                  disabled={isUploading}
                >
                  Save &amp; Profile Dataset
                </Button>
              </div>
            )}
          </Card>
        )}

        {/* Uploaded Dataset Summary */}
        {dataset && profile && (
          <Card className="flex flex-col gap-md">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <h2 className="font-headline text-headline-md text-on-surface">
                Uploaded Dataset Details
              </h2>
              <Badge
                variant={profile.quality.status === 'passed' ? 'success' : 'warning'}
                icon={profile.quality.status === 'passed' ? 'check_circle' : 'warning'}
              >
                {profile.quality.status === 'passed' ? 'Quality Passed' : 'Needs Review'}
              </Badge>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-md">
              <div className="bg-surface-container rounded p-md">
                <p className="font-label text-label-sm text-on-surface-muted">Total Rows</p>
                <p className="font-headline text-headline-md text-on-surface tabular-nums mt-xs">
                  {profile.row_count.toLocaleString()}
                </p>
              </div>
              <div className="bg-surface-container rounded p-md">
                <p className="font-label text-label-sm text-on-surface-muted">Columns</p>
                <p className="font-headline text-headline-md text-on-surface tabular-nums mt-xs">
                  {profile.column_count.toLocaleString()}
                </p>
              </div>
              <div className="bg-surface-container rounded p-md">
                <p className="font-label text-label-sm text-on-surface-muted">Missing Cells</p>
                <p className="font-headline text-headline-md text-on-surface tabular-nums mt-xs">
                  {profile.quality.missing_pct}%
                </p>
              </div>
              <div className="bg-surface-container rounded p-md">
                <p className="font-label text-label-sm text-on-surface-muted">Duplicate Rows</p>
                <p className="font-headline text-headline-md text-on-surface tabular-nums mt-xs">
                  {profile.quality.duplicate_rows.toLocaleString()}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-md pt-sm border-t border-outline-variant">
              <Link to={`/datasets/${dataset.id}`}>
                <Button variant="secondary" icon="table_chart">
                  Inspect Dataset Overview
                </Button>
              </Link>
              <Link to="/analysis">
                <Button variant="primary" icon="auto_awesome">
                  Open AI Workspace
                </Button>
              </Link>
            </div>
          </Card>
        )}
      </div>
    </AppShell>
  );
}

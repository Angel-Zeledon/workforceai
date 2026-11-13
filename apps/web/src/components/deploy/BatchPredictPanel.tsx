/**
 * Batch predict: upload a CSV / Excel / Parquet file, follow the job, then
 * download the same file with the predictions appended.
 *
 * Built for non-experts: three visible steps (upload, predict, download), the
 * columns the model needs listed up front with a header-only template, and a
 * failed job explains which columns are missing or unexpected instead of
 * showing a raw error. Every number shown (upload %, rows) comes from the
 * browser or the API; the predict step has no fake percentage.
 */

import { useEffect, useId, useRef, useState } from 'react';
import type { DragEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Check,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Download,
  Eye,
  FileSpreadsheet,
  FileUp,
  Loader2,
  Play,
  RotateCcw,
  X,
} from 'lucide-react';
import { errorMessage } from '@/api/client';
import { batchPredictionsApi, pipelinesApi } from '@/api/endpoints';
import type { BatchJob, BatchJobStatus } from '@/api/types';
import { formatDateTime } from '@/components/monitoring/monitoring.helpers';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import {
  BATCH_ACCEPT,
  STATUS_LABEL,
  columnIssues,
  describeJobError,
  formatBytes,
  hasLiveJob,
  isPermanentPollError,
  MAX_POLL_FAILURES,
  nextPollDelay,
  isSupportedBatchFile,
  isTerminal,
  resultFilename,
  templateCsv,
  uploadErrorMessage,
} from './batchPredict.helpers';

export interface BatchPredictPanelProps {
  deploymentId: string;
  /** Only active deployments serve predictions; others get a notice instead. */
  active: boolean;
  /** Linked pipeline, used to list the columns the model expects. */
  pipelineId?: string | null;
  /** Status poll interval while a job is queued or running (ms). */
  pollMs?: number;
}

const STATUS_PILL: Record<BatchJobStatus, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
};

const PREVIEW_COLUMNS = 12;

export function BatchPredictPanel({
  deploymentId,
  active,
  pipelineId,
  pollMs = 1500,
}: BatchPredictPanelProps) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [ignoreExtra, setIgnoreExtra] = useState(false);
  const [uploadFraction, setUploadFraction] = useState<number | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const listKey = ['batch-jobs', deploymentId] as const;

  const upload = useMutation({
    mutationFn: (args: { file: File; ignoreExtra: boolean }) =>
      batchPredictionsApi.create(
        deploymentId,
        args.file,
        { ignoreExtraColumns: args.ignoreExtra },
        setUploadFraction,
      ),
    onMutate: () => {
      setUploadFraction(0);
      setFileError(null);
    },
    onSuccess: (job) => {
      qc.setQueryData(['batch-job', job.id], job);
      followJob(job.id);
      void qc.invalidateQueries({ queryKey: listKey });
    },
    onSettled: () => setUploadFraction(null),
  });

  // Polls back off on failure and stop after MAX_POLL_FAILURES (or at once on a 4xx);
  // the user gets an error with a Retry button instead of an endless request loop.
  const jobPoll = usePollFailures();
  const job = useQuery<BatchJob>({
    queryKey: ['batch-job', jobId],
    queryFn: jobPoll.track(() => batchPredictionsApi.get(jobId!)),
    enabled: !!jobId,
    retry: false,
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s && isTerminal(s) ? false : nextPollDelay(jobPoll.ref.current, pollMs);
    },
  });

  const listPoll = usePollFailures();
  const recent = useQuery<BatchJob[]>({
    queryKey: listKey,
    queryFn: listPoll.track(() => batchPredictionsApi.list(deploymentId, 10)),
    enabled: !!deploymentId,
    retry: false,
    // Keep recent unfinished jobs (e.g. started on an earlier visit) moving in the list.
    refetchInterval: (q) =>
      hasLiveJob(q.state.data) ? nextPollDelay(listPoll.ref.current, pollMs * 2) : false,
  });

  const followJob = (id: string | null) => {
    jobPoll.reset();
    setJobId(id);
  };

  // Refresh the recent list once the tracked job finishes.
  const status = job.data?.status;
  useEffect(() => {
    if (status && isTerminal(status)) {
      void qc.invalidateQueries({ queryKey: ['batch-jobs', deploymentId] });
    }
  }, [status, deploymentId, qc]);

  const pick = (f: File | null | undefined) => {
    upload.reset();
    if (!f) return;
    if (!isSupportedBatchFile(f.name)) {
      setFile(null);
      setFileError(
        `"${f.name}" is not a supported file. Upload a .csv, .xlsx (Excel) or .parquet file.`,
      );
      return;
    }
    setFileError(null);
    setFile(f);
  };

  const start = (opts?: { ignoreExtra?: boolean }) => {
    if (!file) return;
    const ignore = opts?.ignoreExtra ?? ignoreExtra;
    if (opts?.ignoreExtra) setIgnoreExtra(true);
    followJob(null);
    upload.mutate({ file, ignoreExtra: ignore });
  };

  const reset = () => {
    followJob(null);
    setFile(null);
    setFileError(null);
    upload.reset();
  };

  const current = jobId ? job.data : undefined;
  const stage: Stage = upload.isPending
    ? 'uploading'
    : current
      ? current.status
      : 'pick';

  return (
    <Card
      header={
        <>
          <FileSpreadsheet className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>Batch predict</span>
          <InfoTooltip label="About batch predictions">
            Upload a file with one row per record you want a prediction for. The model reads the
            columns it was trained on and adds its predictions as new columns. You get the same
            file back, in the same format, ready to download. Files are processed in the
            background, so you can leave this page and come back to them under Recent jobs.
          </InfoTooltip>
        </>
      }
    >
      <div className="space-y-4">
        <Steps stage={stage} />

        {!active && (
          <p className="flex items-start gap-2 rounded-lg bg-warn-50 px-3 py-2 text-[13px] text-warn-600 dark:bg-warn-500/15 dark:text-warn-500">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            This deployment is not active, so it cannot run predictions. Reactivate it to upload a
            file.
          </p>
        )}

        {stage === 'pick' && (
          <PickStep
            file={file}
            disabled={!active}
            ignoreExtra={ignoreExtra}
            onIgnoreExtra={setIgnoreExtra}
            onPick={pick}
            onClear={() => setFile(null)}
            onStart={() => start()}
            pipelineId={pipelineId}
            error={fileError ?? (upload.error ? uploadErrorMessage(upload.error) : null)}
          />
        )}

        {stage === 'uploading' && (
          <Progress
            label={`Uploading ${file?.name ?? 'file'}`}
            fraction={uploadFraction ?? 0}
          />
        )}

        {jobId && !current && job.isLoading && (
          <p className="text-[13px] text-ink-500">Loading job status...</p>
        )}
        {jobId && job.error && (
          <PollError
            error={job.error}
            stopped={jobPoll.stopped}
            what="this job's status"
            onRetry={() => {
              jobPoll.reset();
              void job.refetch();
            }}
          />
        )}

        {current &&
          !jobPoll.stopped &&
          (current.status === 'queued' || current.status === 'running') && (
          <div className="space-y-2">
            <Progress label={`${STATUS_LABEL[current.status]}: ${current.input_filename ?? 'file'}`} />
            <p className="text-[12px] text-ink-500">
              You can leave this page; the job keeps running and stays under Recent jobs.
            </p>
          </div>
        )}

        {current?.status === 'succeeded' && <DoneStep job={current} onReset={reset} />}

        {current?.status === 'failed' && (
          <FailedStep
            job={current}
            canRetryIgnoringExtra={!!file && active}
            onRetryIgnoringExtra={() => start({ ignoreExtra: true })}
            onReset={reset}
          />
        )}

        <RecentJobs
          jobs={recent.data ?? []}
          loading={recent.isLoading}
          error={recent.error}
          stopped={listPoll.stopped || !hasLiveJob(recent.data)}
          onRetry={() => {
            listPoll.reset();
            void recent.refetch();
          }}
          activeId={jobId}
          onView={(j) => {
            upload.reset();
            // Seed with the listed row so the view renders at once; polling refreshes it.
            qc.setQueryData(['batch-job', j.id], j);
            followJob(j.id);
          }}
        />
      </div>
    </Card>
  );
}

// ─────────────────────────────────────────────────────────── steps header

type Stage = 'pick' | 'uploading' | BatchJobStatus;

function Steps({ stage }: { stage: Stage }) {
  const idx =
    stage === 'pick' || stage === 'uploading'
      ? 0
      : stage === 'queued' || stage === 'running'
        ? 1
        : 2;
  const failed = stage === 'failed';
  const steps = ['Upload file', 'Predict', 'Download'];
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px]" aria-label="Progress">
      {steps.map((label, i) => {
        const isFailedStep = failed && i === 1;
        const done = !isFailedStep && (i < idx || (stage === 'succeeded' && i === 2));
        const current = !done && !isFailedStep && i === idx && !failed;
        return (
          <li key={label} className="flex items-center gap-2">
            {i > 0 && <span className="h-px w-5 bg-ink-200 dark:bg-ink-700" aria-hidden />}
            <span
              className={`flex h-5 w-5 items-center justify-center rounded-full border text-[11px] ${
                isFailedStep
                  ? 'border-danger-500 bg-danger-500 text-white'
                  : done
                    ? 'border-ink-900 bg-ink-900 text-white dark:border-ink-100 dark:bg-ink-100 dark:text-ink-900'
                    : current
                      ? 'border-accent-600 text-accent-600 ring-[3px] ring-accent-100 dark:text-accent-400 dark:ring-accent-500/20'
                      : 'border-ink-300 text-ink-400 dark:border-ink-600'
              }`}
              aria-hidden
            >
              {isFailedStep ? (
                <X className="h-3 w-3" strokeWidth={3} />
              ) : done ? (
                <Check className="h-3 w-3" strokeWidth={3} />
              ) : (
                i + 1
              )}
            </span>
            <span
              className={
                current || isFailedStep
                  ? 'font-medium text-ink-900 dark:text-ink-50'
                  : done
                    ? 'text-ink-600 dark:text-ink-300'
                    : 'text-ink-400'
              }
              aria-current={current ? 'step' : undefined}
            >
              {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

// ─────────────────────────────────────────────────────────── 1. pick a file

function PickStep({
  file,
  disabled,
  ignoreExtra,
  onIgnoreExtra,
  onPick,
  onClear,
  onStart,
  pipelineId,
  error,
}: {
  file: File | null;
  disabled: boolean;
  ignoreExtra: boolean;
  onIgnoreExtra: (v: boolean) => void;
  onPick: (f: File | null | undefined) => void;
  onClear: () => void;
  onStart: () => void;
  pipelineId?: string | null;
  error: string | null;
}) {
  const inputId = useId();
  const ignoreId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const onDrop = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setDragging(false);
    if (!disabled) onPick(e.dataTransfer.files?.[0]);
  };

  return (
    <div className="space-y-3">
      <label
        htmlFor={inputId}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed px-4 py-6 text-center transition-colors focus-within:ring-2 focus-within:ring-accent-500 ${
          disabled
            ? 'cursor-not-allowed border-ink-200 opacity-60 dark:border-ink-700'
            : dragging
              ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
              : 'border-ink-300 hover:border-accent-400 hover:bg-ink-50 dark:border-ink-700 dark:hover:bg-ink-800/40'
        }`}
      >
        <FileUp className="h-5 w-5 text-accent-600 dark:text-accent-400" aria-hidden />
        <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">
          Drop a file here or <span className="text-accent-600 dark:text-accent-400">browse</span>
        </span>
        <span className="text-[12px] text-ink-500">CSV, Excel (.xlsx) or Parquet</span>
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept={BATCH_ACCEPT}
          disabled={disabled}
          aria-label="File to predict"
          className="sr-only"
          onChange={(e) => {
            onPick(e.target.files?.[0]);
            // Allow re-selecting the same file after clearing it.
            e.target.value = '';
          }}
        />
      </label>

      {file && (
        <div className="flex items-center gap-2.5 rounded-lg border border-[#ececef] px-3 py-2 dark:border-ink-800">
          <FileSpreadsheet className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-[13px] text-ink-900 dark:text-ink-50" title={file.name}>
            {file.name}
          </span>
          <span className="shrink-0 text-[12px] text-ink-500">{formatBytes(file.size)}</span>
          <button
            type="button"
            onClick={onClear}
            aria-label="Remove file"
            className="rounded-md p-1 text-ink-400 hover:bg-ink-100 hover:text-ink-700 dark:hover:bg-ink-800 dark:hover:text-ink-200"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>
      )}

      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg bg-danger-50 px-3 py-2 text-[13px] text-danger-600 dark:bg-danger-500/15 dark:text-danger-500"
        >
          <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          <span className="min-w-0 break-words">{error}</span>
        </p>
      )}

      <div className="flex items-start gap-2.5">
        <Checkbox
          checked={ignoreExtra}
          onChange={onIgnoreExtra}
          disabled={disabled}
          aria-label="Ignore extra columns"
          aria-describedby={ignoreId}
          className="mt-0.5"
        />
        <div className="text-[13px]">
          <span className="text-ink-800 dark:text-ink-100">Ignore extra columns</span>
          <p id={ignoreId} className="text-[12px] text-ink-500">
            Columns the model does not use are kept in the result file but not sent to the model.
          </p>
        </div>
      </div>

      {pipelineId && <ExpectedColumns pipelineId={pipelineId} />}

      <div className="flex justify-end">
        <Button variant="primary" icon={Play} disabled={!file || disabled} onClick={onStart}>
          Run batch prediction
        </Button>
      </div>
    </div>
  );
}

function ExpectedColumns({ pipelineId }: { pipelineId: string }) {
  const [showAll, setShowAll] = useState(false);
  const schema = useQuery({
    queryKey: ['pipelines', pipelineId, 'input-schema'],
    queryFn: () => pipelinesApi.inputSchema(pipelineId),
    staleTime: 5 * 60 * 1000,
  });
  const cols = (schema.data?.columns ?? []).map((c) => c.name);
  if (cols.length === 0) return null;
  const shown = showAll ? cols : cols.slice(0, PREVIEW_COLUMNS);

  const downloadTemplate = () => {
    const url = URL.createObjectURL(new Blob([templateCsv(cols)], { type: 'text/csv' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'batch_template.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  return (
    <div className="space-y-2 rounded-lg bg-ink-50 px-3 py-2.5 dark:bg-ink-800/50">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[12px] font-medium text-ink-700 dark:text-ink-200">
          Your file needs these {cols.length} columns
        </span>
        <Button variant="ghost" icon={Download} onClick={downloadTemplate} className="!px-2 !py-1 text-[12px]">
          Template CSV
        </Button>
      </div>
      <ColumnChips columns={shown} />
      {cols.length > PREVIEW_COLUMNS && (
        <button
          type="button"
          onClick={() => setShowAll((v) => !v)}
          className="text-[12px] text-accent-600 hover:underline dark:text-accent-400"
        >
          {showAll ? 'Show fewer' : `Show all ${cols.length}`}
        </button>
      )}
    </div>
  );
}

function ColumnChips({ columns, tone = 'neutral' }: { columns: string[]; tone?: 'neutral' | 'danger' | 'warn' }) {
  const cls = {
    neutral: 'bg-white text-ink-700 border-ink-200 dark:bg-ink-900 dark:text-ink-200 dark:border-ink-700',
    danger: 'bg-white text-danger-600 border-danger-500/40 dark:bg-ink-900 dark:text-danger-500',
    warn: 'bg-white text-warn-600 border-warn-500/40 dark:bg-ink-900 dark:text-warn-500',
  }[tone];
  return (
    <ul className="flex flex-wrap gap-1.5">
      {columns.map((c) => (
        <li key={c} className={`max-w-full truncate rounded-md border px-1.5 py-0.5 font-mono text-[11.5px] ${cls}`}>
          {c}
        </li>
      ))}
    </ul>
  );
}

// ─────────────────────────────────────────────────────────── 2. progress

function Progress({ label, fraction }: { label: string; fraction?: number }) {
  const determinate = fraction !== undefined;
  const pct = determinate ? Math.round(fraction * 100) : undefined;
  return (
    <div className="space-y-1.5" role="status">
      <div className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
        <Loader2 className="h-4 w-4 shrink-0 animate-spin text-accent-600" aria-hidden />
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {pct !== undefined && <span className="shrink-0 font-mono text-[12px] tabular-nums">{pct}%</span>}
      </div>
      <div
        className="h-1 overflow-hidden rounded bg-ink-200 dark:bg-ink-800"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <div
          className={`h-full rounded bg-gradient-to-r from-accent-600 to-cyan-500 ${determinate ? '' : 'w-full animate-pulse'}`}
          style={determinate ? { width: `${pct}%` } : undefined}
        />
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────── 3. result

function DoneStep({ job, onReset }: { job: BatchJob; onReset: () => void }) {
  const download = useMutation({
    mutationFn: () => batchPredictionsApi.download(job.id, resultFilename(job)),
  });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-lg bg-success-50 px-3 py-2.5 dark:bg-success-500/15">
        <CircleCheck className="h-5 w-5 shrink-0 text-success-600 dark:text-success-500" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-medium text-ink-900 dark:text-ink-50">
            {job.n_rows != null
              ? `${job.n_rows.toLocaleString()} ${job.n_rows === 1 ? 'row' : 'rows'} predicted`
              : 'Predictions ready'}
          </p>
          <p className="truncate text-[12px] text-ink-600 dark:text-ink-300" title={resultFilename(job)}>
            {resultFilename(job)}
          </p>
        </div>
        <Button
          variant="primary"
          icon={Download}
          disabled={download.isPending}
          onClick={() => download.mutate()}
        >
          {download.isPending ? 'Downloading...' : 'Download result'}
        </Button>
      </div>
      {download.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(download.error)}
        </p>
      )}
      <Warnings warnings={job.warnings} />
      <div className="flex justify-end">
        <Button variant="secondary" icon={RotateCcw} onClick={onReset}>
          Predict another file
        </Button>
      </div>
    </div>
  );
}

function Warnings({ warnings }: { warnings: string[] }) {
  if (!warnings || warnings.length === 0) return null;
  return (
    <ul className="space-y-1">
      {warnings.map((w) => (
        <li
          key={w}
          className="flex items-start gap-2 rounded-lg bg-warn-50 px-3 py-2 text-[12px] text-warn-600 dark:bg-warn-500/15 dark:text-warn-500"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 break-words">{w}</span>
        </li>
      ))}
    </ul>
  );
}

function FailedStep({
  job,
  canRetryIgnoringExtra,
  onRetryIgnoringExtra,
  onReset,
}: {
  job: BatchJob;
  canRetryIgnoringExtra: boolean;
  onRetryIgnoringExtra: () => void;
  onReset: () => void;
}) {
  const issues = columnIssues(job);
  const onlyExtra = !!issues && issues.missing.length === 0 && issues.extra.length > 0;
  return (
    <div className="space-y-3" role="alert">
      <div className="rounded-lg border border-danger-500/30 bg-danger-50 px-3 py-2.5 dark:bg-danger-500/10">
        <p className="flex items-center gap-2 text-[13px] font-medium text-danger-600 dark:text-danger-500">
          <CircleAlert className="h-4 w-4 shrink-0" aria-hidden />
          {issues ? "The file's columns do not match the model" : 'The batch prediction failed'}
        </p>
        {issues ? (
          <div className="mt-2.5 space-y-3">
            {issues.missing.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[12.5px] text-ink-800 dark:text-ink-100">
                  <span className="font-medium">Missing columns ({issues.missing.length}).</span>{' '}
                  Add these to your file:
                </p>
                <ColumnChips columns={issues.missing} tone="danger" />
              </div>
            )}
            {issues.extra.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[12.5px] text-ink-800 dark:text-ink-100">
                  <span className="font-medium">Extra columns ({issues.extra.length}).</span>{' '}
                  The model does not use these. Remove them, or upload the file again with
                  "Ignore extra columns" turned on:
                </p>
                <ColumnChips columns={issues.extra} tone="warn" />
              </div>
            )}
          </div>
        ) : (
          <JobErrorBody job={job} />
        )}
      </div>
      <Warnings warnings={job.warnings} />
      <div className="flex flex-wrap justify-end gap-2">
        {onlyExtra && canRetryIgnoringExtra && (
          <Button variant="primary" icon={Play} onClick={onRetryIgnoringExtra}>
            Run again ignoring extra columns
          </Button>
        )}
        <Button variant="secondary" icon={RotateCcw} onClick={onReset}>
          Upload another file
        </Button>
      </div>
    </div>
  );
}

function JobErrorBody({ job }: { job: BatchJob }) {
  const { summary, detail } = describeJobError(job);
  return (
    <div className="mt-1.5 space-y-1.5">
      <p className="break-words text-[12.5px] text-ink-700 dark:text-ink-200">{summary}</p>
      {detail && (
        <details className="group text-[12px] text-ink-600 dark:text-ink-300">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-ink-500 hover:text-ink-800 dark:hover:text-ink-100 [&::-webkit-details-marker]:hidden">
            <ChevronRight className="h-3.5 w-3.5 transition-transform group-open:rotate-90" aria-hidden />
            Technical details
          </summary>
          <p className="mt-1 break-words font-mono text-[11.5px]">{detail}</p>
        </details>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────── polling errors

/**
 * Counts consecutive failed polls for one query. `track` wraps the query
 * function; `ref` is read by `refetchInterval`, `count`/`stopped` drive the UI.
 */
function usePollFailures() {
  const ref = useRef(0);
  const [count, setCount] = useState(0);
  const track =
    <T,>(fn: () => Promise<T>) =>
    async (): Promise<T> => {
      try {
        const result = await fn();
        ref.current = 0;
        setCount(0);
        return result;
      } catch (err) {
        ref.current = isPermanentPollError(err) ? MAX_POLL_FAILURES : ref.current + 1;
        setCount(ref.current);
        throw err;
      }
    };
  const reset = () => {
    ref.current = 0;
    setCount(0);
  };
  return { ref, track, reset, stopped: count >= MAX_POLL_FAILURES };
}

function PollError({
  error,
  stopped,
  what,
  onRetry,
}: {
  error: unknown;
  /** Polling gave up (or never polls): offer Retry instead of "trying again". */
  stopped: boolean;
  what: string;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-2 rounded-lg bg-danger-50 px-3 py-2 text-[12.5px] text-danger-600 dark:bg-danger-500/15 dark:text-danger-500"
    >
      <CircleAlert className="h-4 w-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1 break-words">
        {stopped
          ? `Could not load ${what}: ${errorMessage(error)}`
          : `Could not load ${what} (${errorMessage(error)}). Trying again...`}
      </span>
      {stopped && (
        <Button variant="secondary" icon={RotateCcw} onClick={onRetry} className="!px-2 !py-1 text-[12px]">
          Retry
        </Button>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────── recent jobs

function failureReason(j: BatchJob): string {
  return columnIssues(j) ? "The file's columns do not match the model" : describeJobError(j).summary;
}

function RecentJobs({
  jobs,
  loading,
  error,
  stopped,
  onRetry,
  activeId,
  onView,
}: {
  jobs: BatchJob[];
  loading: boolean;
  error: unknown;
  stopped: boolean;
  onRetry: () => void;
  activeId: string | null;
  onView: (job: BatchJob) => void;
}) {
  const download = useMutation({
    mutationFn: (j: BatchJob) => batchPredictionsApi.download(j.id, resultFilename(j)),
  });
  if (loading) return null;
  return (
    <section className="space-y-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
      <h3 className="text-[12px] font-medium uppercase tracking-wider text-ink-500">Recent jobs</h3>
      {error ? (
        <PollError error={error} stopped={stopped} what="recent jobs" onRetry={onRetry} />
      ) : null}
      {jobs.length === 0 ? (
        error ? null : <p className="text-[12.5px] text-ink-500">No batch predictions yet.</p>
      ) : (
        <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800" aria-label="Recent batch jobs">
          {jobs.map((j) => (
            <li
              key={j.id}
              className={`flex items-center gap-2.5 py-2 ${j.id === activeId ? 'bg-accent-50/50 dark:bg-accent-500/5' : ''}`}
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span
                    className="truncate text-[13px] text-ink-900 dark:text-ink-50"
                    title={j.input_filename ?? undefined}
                  >
                    {j.input_filename ?? 'Untitled file'}
                  </span>
                  <span className={`${STATUS_PILL[j.status]} shrink-0`}>{STATUS_LABEL[j.status]}</span>
                </div>
                <p className="text-[11.5px] text-ink-500">
                  {formatDateTime(j.created_at)}
                  {j.n_rows != null && ` · ${j.n_rows.toLocaleString()} rows`}
                </p>
                {j.status === 'failed' && (
                  <p
                    className="truncate text-[11.5px] text-danger-600 dark:text-danger-500"
                    title={failureReason(j)}
                  >
                    {failureReason(j)}
                  </p>
                )}
              </div>
              {j.status === 'succeeded' ? (
                <Button
                  variant="ghost"
                  icon={Download}
                  aria-label={`Download predictions for ${j.input_filename ?? 'file'}`}
                  disabled={download.isPending}
                  onClick={() => download.mutate(j)}
                  className="!px-2 !py-1"
                />
              ) : (
                <Button
                  variant="ghost"
                  icon={Eye}
                  aria-label={`View job for ${j.input_filename ?? 'file'}`}
                  onClick={() => onView(j)}
                  className="!px-2 !py-1"
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {download.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(download.error)}
        </p>
      )}
    </section>
  );
}

/**
 * "Add data" dialog: one entry point to bring a dataset into a workspace,
 * either by uploading a file (CSV, Excel, Parquet) or by connecting a
 * database and picking a table / SQL query.
 */
import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, FileSpreadsheet, Plug, UploadCloud, XCircle } from 'lucide-react';
import { connectionsApi, dataSourcesApi, secretsApi } from '@/api/endpoints';
import type { ConnectionPreview } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from './Dialog';
import { Button } from './ui/Button';
import { Select } from './ui/Select';
import { SegmentedControl } from './ui/SegmentedControl';
import { ConnectionFields, MaturityBadge } from './ConnectionForm';
import {
  buildConnectionConfig,
  kindLabel,
  secretKindFor,
} from './connectionForm.helpers';
import {
  ACCEPTED_EXTENSIONS,
  formatForFile,
  sizeError,
  uploadErrorMessage,
} from './addData.helpers';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { planLimitFromError } from '@/api/planLimit';

// --------------------------------------------------------------- file helpers

const ROUTES = {
  csv: dataSourcesApi.uploadCsv,
  excel: dataSourcesApi.uploadExcel,
  parquet: dataSourcesApi.uploadParquet,
} as const;

// -------------------------------------------------------------------- dialog

type Tab = 'file' | 'database';

export interface AddDataDialogProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
  initialTab?: Tab;
}

export function AddDataDialog({
  workspaceId,
  open,
  onClose,
  initialTab = 'file',
}: AddDataDialogProps) {
  const [tab, setTab] = useState<Tab>(initialTab);

  useEffect(() => {
    if (open) setTab(initialTab);
  }, [open, initialTab]);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add data"
      description="Upload a file or connect a database. Either way the dataset shows up in this workspace's data sources."
      size="lg"
    >
      <div className="space-y-5">
        <SegmentedControl<Tab>
          aria-label="Data origin"
          value={tab}
          onChange={setTab}
          options={[
            { value: 'file', label: 'Upload a file' },
            { value: 'database', label: 'Connect a database' },
          ]}
        />
        {tab === 'file' ? (
          <UploadPanel workspaceId={workspaceId} onDone={onClose} onCancel={onClose} />
        ) : (
          <DatabasePanel workspaceId={workspaceId} onDone={onClose} onCancel={onClose} />
        )}
      </div>
    </Dialog>
  );
}

// -------------------------------------------------------------- upload panel

function UploadPanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);

  const format = file ? formatForFile(file.name) : null;

  const choose = (f: File | null) => {
    setProgress(0);
    if (!f) {
      setFile(null);
      return;
    }
    if (!formatForFile(f.name)) {
      setFile(null);
      setFileError(`"${f.name}" is not supported. Use ${ACCEPTED_EXTENSIONS.join(', ')}.`);
      return;
    }
    const tooBig = sizeError(f);
    if (tooBig) {
      setFile(null);
      setFileError(tooBig);
      return;
    }
    setFileError(null);
    setFile(f);
    setName((prev) => prev || f.name);
  };

  const upload = useMutation({
    mutationFn: () => {
      if (!file || !format) throw new Error('Pick a file first.');
      return ROUTES[format](workspaceId, file, name.trim() || file.name, undefined, setProgress);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone();
    },
  });

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    choose(e.dataTransfer.files?.[0] ?? null);
  };

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (file && format) upload.mutate();
      }}
    >
      <div
        data-testid="drop-zone"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-2 rounded-xl border-2 border-dashed px-4 py-8 text-center transition-colors ${
          dragging
            ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
            : 'border-ink-300 bg-white dark:border-ink-700 dark:bg-ink-900'
        }`}
      >
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
          {file ? (
            <FileSpreadsheet className="h-5 w-5" aria-hidden />
          ) : (
            <UploadCloud className="h-5 w-5" aria-hidden />
          )}
        </span>
        {file ? (
          <p className="text-sm font-medium text-ink-900 dark:text-ink-50">{file.name}</p>
        ) : (
          <p className="text-sm text-ink-600 dark:text-ink-300">
            Drag a file here, or choose one from disk.
          </p>
        )}
        <p className="text-xs text-ink-500">CSV, Excel (.xlsx, .xls) or Parquet.</p>
        <input
          ref={fileRef}
          id="add-data-file"
          aria-label="Data file"
          type="file"
          accept={ACCEPTED_EXTENSIONS.join(',')}
          className="sr-only"
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
        <Button onClick={() => fileRef.current?.click()}>
          {file ? 'Choose a different file' : 'Choose file'}
        </Button>
      </div>
      {fileError && <p className="error">{fileError}</p>}
      {format === 'excel' && (
        <p className="text-xs text-ink-500">
          Excel workbooks are read from their first sheet.
        </p>
      )}

      <div>
        <label className="field" htmlFor="add-data-name">
          Name
        </label>
        <input
          id="add-data-name"
          className="input w-full"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={file?.name ?? 'my-dataset'}
        />
      </div>

      {upload.isPending && (
        <div>
          <div
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(progress * 100)}
            className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
          >
            <div
              className="h-full bg-accent-600 transition-all"
              style={{ width: `${Math.round(progress * 100)}%` }}
            />
          </div>
          <p className="mt-1 text-xs text-ink-500">
            Uploading {Math.round(progress * 100)}%
          </p>
        </div>
      )}
      {upload.error &&
        (planLimitFromError(upload.error) ? (
          <PlanLimitNotice error={upload.error} workspaceId={workspaceId} />
        ) : (
          <p className="error">{uploadErrorMessage(upload.error, format)}</p>
        ))}

      <div className="flex items-center justify-end gap-2 pt-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={!file || upload.isPending}>
          {upload.isPending ? 'Uploading...' : 'Upload'}
        </Button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------ database panel

const NEW_CONNECTION = '__new__';

/** A connection that was created but did not pass its test. */
class TestFailed extends Error {
  detail: string | null;
  constructor(detail: string | null) {
    super(detail ?? 'Connection failed');
    this.detail = detail;
  }
}
const HIDDEN_KINDS = new Set(['csv_upload', 'excel_upload', 'parquet_upload', 's3']);
/** Kinds whose driver accepts a free-form SQL query. */
const NO_SQL_KINDS = new Set(['http']);

function DatabasePanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const [kind, setKind] = useState('');
  const [connectionId, setConnectionId] = useState(NEW_CONNECTION);
  const [connName, setConnName] = useState('');
  const [values, setValues] = useState<Record<string, string>>({});
  const [secretId, setSecretId] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [testResult, setTestResult] = useState<{ ok: boolean; error: string | null } | null>(
    null,
  );
  const [mode, setMode] = useState<'table' | 'query'>('table');
  const [table, setTable] = useState('');
  const [query, setQuery] = useState('');
  const [dsName, setDsName] = useState('');
  const [preview, setPreview] = useState<ConnectionPreview | null>(null);

  const kinds = useQuery({
    queryKey: ['datasource-kinds'],
    queryFn: () => connectionsApi.kinds(),
    staleTime: Infinity,
  });
  const catalogue = useMemo(
    () => (kinds.data?.catalogue ?? []).filter((c) => !HIDDEN_KINDS.has(c.kind)),
    [kinds.data],
  );

  const connections = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
  });
  const ofKind = useMemo(
    () => (connections.data ?? []).filter((c) => c.kind === kind),
    [connections.data, kind],
  );

  const resetPicks = () => {
    setTestResult(null);
    setTable('');
    setQuery('');
    setPreview(null);
  };

  const creating = connectionId === NEW_CONNECTION;
  const selected = ofKind.find((c) => c.id === connectionId);

  const test = useMutation({
    mutationFn: async () => {
      if (connectionId !== NEW_CONNECTION) {
        return connectionsApi.test(workspaceId, connectionId);
      }
      // Create the secret and connection, test them, and keep both only if the
      // test passes: a failed attempt must not leave orphans, and a retry must
      // not stack duplicates.
      let createdSecret: string | null = null;
      let createdConnection: string | null = null;
      try {
        let sid = secretId;
        if (!sid && newPassword) {
          const secret = await secretsApi.create(workspaceId, {
            name: `${connName.trim()}-credentials`,
            value: newPassword,
            kind: secretKindFor(kind),
          });
          createdSecret = secret.id;
          sid = secret.id;
        }
        const created = await connectionsApi.create(workspaceId, {
          name: connName.trim(),
          kind,
          config: buildConnectionConfig(kind, values),
          secret_id: sid || undefined,
        });
        createdConnection = created.id;
        const result = await connectionsApi.test(workspaceId, created.id);
        if (!result.ok) throw new TestFailed(result.error);
        await qc.invalidateQueries({ queryKey: ['connections', workspaceId] });
        if (createdSecret) {
          setSecretId(createdSecret);
          await qc.invalidateQueries({ queryKey: ['secrets', workspaceId] });
        }
        setConnectionId(created.id);
        return result;
      } catch (err) {
        if (createdConnection) {
          await connectionsApi.delete(workspaceId, createdConnection).catch(() => undefined);
        }
        if (createdSecret) {
          await secretsApi.delete(workspaceId, createdSecret).catch(() => undefined);
        }
        throw err;
      }
    },
    onSuccess: (r) => setTestResult(r),
    onError: (err) =>
      setTestResult({
        ok: false,
        error: err instanceof TestFailed ? err.detail : errorMessage(err),
      }),
  });

  const activeId = creating ? null : connectionId;
  const tested = testResult?.ok === true;

  const tables = useQuery({
    queryKey: ['connections', workspaceId, activeId, 'tables'],
    queryFn: () => connectionsApi.tables(workspaceId, activeId as string),
    enabled: tested && !!activeId && mode === 'table',
  });

  const target = mode === 'table' ? { table } : { query: query.trim() };
  const hasTarget = mode === 'table' ? !!table : !!query.trim();

  const previewMut = useMutation({
    mutationFn: () =>
      connectionsApi.preview(workspaceId, activeId as string, { ...target, limit: 10 }),
    onSuccess: setPreview,
  });

  const register = useMutation({
    mutationFn: () =>
      connectionsApi.registerAsDataSource(workspaceId, {
        connection_id: activeId as string,
        ...target,
        name: dsName.trim() || undefined,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone();
    },
  });

  const canTest = creating ? !!connName.trim() && !!kind : !!selected;
  const sqlAllowed = !NO_SQL_KINDS.has(kind);

  return (
    <div className="space-y-5">
      <section aria-label="Connector">
        <h3 className="field">Connector</h3>
        {kinds.isLoading && <p className="text-sm text-ink-500">Loading connectors...</p>}
        {kinds.error && <p className="error">{errorMessage(kinds.error)}</p>}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {catalogue.map((c) => (
            <button
              key={c.kind}
              type="button"
              aria-pressed={kind === c.kind}
              onClick={() => {
                setKind(c.kind);
                setConnectionId(NEW_CONNECTION);
                setValues({});
                resetPicks();
              }}
              className={`flex flex-col items-start gap-1 rounded-[9px] border px-3 py-2 text-left text-[13px] font-medium transition-colors ${
                kind === c.kind
                  ? 'border-accent-600 bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300'
                  : 'border-ink-200 bg-white text-ink-800 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100 dark:hover:bg-ink-800'
              }`}
            >
              <span className="flex items-center gap-1.5">
                <Plug className="h-3.5 w-3.5" aria-hidden />
                {kindLabel(c.kind)}
              </span>
              <MaturityBadge maturity={c.maturity} />
            </button>
          ))}
        </div>
      </section>

      {kind && (
        <section aria-label="Connection details" className="space-y-3">
          <div>
            <span className="field">Connection</span>
            <Select
              aria-label="Connection"
              value={connectionId}
              onChange={(v) => {
                setConnectionId(v);
                resetPicks();
              }}
              options={[
                { value: NEW_CONNECTION, label: 'Create a new connection' },
                ...ofKind.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
          </div>
          {creating && (
            <>
              <label className="block">
                <span className="field">Connection name</span>
                <input
                  className="input w-full"
                  value={connName}
                  onChange={(e) => setConnName(e.target.value)}
                  placeholder="prod-warehouse"
                />
              </label>
              <ConnectionFields
                wsId={workspaceId}
                kind={kind}
                values={values}
                onValuesChange={setValues}
                secretId={secretId}
                onSecretIdChange={setSecretId}
                newPassword={newPassword}
                onNewPasswordChange={setNewPassword}
              />
            </>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => test.mutate()} disabled={!canTest || test.isPending}>
              {test.isPending ? 'Testing...' : 'Test connection'}
            </Button>
            {testResult?.ok && (
              <span className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-4 w-4" aria-hidden />
                Connection works
              </span>
            )}
            {testResult && !testResult.ok && (
              <span
                role="alert"
                className="inline-flex items-center gap-1.5 text-sm text-red-600 dark:text-red-400"
              >
                <XCircle className="h-4 w-4 shrink-0" aria-hidden />
                {testResult.error ?? 'Connection failed'}
              </span>
            )}
          </div>
        </section>
      )}

      {tested && activeId && (
        <section aria-label="Data to import" className="space-y-3">
          {sqlAllowed && (
            <SegmentedControl<'table' | 'query'>
              aria-label="Import mode"
              value={mode}
              onChange={(m) => {
                setMode(m);
                setPreview(null);
              }}
              options={[
                { value: 'table', label: 'Table' },
                { value: 'query', label: 'SQL query' },
              ]}
            />
          )}
          {mode === 'table' ? (
            <div>
              <span className="field">Table</span>
              {tables.isLoading && <p className="text-sm text-ink-500">Listing tables...</p>}
              {tables.error && <p className="error">{errorMessage(tables.error)}</p>}
              {tables.data && (
                <Select
                  aria-label="Table"
                  value={table}
                  onChange={(v) => {
                    setTable(v);
                    setPreview(null);
                  }}
                  options={[
                    {
                      value: '',
                      label:
                        tables.data.tables.length === 0 ? 'No tables found' : 'Pick a table',
                    },
                    ...tables.data.tables.map((t) => ({ value: t, label: t })),
                  ]}
                />
              )}
            </div>
          ) : (
            <label className="block">
              <span className="field">SQL query</span>
              <textarea
                className="input w-full font-mono text-xs"
                rows={4}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPreview(null);
                }}
                placeholder="SELECT * FROM orders WHERE created_at > '2025-01-01'"
              />
            </label>
          )}

          <div>
            <Button
              onClick={() => previewMut.mutate()}
              disabled={!hasTarget || previewMut.isPending}
            >
              {previewMut.isPending ? 'Loading preview...' : 'Preview rows'}
            </Button>
          </div>
          {previewMut.error && <p className="error">{errorMessage(previewMut.error)}</p>}
          {preview && <PreviewTable preview={preview} />}

          <label className="block">
            <span className="field">Data source name</span>
            <input
              className="input w-full"
              value={dsName}
              onChange={(e) => setDsName(e.target.value)}
              placeholder={
                mode === 'table' && table
                  ? `${selected?.name ?? 'connection'}:${table}`
                  : 'my-query'
              }
            />
          </label>
          {register.error && <p className="error">{errorMessage(register.error)}</p>}
        </section>
      )}

      <div className="flex items-center justify-end gap-2 pt-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          variant="primary"
          disabled={!tested || !hasTarget || register.isPending}
          onClick={() => register.mutate()}
        >
          {register.isPending ? 'Adding...' : 'Add data source'}
        </Button>
      </div>
    </div>
  );
}

function PreviewTable({ preview }: { preview: ConnectionPreview }) {
  const cols = preview.columns.map((c) => c.name);
  return (
    <div>
      <p className="mb-1 text-xs text-ink-500">
        {preview.row_count != null && <>{preview.row_count.toLocaleString()} rows total · </>}
        showing the first {preview.sample_rows.length}
      </p>
      <div className="max-h-56 overflow-auto rounded-lg border border-[#ececef] dark:border-ink-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-ink-50 dark:bg-ink-800">
            <tr>
              {cols.map((c, i) => (
                <th key={`${i}-${c}`} className="whitespace-nowrap px-2.5 py-1.5 font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.sample_rows.map((row, i) => (
              <tr key={i} className="border-t border-[#f1f1f3] dark:border-ink-800">
                {cols.map((c, j) => (
                  <td key={`${j}-${c}`} className="whitespace-nowrap px-2.5 py-1.5 font-mono">
                    {row[c] == null ? '' : String(row[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

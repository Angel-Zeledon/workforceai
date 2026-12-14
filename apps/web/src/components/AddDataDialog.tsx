/**
 * "Add data" dialog: one entry point to bring a dataset into a workspace,
 * either by uploading a file (CSV, Excel, Parquet) or by connecting a
 * database and picking a table / SQL query.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, FileSpreadsheet, UploadCloud, XCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi, dataSourcesApi, secretsApi } from '@/api/endpoints';
import { connectorsApi } from '@/api/connectorsApi';
import type { FileOptions } from '@/api/connectorsApi';
import { FilePreview, FileReadingSettings } from './connectors/FileReadingSettings';
import type { ConnectionPreview } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useConnectionTestError } from './connectionTestError';
import { Dialog } from './Dialog';
import { Button } from './ui/Button';
import { Select } from './ui/Select';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

import { SegmentedControl } from './ui/SegmentedControl';
import { ConnectorForm, FILE_FIELD } from './connectors/ConnectorForm';
import { ConnectorGallery } from './connectors/ConnectorGallery';
import { ImportOptions } from './connectors/ImportOptions';
import { SchemaBrowser } from './connectors/SchemaBrowser';
import {
  buildImportOptions,
  buildSpecConfig,
  hasCapability,
  isCollectionSpec,
  missingSpecFields,
  useConnectorCatalog,
} from './connectors/connectors.helpers';
import {
  buildConnectionConfig,
  kindUsesSecret,
  missingRequiredFields,
  secretIsRequired,
  secretKindFor,
} from './connectionForm.helpers';
import {
  ACCEPTED_EXTENSIONS,
  extensionFormat,
  formatForFile,
  nameProblemFor,
  sizeError,
  uploadErrorMessage,
} from './addData.helpers';
import { SamplesPanel, SyntheticPanel, UrlPanel } from './AddDataImport';
import { ObjectBrowserDialog } from './integrations/ObjectBrowserDialog';
import { HuggingFaceImportDialog } from './integrations/HuggingFaceImportDialog';
import { isBrowsableKind } from './integrations/integrations.helpers';
import type { DataSource } from '@/api/types';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { planLimitFromError } from '@/api/planLimit';
import { formatInteger, formatPercent } from '@/i18n/format';
import { ImageUploadPanel } from '@/components/images/ImageUploadPanel';
import { useImageCapabilities } from '@/hooks/useImageCapabilities';

// --------------------------------------------------------------- file helpers

const ROUTES = {
  csv: dataSourcesApi.uploadCsv,
  excel: dataSourcesApi.uploadExcel,
  parquet: dataSourcesApi.uploadParquet,
  json: dataSourcesApi.uploadJson,
} as const;

const hasOptions = (o: FileOptions) => Object.values(o).some((v) => v !== undefined && v !== '');

// -------------------------------------------------------------------- dialog

export type AddDataTab = 'file' | 'url' | 'samples' | 'synthetic' | 'database' | 'hub' | 'images';
type Tab = AddDataTab;

export interface AddDataDialogProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
  initialTab?: Tab;
  /** Called with the new data source's name once it is registered. */
  onAdded?: (name: string, created?: DataSource) => void;
  /** With a project, a sample can also create a pipeline (task and target filled in). */
  projectId?: string;
  onPipelineCreated?: (specId: string) => void;
}

export function AddDataDialog({
  workspaceId,
  open,
  onClose,
  initialTab = 'file',
  onAdded,
  projectId,
  onPipelineCreated,
}: AddDataDialogProps) {
  const { t } = useTranslation('data');
  const [tab, setTab] = useState<Tab>(initialTab);
  // Photos are offered only where the server can classify them.
  const images = useImageCapabilities(open ? workspaceId : undefined);
  const imageCaps = images.available ? images.caps : undefined;

  useEffect(() => {
    if (open) setTab(initialTab);
  }, [open, initialTab]);

  const done = (name: string, created?: DataSource) => {
    onAdded?.(name, created);
    onClose();
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('addData.title')}
      description={t('addData.description')}
      size="lg"
    >
      <div className="space-y-5">
        <SegmentedControl<Tab>
          aria-label={t('addData.originAria')}
          className="max-w-full overflow-x-auto"
          buttonClassName="shrink-0"
          value={tab}
          onChange={setTab}
          options={[
            { value: 'file', label: t('addData.tabFile') },
            { value: 'url', label: t('addData.tabUrl') },
            { value: 'samples', label: t('addData.tabSamples') },
            { value: 'synthetic', label: t('addData.tabSynthetic') },
            { value: 'database', label: t('addData.tabDatabase') },
            { value: 'hub', label: t('addData.tabHub') },
            ...(imageCaps ? [{ value: 'images' as const, label: t('addData.tabImages') }] : []),
          ]}
        />
        {tab === 'images' && imageCaps && (
          <ImageUploadPanel
            workspaceId={workspaceId}
            caps={imageCaps}
            onDone={(n) => done(n)}
            onCancel={onClose}
          />
        )}
        {tab === 'file' && (
          <UploadPanel workspaceId={workspaceId} onDone={done} onCancel={onClose} />
        )}
        {tab === 'url' && <UrlPanel workspaceId={workspaceId} onDone={done} onCancel={onClose} />}
        {tab === 'samples' && (
          <SamplesPanel
            workspaceId={workspaceId}
            projectId={projectId}
            onDone={done}
            onPipelineCreated={(id) => {
              onPipelineCreated?.(id);
              onClose();
            }}
            onCancel={onClose}
          />
        )}
        {tab === 'synthetic' && (
          <SyntheticPanel workspaceId={workspaceId} onDone={done} onCancel={onClose} />
        )}
        {tab === 'database' && (
          <DatabasePanel workspaceId={workspaceId} onDone={done} onCancel={onClose} onTab={setTab} />
        )}
        {tab === 'hub' && (
          <HubPanel workspaceId={workspaceId} onDone={(n) => done(n)} onCancel={onClose} />
        )}
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- hub panel

function HubPanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: (name: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation('data');
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('addData.hubIntro')}</p>
      <Button variant="primary" onClick={() => setOpen(true)}>
        {t('addData.openHub')}
      </Button>
      <HuggingFaceImportDialog
        workspaceId={workspaceId}
        open={open}
        onClose={() => setOpen(false)}
        onImported={(name, kind) => {
          if (kind === 'dataset') onDone(name);
        }}
      />
      <div className="flex items-center justify-end pt-2">
        <Button variant="ghost" onClick={onCancel}>
          {t('actions.cancel', { ns: 'common' })}
        </Button>
      </div>
    </div>
  );
}

// -------------------------------------------------------------- upload panel

function UploadPanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: (name: string, created?: DataSource) => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const { t: tc } = useTranslation('connectors');
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [sheet, setSheet] = useState('');
  const [opts, setOpts] = useState<FileOptions>({});
  // Cancel (or closing the dialog) aborts an upload in flight.
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  const format = file ? formatForFile(file.name) : null;
  const rawFormat = file ? extensionFormat(file.name) : null;

  // A name that is taken, or too long for the server, is caught here so the
  // person fixes it before waiting for an upload to be refused.
  const existing = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
  });
  const finalName = name.trim() || file?.name || '';
  const nameProblem = nameProblemFor(finalName, existing.data, t);

  const choose = (f: File | null) => {
    setProgress(0);
    setSheet('');
    setOpts({});
    if (!f) {
      setFile(null);
      return;
    }
    if (!formatForFile(f.name)) {
      setFile(null);
      setFileError(t('addData.unsupported', { name: f.name, extensions: ACCEPTED_EXTENSIONS.join(', ') }));
      return;
    }
    const tooBig = sizeError(f, t);
    if (tooBig) {
      setFile(null);
      setFileError(tooBig);
      return;
    }
    setFileError(null);
    setFile(f);
    setName((prev) => prev || f.name);
  };

  // A workbook can hold several sheets: list them so the user picks one.
  const inspection = useQuery({
    queryKey: ['excel-sheets', workspaceId, file?.name, file?.size, file?.lastModified],
    queryFn: () => dataSourcesApi.inspectExcel(workspaceId, file as File),
    enabled: !!file && format === 'excel',
    retry: false,
    staleTime: Infinity,
  });
  // Text and other formats: what the server detects (delimiter, encoding, members ...) and a preview.
  const wantsInspect = format === 'generic' || format === 'csv';
  const fileInspect = useQuery({
    queryKey: ['inspect-file', workspaceId, file?.name, file?.size, file?.lastModified, opts],
    queryFn: () => connectorsApi.inspectFile(workspaceId, file as File, opts),
    enabled: !!file && wantsInspect,
    retry: false,
    staleTime: Infinity,
  });
  const info = fileInspect.data;
  const sheets = inspection.data?.sheets ?? [];
  const chosenSheet = sheet || inspection.data?.default_sheet || '';

  const upload = useMutation({
    mutationFn: () => {
      if (!file || !format) throw new Error(t('addData.pickFileFirst'));
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (format === 'generic' || (hasOptions(opts) && format !== 'parquet')) {
        return connectorsApi.uploadFile(
          workspaceId,
          file,
          name.trim() || file.name,
          format === 'excel' ? { ...opts, sheet_name: chosenSheet || undefined } : opts,
          setProgress,
          ctrl.signal,
        );
      }
      if (format === 'excel') {
        return dataSourcesApi.uploadExcel(
          workspaceId,
          file,
          name.trim() || file.name,
          undefined,
          setProgress,
          chosenSheet || undefined,
          ctrl.signal,
        );
      }
      return ROUTES[format](
        workspaceId,
        file,
        name.trim() || file.name,
        undefined,
        setProgress,
        ctrl.signal,
      );
    },
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone(created.name, created);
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
        if (file && format && !upload.isPending && !nameProblem) upload.mutate();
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
            {t('addData.dropHint')}
          </p>
        )}
        <p className="text-xs text-ink-500">{t('addData.formatsHint')}</p>
        <input
          ref={fileRef}
          id="add-data-file"
          aria-label={t('addData.fileAria')}
          type="file"
          accept={ACCEPTED_EXTENSIONS.join(',')}
          className="sr-only"
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
        <Button onClick={() => fileRef.current?.click()}>
          {file ? t('addData.chooseOther') : t('addData.chooseFile')}
        </Button>
      </div>
      {fileError && <p className="error">{fileError}</p>}
      {format === 'excel' && inspection.isPending && (
        <p className="text-xs text-ink-500">{t('addData.readingSheets')}</p>
      )}
      {format === 'excel' && inspection.error && (
        <p className="error">{uploadErrorMessage(inspection.error, format, t)}</p>
      )}
      {format === 'excel' && sheets.length > 0 && (
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="add-data-sheet">
              {t('addData.sheetLabel')}
            </label>
            <HelpTip id="data.sheet" />
          </div>
          <Select
            id="add-data-sheet"
            value={chosenSheet}
            onChange={setSheet}
            options={sheets.map((s) => ({
              value: s.name,
              label: t('addData.sheetOption', {
                name: s.name,
                rows: formatInteger(s.rows),
                columns: formatInteger(s.columns),
              }),
            }))}
          />
          <p className="mt-1 text-xs text-ink-500">{t('addData.sheetHint')}</p>
        </div>
      )}

      {file && format && (format === 'generic' || format === 'excel' || (format === 'csv' && info)) && (
        <FileReadingSettings
          format={format === 'excel' ? 'excel' : (info?.format ?? rawFormat ?? 'csv')}
          info={info}
          options={opts}
          onChange={setOpts}
        />
      )}
      {wantsInspect && fileInspect.isPending && !!file && format === 'generic' && (
        <p className="text-xs text-ink-500">{tc('upload.reading')}</p>
      )}
      {format === 'generic' && fileInspect.error && (
        <p className="error">{tc('upload.inspectFailed', { message: errorMessage(fileInspect.error) })}</p>
      )}
      {info && <FilePreview info={info} />}

      <div>
        <HelpLabel htmlFor="add-data-name" help="data.adName">
          {t('fields.name', { ns: 'common' })}
        </HelpLabel>
        <input
          id="add-data-name"
          className="input w-full"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={file?.name ?? t('addData.namePlaceholder')}
          aria-invalid={nameProblem ? true : undefined}
        />
        {nameProblem && <p className="error mt-1">{nameProblem}</p>}
      </div>

      {upload.isPending && (
        <div>
          <div
            role="progressbar"
            aria-label={t('addData.progressAria')}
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
            {t('addData.uploadingPercent', { percent: formatPercent(progress, 0) })}
          </p>
        </div>
      )}
      {upload.error &&
        (planLimitFromError(upload.error) ? (
          <PlanLimitNotice error={upload.error} workspaceId={workspaceId} />
        ) : (
          <p className="error">{uploadErrorMessage(upload.error, format, t)}</p>
        ))}

      <div className="flex items-center justify-end gap-2 pt-2">
        <Button
          variant="ghost"
          onClick={() => {
            abortRef.current?.abort();
            onCancel();
          }}
        >
          {t('actions.cancel', { ns: 'common' })}
        </Button>
        <Button
          type="submit"
          variant="primary"
          title={!file ? t('addData.pickFileFirst') : (nameProblem ?? undefined)}
          disabled={
            !file ||
            upload.isPending ||
            !!nameProblem ||
            (format === 'excel' && !!inspection.error) ||
            (format === 'generic' && !!fileInspect.error)
          }
        >
          {upload.isPending ? t('addData.uploading') : t('actions.upload', { ns: 'common' })}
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
  code: string | null;
  constructor(detail: string | null, code: string | null = null) {
    super(detail ?? 'Connection failed');
    this.detail = detail;
    this.code = code;
  }
}
const HIDDEN_KINDS = new Set(['csv_upload', 'excel_upload', 'parquet_upload',
  'huggingface',
  'wandb',
  'comet',
]);
/** Kinds whose driver accepts a free-form SQL query. */
const NO_SQL_KINDS = new Set(['http', 'shopify', 'woocommerce', 'hubspot', 'klaviyo', 'holded', 'google_sheets', 's3', 'gcs', 'azure_blob']);

function DatabasePanel({
  workspaceId,
  onDone,
  onCancel,
  onTab,
}: {
  workspaceId: string;
  onDone: (name: string, created?: DataSource) => void;
  onCancel: () => void;
  onTab: (tab: Tab) => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const [kind, setKind] = useState('');
  const [connectionId, setConnectionId] = useState(NEW_CONNECTION);
  const [connName, setConnName] = useState('');
  const [values, setValues] = useState<Record<string, string>>({});
  const [secretId, setSecretId] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const testErrorText = useConnectionTestError();
  const [testResult, setTestResult] = useState<{
    ok: boolean;
    error: string | null;
    error_code?: string | null;
  } | null>(null);
  const [mode, setMode] = useState<'table' | 'query'>('table');
  const [table, setTable] = useState('');
  const [query, setQuery] = useState('');
  const [dsName, setDsName] = useState('');
  const [preview, setPreview] = useState<ConnectionPreview | null>(null);
  const [browsing, setBrowsing] = useState(false);
  const [importValues, setImportValues] = useState<Record<string, string>>({});
  const [databaseFile, setDatabaseFile] = useState<File | null>(null);

  const { catalog, isLoading: kindsLoading, error: kindsError } = useConnectorCatalog(
    NO_SQL_KINDS,
    HIDDEN_KINDS,
  );
  const spec = useMemo(() => catalog?.connectors.find((c) => c.kind === kind), [catalog, kind]);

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
    setImportValues({});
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
        const usesSecret = kindUsesSecret(kind, values);
        if (!sid && newPassword && usesSecret) {
          const secret = await secretsApi.create(workspaceId, {
            name: `${connName.trim()}-credentials`,
            value: newPassword,
            kind: secretKindFor(kind, values),
          });
          createdSecret = secret.id;
          sid = secret.id;
        }
        // SQLite / DuckDB: the server stores the uploaded file and creates the connection itself.
        const created =
          spec && spec.fields.some((f) => f.key === FILE_FIELD) && databaseFile
            ? await connectionsApi.uploadDatabase(workspaceId, databaseFile, connName.trim(), kind)
            : await connectionsApi.create(workspaceId, {
                name: connName.trim(),
                kind,
                config:
                  spec && !spec.legacy_form
                    ? buildSpecConfig(spec, values)
                    : buildConnectionConfig(kind, values),
                secret_id: usesSecret ? sid || undefined : undefined,
              });
        createdConnection = created.id;
        const result = await connectionsApi.test(workspaceId, created.id);
        if (!result.ok) throw new TestFailed(result.error, result.error_code ?? null);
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
        error_code: err instanceof TestFailed ? err.code : null,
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

  const importOptions = buildImportOptions(spec, importValues);
  const previewMut = useMutation({
    mutationFn: () =>
      connectionsApi.preview(workspaceId, activeId as string, {
        ...target,
        limit: 50,
        ...(importOptions ? { options: importOptions } : {}),
      }),
    onSuccess: setPreview,
  });

  const register = useMutation({
    mutationFn: () =>
      connectionsApi.registerAsDataSource(workspaceId, {
        connection_id: activeId as string,
        ...target,
        name: dsName.trim() || undefined,
        snapshot: true,
        ...(importOptions ? { options: importOptions } : {}),
      }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone(created.name, created);
    },
  });

  const existingSources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
  });
  // The server names it "<connection>:<table>" (or ":query") when left blank.
  const finalDsName =
    dsName.trim() ||
    `${selected?.name ?? ''}:${mode === 'table' && table ? table : 'query'}`;
  const dsNameProblem = tested ? nameProblemFor(finalDsName, existingSources.data, t) : null;

  const fileMissing = !!spec && spec.fields.some((f) => f.key === FILE_FIELD) && !databaseFile;
  const missingFields = spec && !spec.legacy_form ? missingSpecFields(spec, values) : [];
  // Google Sheets cannot be tested without its link, and not without a key unless it is shared by link.
  const formReady =
    kind !== 'google_sheets' ||
    (missingRequiredFields(kind, values).length === 0 &&
      !(secretIsRequired(kind, values) && !secretId && !newPassword.trim()));
  const canTest = creating
    ? !!connName.trim() &&
      !!kind &&
      formReady &&
      !fileMissing &&
      missingFields.filter((k) => k !== FILE_FIELD).length === 0
    : !!selected;
  const sqlAllowed = hasCapability(spec, 'sql');
  const collection = isCollectionSpec(spec);
  const describable = hasCapability(spec, 'describe');

  return (
    <div className="space-y-5">
      <section aria-label={t('addData.connector')}>
        <h3 className="field">
          <WithHelp id="data.connector">{t('addData.connector')}</WithHelp>
        </h3>
        {kindsLoading && <p className="text-sm text-ink-500">{t('addData.connectorsLoading')}</p>}
        {kindsError && <p className="error">{errorMessage(kindsError)}</p>}
        {catalog && (
          <ConnectorGallery
            catalog={catalog}
            selected={kind}
            onSelect={(picked) => {
              if (picked.upload_format) {
                onTab(picked.upload_format === 'url' ? 'url' : 'file');
                return;
              }
              // "Bucket" is a pointer to the cloud storage connections: start with S3.
              const c =
                picked.kind === 'file_bucket'
                  ? (catalog.connectors.find((x) => x.kind === 's3') ?? picked)
                  : picked;
              setKind(c.kind);
              setConnectionId(NEW_CONNECTION);
              setValues({});
              setDatabaseFile(null);
              resetPicks();
            }}
          />
        )}
        <p className="mt-2 text-xs text-ink-500">
          <WithHelp id="data.egress">{t('addData.publicOnly')}</WithHelp>
        </p>
      </section>

      {kind && (
        <section aria-label={t('addData.connectionDetailsAria')} className="space-y-3">
          <div>
            <span className="field">
              <WithHelp id="data.connection">{t('addData.connection')}</WithHelp>
            </span>
            <Select
              aria-label={t('addData.connection')}
              value={connectionId}
              onChange={(v) => {
                setConnectionId(v);
                resetPicks();
              }}
              options={[
                { value: NEW_CONNECTION, label: t('addData.newConnection') },
                ...ofKind.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
          </div>
          {creating && (
            <>
              <HelpLabel help="data.adConnectionName" label={<span className="field">{t('addData.connectionName')}</span>} className="block">
                
                <input
                  className="input w-full"
                  value={connName}
                  maxLength={100}
                  onChange={(e) => setConnName(e.target.value)}
                  placeholder={t('addData.connectionNamePlaceholder')}
                />
              </HelpLabel>
              {spec && (
              <ConnectorForm
                wsId={workspaceId}
                spec={spec}
                databaseFile={databaseFile}
                onDatabaseFileChange={setDatabaseFile}
                values={values}
                onValuesChange={setValues}
                secretId={secretId}
                onSecretIdChange={setSecretId}
                newPassword={newPassword}
                onNewPasswordChange={setNewPassword}
              />
              )}
            </>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => test.mutate()} disabled={!canTest || test.isPending}>
              {test.isPending ? t('addData.testing') : t('addData.test')}
            </Button>
            {testResult?.ok && (
              <span className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-4 w-4" aria-hidden />
                {t('addData.testOk')}
              </span>
            )}
            {testResult && !testResult.ok && (
              <span
                role="alert"
                className="inline-flex items-center gap-1.5 text-sm text-red-600 dark:text-red-400"
              >
                <XCircle className="h-4 w-4 shrink-0" aria-hidden />
                {testErrorText(testResult.error_code, testResult.error) || t('addData.testFailed')}
              </span>
            )}
          </div>
        </section>
      )}

      {tested && activeId && isBrowsableKind(kind) && (
        <div>
          <Button onClick={() => setBrowsing(true)}>{t('addData.browse')}</Button>
          <ObjectBrowserDialog
            workspaceId={workspaceId}
            connectionId={activeId}
            kind={kind}
            open={browsing}
            onClose={() => setBrowsing(false)}
            onCreated={(n) => onDone(n)}
          />
        </div>
      )}

      {tested && activeId && (
        <section aria-label={t('addData.importAria')} className="space-y-3">
          {sqlAllowed && (
            <SegmentedControl<'table' | 'query'>
              aria-label={t('addData.importModeAria')}
              value={mode}
              onChange={(m) => {
                setMode(m);
                setPreview(null);
              }}
              options={[
                { value: 'table', label: t('addData.table') },
                { value: 'query', label: t('addData.sqlQuery') },
              ]}
            />
          )}
          {mode === 'table' && describable ? (
            <div>
              {tables.isLoading && <p className="text-sm text-ink-500">{t('addData.tablesLoading')}</p>}
              {tables.error && <p className="error">{errorMessage(tables.error)}</p>}
              {tables.data && activeId && (
                <SchemaBrowser
                  workspaceId={workspaceId}
                  connectionId={activeId}
                  tables={tables.data.tables}
                  collection={collection}
                  selected={table}
                  onPick={(name) => {
                    setTable(name);
                    setPreview(null);
                  }}
                />
              )}
            </div>
          ) : mode === 'table' ? (
            <div>
              <span className="field"><WithHelp id="data.adTable">{t('addData.table')}</WithHelp></span>
              {tables.isLoading && <p className="text-sm text-ink-500">{t('addData.tablesLoading')}</p>}
              {tables.error && <p className="error">{errorMessage(tables.error)}</p>}
              {tables.data && (
                <Select
                  aria-label={t('addData.table')}
                  value={table}
                  onChange={(v) => {
                    setTable(v);
                    setPreview(null);
                  }}
                  options={[
                    {
                      value: '',
                      label:
                        tables.data.tables.length === 0
                          ? t('addData.tablesEmpty')
                          : t('addData.pickTable'),
                    },
                    ...tables.data.tables.map((name) => ({ value: name, label: name })),
                  ]}
                />
              )}
            </div>
          ) : (
            <div>
              <span className="field">
                <WithHelp id="data.sqlQuery">{t('addData.sqlQuery')}</WithHelp>
              </span>
              <textarea
                aria-label={t('addData.sqlQuery')}
                className="input w-full font-mono text-xs"
                rows={4}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPreview(null);
                }}
                placeholder={t('addData.sqlPlaceholder')}
              />
            </div>
          )}

          <ImportOptions spec={spec} values={importValues} onChange={setImportValues} />

          <div>
            <Button
              onClick={() => previewMut.mutate()}
              disabled={!hasTarget || previewMut.isPending}
            >
              {previewMut.isPending ? t('addData.previewLoading') : t('addData.preview')}
            </Button>
          </div>
          <p className="text-xs text-ink-500">{t('addData.previewHint')}</p>
          {previewMut.error && <p className="error">{errorMessage(previewMut.error)}</p>}
          {preview && <PreviewTable preview={preview} />}

          <HelpLabel help="data.adDataSourceName" label={<span className="field">{t('addData.dataSourceName')}</span>} className="block">
            
            <input
              className="input w-full"
              value={dsName}
              onChange={(e) => setDsName(e.target.value)}
              placeholder={
                mode === 'table' && table
                  ? `${selected?.name ?? t('addData.connectionFallback')}:${table}`
                  : t('addData.queryNamePlaceholder')
              }
            />
          </HelpLabel>
          {dsNameProblem && <p className="error">{dsNameProblem}</p>}
          {register.isPending && <p className="text-xs text-ink-500">{t('addData.copying')}</p>}
          {register.error && <p className="error">{errorMessage(register.error)}</p>}
          <p className="text-xs text-ink-500">{t('addData.afterAddHint')}</p>
        </section>
      )}

      <div className="flex items-center justify-end gap-2 pt-2">
        <Button variant="ghost" onClick={onCancel}>
          {t('actions.cancel', { ns: 'common' })}
        </Button>
        <Button
          variant="primary"
          title={
            !tested
              ? t('addData.needTestFirst')
              : !hasTarget
                ? t('addData.needTarget')
                : (dsNameProblem ?? undefined)
          }
          disabled={!tested || !hasTarget || !!dsNameProblem || register.isPending}
          onClick={() => register.mutate()}
        >
          {register.isPending ? t('addData.adding') : t('addData.add')}
        </Button>
      </div>
    </div>
  );
}

function PreviewTable({ preview }: { preview: ConnectionPreview }) {
  const { t } = useTranslation('data');
  const cols = preview.columns.map((c) => c.name);
  const shown = { shown: formatInteger(preview.sample_rows.length) };
  return (
    <div>
      <p className="mb-1 text-xs text-ink-500">
        {preview.row_count != null
          ? t('addData.previewCountTotal', { ...shown, total: formatInteger(preview.row_count) })
          : t('addData.previewCount', shown)}
      </p>
      <div
        className="max-h-56 overflow-auto rounded-lg border border-[#ececef] dark:border-ink-800"
        data-i18n-ignore
      >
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

/**
 * /workspaces/:wsId/projects/:projectId/notebooks/:notebookId — a notebook
 * that runs entirely in the user's browser (JupyterLite + Pyodide).
 *
 * The notebook page lives on its own origin (`notebook_origin`), embedded in a
 * sandboxed iframe, and talks to this page only through the postMessage bridge
 * (`src/notebooks/bridgeClient.ts`). This page owns everything that needs the
 * user's session: fetching and saving the .ipynb, and fetching a dataset for
 * "Add data". The iframe only ever receives notebook JSON and CSV bytes.
 */

import { AccessButton } from '@/components/access/AccessPanel';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Database, Download, Radio, Save } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { dataSourcesApi, notebooksApi } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { DesktopHint } from '@/components/ui/DesktopHint';
import { Button } from '@/components/ui/Button';
import { LiveNotebookSession } from '@/components/collab/LiveNotebookSession';
import { useCollabStatus } from '@/collab/useCollab';
import { LiteLimitsBanner } from '@/components/notebooks/LiteLimitsBanner';
import { NotebookActions } from '@/components/notebooks/NotebookActions';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { formatDateTime } from '@/i18n/format';
import {
  createBridgeClient,
  NotebookBridgeError,
  type BridgeClient,
} from '@/notebooks/bridgeClient';
import { browserCanRunNotebooks, useNotebookRuntime } from '@/notebooks/useNotebookRuntime';
import { useAuthStore } from '@/state/auth';

/** The notebook's name inside the in-browser drive (one notebook per page). */
export const DRIVE_PATH = 'notebook.ipynb';
/**
 * Every push of saved content (first load and "Use saved version") goes to a fresh name:
 * opening a path that is already open only focuses the old tab, and the next
 * export would then save the stale on-screen model over what was just loaded.
 */
const drivePathFor = (push: number) => `notebook-${push}.ipynb`;

type Foreign = 'created' | 'edited' | null;
/** Seconds between automatic saves. */
export const AUTOSAVE_MS = 20_000;
/** After this long without the page announcing itself, say it is slow. */
export const SLOW_LOAD_MS = 90_000;

const contentKey = (id: string) => ['notebooks', 'content', id] as const;

type Phase = 'frame' | 'loading' | 'ready' | 'error';
type SaveState = 'idle' | 'saving' | 'saved' | 'error' | 'conflict';

function dataFileName(name: string): string {
  const stem = name
    .replace(/\.[A-Za-z0-9]+$/, '')
    .normalize('NFKD')
    .replace(/[^A-Za-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 60);
  return `${stem || 'data'}.csv`;
}

function useOnline(): boolean {
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    return () => {
      window.removeEventListener('online', on);
      window.removeEventListener('offline', off);
    };
  }, []);
  return online;
}

export function NotebookEditor() {
  const { t } = useTranslation('workspaces');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const {
    wsId = '',
    projectId = '',
    notebookId = '',
  } = useParams<{ wsId: string; projectId: string; notebookId: string }>();
  const { canEdit } = useProjectAccess(projectId);
  const me = useAuthStore((s) => s.user?.id ?? null);
  const runtime = useNotebookRuntime();
  const online = useOnline();
  const supported = useMemo(browserCanRunNotebooks, []);

  const meta = useQuery({
    queryKey: ['notebooks', 'one', notebookId],
    queryFn: () => notebooksApi.get(notebookId),
    enabled: !!notebookId,
  });
  const content = useQuery({
    queryKey: contentKey(notebookId),
    queryFn: () => notebooksApi.content(notebookId),
    enabled: !!notebookId,
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });

  const [phase, setPhase] = useState<Phase>('frame');
  const [slow, setSlow] = useState(false);
  const [frameKey, setFrameKey] = useState(0);
  const [saveState, setSaveState] = useState<SaveState>('idle');
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [conflictSha, setConflictSha] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [dataOpen, setDataOpen] = useState(false);
  // Live co-editing: while on, the shared document is the source of truth and saves are versions of it.
  const [live, setLive] = useState(false);
  const liveRef = useRef(false);
  liveRef.current = live;
  const collabStatus = useCollabStatus(notebookId, runtime.collab);

  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const clientRef = useRef<BridgeClient | null>(null);
  const frameReady = useRef(false);
  const shaRef = useRef<string | null>(null);
  const lastTextRef = useRef<string | null>(null);
  const busy = useRef(false);
  const pushes = useRef(0);
  const pathRef = useRef(DRIVE_PATH);
  const phaseRef = useRef<Phase>('frame');
  phaseRef.current = phase;

  const origin = runtime.origin;
  const enabled = runtime.lite && supported && !!origin;

  /** Send the saved notebook into the frame (once it is ready and the content is here). */
  const push = useCallback(
    async (data: { content: Record<string, unknown>; sha256: string | null }) => {
      const client = clientRef.current;
      if (!client) return;
      setPhase('loading');
      const path = drivePathFor(++pushes.current);
      try {
        await client.load(path, JSON.stringify(data.content));
        pathRef.current = path;
        shaRef.current = data.sha256;
        // Baseline: what the page hands back right after loading is "unchanged".
        lastTextRef.current = await client.exportNotebook(path).catch(() => null);
        setPhase('ready');
      } catch {
        setPhase('error');
      }
    },
    [],
  );
  const sizeRef = useRef(0);
  const contentRef = useRef(content.data);
  contentRef.current = content.data;

  useEffect(() => {
    if (!enabled || !origin) return;
    const client = createBridgeClient({
      origin,
      frame: () => iframeRef.current?.contentWindow ?? null,
      maxNotebookBytes: runtime.maxNotebookBytes,
      onReady: () => {
        // Only the first announcement of a frame load starts a push: the page
        // is untrusted and could repeat `ready` to wipe the drive again and again.
        if (frameReady.current) return;
        frameReady.current = true;
        if (contentRef.current) void push(contentRef.current);
      },
    });
    clientRef.current = client;
    frameReady.current = false;
    setPhase('frame');
    setSlow(false);
    // The page may have announced itself before this listener existed.
    const poll = window.setInterval(() => {
      if (frameReady.current) return;
      client
        .hello()
        .then(() => {
          if (frameReady.current) return;
          frameReady.current = true;
          if (contentRef.current) void push(contentRef.current);
        })
        .catch(() => undefined);
    }, 3000);
    const slowTimer = window.setTimeout(() => {
      if (phaseRef.current === 'frame') setSlow(true);
    }, SLOW_LOAD_MS);
    return () => {
      window.clearInterval(poll);
      window.clearTimeout(slowTimer);
      client.dispose();
      clientRef.current = null;
    };
  }, [enabled, origin, runtime.maxNotebookBytes, push, frameKey]);

  // The content can arrive after the frame is ready.
  useEffect(() => {
    if (content.data && frameReady.current && phaseRef.current === 'frame') {
      void push(content.data);
    }
  }, [content.data, push]);

  const tooLarge = useCallback(
    (size: number) =>
      t('codes.notebook_too_large', {
        ns: 'errors',
        size_bytes: size,
        max_bytes: runtime.maxNotebookBytes,
      }),
    [runtime.maxNotebookBytes, t],
  );

  /** Save what is on screen. Resolves false when it could not be saved. */
  const save = useCallback(
    async (manual: boolean, overwriteSha?: string | null): Promise<boolean> => {
      const client = clientRef.current;
      if (!canEdit || !client || phaseRef.current !== 'ready' || busy.current || liveRef.current) return true;
      if (saveState === 'conflict' && overwriteSha === undefined) return false;
      busy.current = true;
      try {
        if (manual) setSaveState('saving');
        const text = await client.exportNotebook(pathRef.current);
        if (text === lastTextRef.current && overwriteSha === undefined) {
          if (manual) setSaveState('saved');
          return true;
        }
        sizeRef.current = new Blob([text]).size;
        if (sizeRef.current > runtime.maxNotebookBytes) {
          setSaveState('error');
          setSaveError(tooLarge(sizeRef.current));
          return false;
        }
        const parsed = JSON.parse(text) as Record<string, unknown>;
        const res = await notebooksApi.saveContent(
          notebookId,
          parsed,
          overwriteSha === undefined ? shaRef.current : overwriteSha,
        );
        // A frame reload must start from what was just saved, not the first fetch.
        qc.setQueryData(contentKey(notebookId), {
          notebook_id: notebookId,
          content: parsed,
          sha256: res.sha256,
          last_modified_at: res.last_modified_at,
          created_by: contentRef.current?.created_by ?? meta.data?.created_by ?? '',
          last_modified_by: res.last_modified_by,
        });
        shaRef.current = res.sha256;
        lastTextRef.current = text;
        setSavedAt(res.last_modified_at);
        setSaveError(null);
        setConflictSha(null);
        setSaveState('saved');
        void qc.invalidateQueries({ queryKey: ['notebooks', 'for-project', projectId] });
        return true;
      } catch (err) {
        const apiErr = parseApiError(err);
        if (apiErr.code === 'notebook_version_conflict') {
          const sha = apiErr.params.current_sha256;
          setConflictSha(typeof sha === 'string' ? sha : null);
          setSaveState('conflict');
        } else if (apiErr.status === 413 && !apiErr.code) {
          // The proxy refused the body before the API could answer with a code.
          setSaveState('error');
          setSaveError(tooLarge(sizeRef.current));
        } else if (err instanceof NotebookBridgeError && err.code === 'too_large' && err.sizeBytes) {
          setSaveState('error');
          setSaveError(tooLarge(err.sizeBytes));
        } else {
          setSaveState('error');
          setSaveError(
            err instanceof NotebookBridgeError ? t('notebooks.lite.readFailed') : errorMessage(err),
          );
        }
        return false;
      } finally {
        busy.current = false;
      }
    },
    [canEdit, meta.data?.created_by, notebookId, projectId, qc, runtime.maxNotebookBytes, saveState, t, tooLarge],
  );

  useEffect(() => {
    if (!canEdit || phase !== 'ready') return;
    const timer = window.setInterval(() => void save(false), AUTOSAVE_MS);
    return () => window.clearInterval(timer);
  }, [canEdit, phase, save]);

  const back = async () => {
    const ok = await save(true);
    if (ok) navigate(`/workspaces/${wsId}/projects/${projectId}/notebooks`);
  };

  const download = async () => {
    setActionError(null);
    try {
      const text = await clientRef.current!.exportNotebook(pathRef.current);
      const url = URL.createObjectURL(new Blob([text], { type: 'application/x-ipynb+json' }));
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(meta.data?.name ?? 'notebook').replace(/\.ipynb$/i, '')}.ipynb`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setActionError(t('notebooks.lite.readFailed'));
    }
  };

  const loadSavedVersion = async () => {
    setActionError(null);
    try {
      const fresh = await notebooksApi.content(notebookId);
      qc.setQueryData(contentKey(notebookId), fresh);
      setConflictSha(null);
      setSaveState('idle');
      await push(fresh);
    } catch (err) {
      setActionError(errorMessage(err));
    }
  };

  const reloadFrame = () => {
    setFrameKey((k) => k + 1);
  };

  // Code written by somebody else can read whatever data is added to the notebook.
  const createdBy = content.data?.created_by ?? meta.data?.created_by;
  const editedBy = content.data?.last_modified_by ?? meta.data?.last_modified_by ?? null;
  const foreign: Foreign =
    !createdBy && !editedBy
      ? null
      : createdBy && createdBy !== me
        ? 'created'
        : editedBy && editedBy !== me
          ? 'edited'
          : null;

  const title = meta.data?.name ?? t('notebooks.title');
  const loadError = meta.isError ? meta.error : content.isError ? content.error : null;

  let banner: string | null = null;
  if (!runtime.loading && !runtime.lite) banner = t('notebooks.lite.notEnabled');
  else if (!supported) banner = t('notebooks.lite.unsupported');

  const saveLabel: Record<SaveState, string> = {
    idle: canEdit ? t('notebooks.lite.autosaveOn') : t('notebooks.lite.viewOnlyShort'),
    saving: t('notebooks.lite.saving'),
    saved: savedAt
      ? t('notebooks.lite.savedAt', { when: formatDateTime(savedAt) })
      : t('notebooks.lite.saved'),
    error: t('notebooks.lite.saveFailed'),
    conflict: t('notebooks.lite.conflictShort'),
  };

  return (
    <div className="space-y-3">
      <DesktopHint id="notebook" />
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" icon={ArrowLeft} onClick={() => void back()}>
          {t('notebooks.lite.back')}
        </Button>
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold">{title}</h1>
        <AccessButton wsId={wsId} kind="notebook" resourceId={notebookId} />
        <span
          role="status"
          aria-live="polite"
          className="text-xs text-ink-500 dark:text-ink-400"
        >
          {saveLabel[saveState]}
        </span>
        <Button
          icon={Database}
          onClick={() => setDataOpen(true)}
          disabled={phase !== 'ready'}
        >
          {t('notebooks.lite.addData')}
        </Button>
        <Button icon={Download} onClick={() => void download()} disabled={phase !== 'ready'}>
          {t('notebooks.lite.download')}
        </Button>
        {collabStatus.data?.enabled && (
          <span className="inline-flex items-center gap-1">
            <Button
              icon={Radio}
              variant={live ? 'primary' : 'secondary'}
              aria-pressed={live}
              disabled={phase !== 'ready'}
              onClick={() => setLive((v) => !v)}
            >
              {t('notebooks.collab.toggle')}
            </Button>
            <HelpTip id="workspace.collabLive" />
          </span>
        )}
        {canEdit && !live && (
          <Button
            variant="primary"
            icon={Save}
            onClick={() => void save(true)}
            disabled={phase !== 'ready' || saveState === 'saving'}
          >
            {t('notebooks.lite.save')}
          </Button>
        )}
      </div>

      {live && clientRef.current && phase === 'ready' && (
        <LiveNotebookSession
          notebookId={notebookId}
          client={clientRef.current}
          file={() => pathRef.current}
          autosaveSeconds={collabStatus.data?.limits.autosave_seconds}
        />
      )}
      <p className="text-xs text-ink-500 dark:text-ink-400">
        <WithHelp id="data.notebook">{t('notebooks.lite.privacyNote')}</WithHelp>
      </p>
      {notebookId && <NotebookActions notebookId={notebookId} canEdit={canEdit} showRun={false} />}
      {runtime.lite && <LiteLimitsBanner workspaceId={wsId} sampleMb={Math.round(runtime.sampleMaxBytes / (1024 * 1024))} />}
      {!canEdit && (
        <p role="note" className="text-sm text-ink-600 dark:text-ink-300">
          {t('notebooks.lite.viewOnly')}
        </p>
      )}
      {!online && (
        <p role="alert" className="text-sm text-amber-700 dark:text-amber-400">
          {t('notebooks.lite.offline')}
        </p>
      )}
      {saveState === 'error' && saveError && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {t('notebooks.lite.saveFailed')}: {saveError}
        </p>
      )}
      {actionError && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {actionError}
        </p>
      )}

      {loadError && (
        <RetryErrorCard
          title={t('notebooks.lite.loadFailed')}
          error={loadError}
          onRetry={() => {
            void meta.refetch();
            void content.refetch();
          }}
        />
      )}
      {banner && (
        <div role="alert" className="card text-sm">
          {banner}
        </div>
      )}

      {enabled && origin && !loadError && (
        <div className="relative">
          {phase !== 'ready' && (
            <div
              role="status"
              className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 rounded-lg bg-white/90 p-6 text-center text-sm dark:bg-ink-950/90"
            >
              {phase === 'error' ? (
                <>
                  <p>{t('notebooks.lite.startFailed')}</p>
                  <Button onClick={reloadFrame}>{t('notebooks.lite.retry')}</Button>
                </>
              ) : (
                <>
                  <p className="font-medium">{t('notebooks.lite.loadingTitle')}</p>
                  <p className="text-ink-500 dark:text-ink-400">{t('notebooks.lite.loadingBody')}</p>
                  {slow && (
                    <>
                      <p className="text-ink-500 dark:text-ink-400">{t('notebooks.lite.slow')}</p>
                      <Button onClick={reloadFrame}>{t('notebooks.lite.retry')}</Button>
                    </>
                  )}
                </>
              )}
            </div>
          )}
          <iframe
            key={frameKey}
            ref={iframeRef}
            src={`${origin}/lab/index.html?reset`}
            title={t('notebooks.lite.iframeTitle')}
            className="h-[75vh] w-full rounded-lg border border-ink-200 dark:border-ink-800"
            sandbox="allow-scripts allow-same-origin allow-downloads"
            referrerPolicy="no-referrer"
            allow=""
          />
        </div>
      )}

      <ConflictDialog
        open={saveState === 'conflict'}
        onOverwrite={() => void save(true, conflictSha)}
        onUseSaved={() => void loadSavedVersion()}
        onDownload={() => void download()}
        onClose={() => undefined}
      />
      <AddDataDialog
        open={dataOpen}
        onClose={() => setDataOpen(false)}
        workspaceId={wsId}
        client={clientRef}
        foreign={foreign}
      />
    </div>
  );
}

function ConflictDialog({
  open,
  onOverwrite,
  onUseSaved,
  onDownload,
  onClose,
}: {
  open: boolean;
  onOverwrite: () => void;
  onUseSaved: () => void;
  onDownload: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('notebooks.lite.conflictTitle')}
      size="sm"
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onDownload}>{t('notebooks.lite.download')}</Button>
          <Button onClick={onUseSaved}>{t('notebooks.lite.useSaved')}</Button>
          <Button variant="primary" onClick={onOverwrite}>
            {t('notebooks.lite.keepMine')}
          </Button>
        </div>
      }
    >
      <p className="text-sm">{t('notebooks.lite.conflictBody')}</p>
    </Dialog>
  );
}

function AddDataDialog({
  open,
  onClose,
  workspaceId,
  client,
  foreign,
}: {
  open: boolean;
  onClose: () => void;
  workspaceId: string;
  client: { current: BridgeClient | null };
  /** The notebook was created / last edited by somebody else. */
  foreign: Foreign;
}) {
  const { t } = useTranslation('workspaces');
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open && !!workspaceId,
  });
  const [selected, setSelected] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ file: string; rows: number; truncated: boolean } | null>(null);

  const add = async () => {
    const ds = sources.data?.find((d) => d.id === selected);
    if (!ds || !client.current) return;
    setConfirming(false);
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const sample = await notebooksApi.dataSample(ds.id);
      const file = dataFileName(ds.name);
      await client.current.addFile(file, sample.bytes);
      setDone({ file, rows: sample.rows, truncated: sample.truncated });
    } catch (err) {
      setError(
        err instanceof NotebookBridgeError
          ? err.code === 'kernel_unavailable'
            ? t('notebooks.lite.addDataNoKernel')
            : t('notebooks.lite.addDataFailed')
          : errorMessage(err),
      );
    } finally {
      setBusy(false);
    }
  };

  const close = () => {
    setConfirming(false);
    onClose();
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title={t('notebooks.lite.addData')}
      size="sm"
      footer={
        confirming ? (
          <div className="flex justify-end gap-2">
            <Button onClick={() => setConfirming(false)}>{t('notebooks.lite.goBack')}</Button>
            <Button variant="primary" onClick={() => void add()}>
              {t('notebooks.lite.addAnyway')}
            </Button>
          </div>
        ) : (
          <div className="flex justify-end gap-2">
            <Button onClick={close}>{t('notebooks.lite.close')}</Button>
            <Button
              variant="primary"
              disabled={!selected || busy}
              onClick={() => (foreign ? setConfirming(true) : void add())}
            >
              {busy ? t('notebooks.lite.adding') : t('notebooks.lite.add')}
            </Button>
          </div>
        )
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('notebooks.lite.addDataBody')}</p>
        {confirming && foreign && (
          <p
            role="alert"
            className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200"
          >
            {foreign === 'created'
              ? t('notebooks.lite.foreignCreated')
              : t('notebooks.lite.foreignEdited')}
          </p>
        )}
        {sources.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(sources.error)}
          </p>
        )}
        {sources.data && sources.data.length === 0 && (
          <p className="text-sm">{t('notebooks.lite.noDatasets')}</p>
        )}
        <HelpLabel help="data.nbDataset" label={<span className="muted small">{t('notebooks.lite.dataset')}</span>} className="field">
          
          <select
            className="input w-full"
            value={selected}
            onChange={(e) => {
              setSelected(e.target.value);
              setConfirming(false);
              setDone(null);
            }}
          >
            <option value="">{t('notebooks.lite.pickDataset')}</option>
            {(sources.data ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </HelpLabel>
        {error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {error}
          </p>
        )}
        {done && (
          <div role="status" className="space-y-1 text-sm">
            <p>
              {done.truncated
                ? t('notebooks.lite.addedTruncated', { file: done.file, rows: done.rows })
                : t('notebooks.lite.added', { file: done.file, rows: done.rows })}
            </p>
            <code className="block rounded bg-ink-100 px-2 py-1 text-xs dark:bg-ink-800">
              {`pd.read_csv("${done.file}")`}
            </code>
          </div>
        )}
      </div>
    </Dialog>
  );
}

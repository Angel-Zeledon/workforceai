/**
 * File browser of a run: folders one level at a time with a breadcrumb, size,
 * download and delete, and a preview pane by file kind (image, CSV table, JSON
 * tree, text, sandboxed HTML, confusion matrix; anything else is a download).
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRight, Download, Eye, File as FileIcon, Folder, Rocket, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingBoardsApi } from '@/api/trackingBoards';
import { trackingV2Api, type TrackingArtifactEntry, type TrackingPreview } from '@/api/tracking';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { TableViewer } from '@/components/tracking/TableViewer';
import { ConfusionMatrixGrid } from '@/components/tracking/ConfusionMatrixGrid';
import { JsonTree } from '@/components/tracking/JsonTree';
import { saveBlob } from '@/components/tracking/saveBlob';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatBytes } from '@/i18n/format';

const PICKLE = /\.(pkl|pickle|joblib|sav)$/i;

export interface ArtifactBrowserProps {
  runId: string;
  canEdit: boolean;
  /** ONNX registration is switched off on this server. */
  onnxOff?: boolean;
  /** Called with the path of an `.onnx` file when the user asks to register it. */
  onRegisterOnnx?: (path: string) => void;
}

export function ArtifactBrowser({ runId, canEdit, onnxOff = false, onRegisterOnnx }: ArtifactBrowserProps) {
  const { t } = useTranslation('tracking');
  const { t: tr } = useTranslation('runs');
  const qc = useQueryClient();
  const [path, setPath] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<TrackingArtifactEntry | null>(null);

  const list = useQuery({
    queryKey: ['tracking-artifacts', runId, path],
    queryFn: () => trackingV2Api.artifacts(runId, path),
  });
  const entries = [...(list.data?.entries ?? [])].sort(
    (a, b) => Number(b.is_dir) - Number(a.is_dir) || a.name.localeCompare(b.name),
  );

  const hasMlmodel = entries.some((e) => !e.is_dir && e.name === 'MLmodel');

  const del = useMutation({
    mutationFn: (e: TrackingArtifactEntry) => trackingV2Api.deleteFile(runId, e.path),
    onSuccess: (_d, e) => {
      if (selected === e.path) setSelected(null);
      setToDelete(null);
      void qc.invalidateQueries({ queryKey: ['tracking-artifacts', runId] });
      void qc.invalidateQueries({ queryKey: ['tracking-run', runId] });
    },
  });

  const download = async (e: TrackingArtifactEntry) => {
    setFailed(null);
    try {
      const link = await trackingV2Api.filesUrl(runId, e.path).catch(() => null);
      if (link?.direct) {
        const a = document.createElement('a');
        a.href = link.url;
        a.download = e.name;
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        a.remove();
      } else {
        saveBlob(await trackingV2Api.fileBlob(runId, e.path), e.path);
      }
    } catch (err) {
      setFailed(errorMessage(err));
    }
  };

  const segments = path ? path.split('/') : [];
  const go = (p: string) => {
    setPath(p);
    setSelected(null);
  };

  if (list.isError)
    return (
      <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
        {errorMessage(list.error)}
      </p>
    );

  return (
    <div className="space-y-3">
      <nav aria-label={t('artifacts.breadcrumb')} className="flex flex-wrap items-center gap-1 text-sm">
        <span className="inline-flex items-center gap-1">
          <button
            type="button"
            onClick={() => go('')}
            className="font-medium text-accent-600 hover:underline dark:text-accent-400"
          >
            {t('artifacts.root')}
          </button>
          <HelpTip id="runs.trackingArtifacts" />
        </span>
        {segments.map((seg, i) => {
          const to = segments.slice(0, i + 1).join('/');
          const last = i === segments.length - 1;
          return (
            <span key={to} className="inline-flex items-center gap-1">
              <ChevronRight className="h-3.5 w-3.5 text-ink-400" aria-hidden />
              {last ? (
                <span aria-current="page">{seg}</span>
              ) : (
                <button type="button" onClick={() => go(to)} className="text-accent-600 hover:underline dark:text-accent-400">
                  {seg}
                </button>
              )}
            </span>
          );
        })}
      </nav>
      {failed && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {failed}
        </p>
      )}
      {hasMlmodel && canEdit && <ServeModelBox runId={runId} path={path} />}
      {list.isLoading ? (
        <p className="text-sm text-ink-500">{tr('tracking.loading')}</p>
      ) : entries.length === 0 ? (
        <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
          <p className="text-sm font-semibold">{tr('tracking.noFilesTitle')}</p>
          <p className="mt-1 text-sm text-ink-500">{tr('tracking.noFilesBody')}</p>
        </div>
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{tr('tracking.file')}</th>
                <th className="px-4 py-2 text-right font-medium">{tr('tracking.size')}</th>
                <th className="px-4 py-2" />
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr
                  key={e.path}
                  className={`border-b border-ink-100 last:border-0 dark:border-ink-800 ${
                    selected === e.path ? 'bg-accent-50 dark:bg-accent-500/10' : ''
                  }`}
                >
                  <td className="break-all px-4 py-2 font-mono text-xs">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1.5 text-left hover:underline"
                      onClick={() => (e.is_dir ? go(e.path) : setSelected(e.path))}
                      aria-label={e.is_dir ? t('artifacts.openFolder', { name: e.name }) : undefined}
                    >
                      {e.is_dir ? (
                        <Folder className="h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                      ) : (
                        <FileIcon className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                      )}
                      {e.name}
                    </button>
                    {!e.is_dir && PICKLE.test(e.name) && (
                      <span className="ml-2 font-sans text-ink-500">{tr('tracking.pickleNote')}</span>
                    )}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">{e.is_dir ? '' : formatBytes(e.size_bytes ?? 0)}</td>
                  <td className="px-4 py-2 text-right">
                    {!e.is_dir && (
                      <span className="inline-flex flex-wrap justify-end gap-2">
                        {canEdit && onRegisterOnnx && /\.onnx$/i.test(e.name) && (
                          <Button
                            icon={Rocket}
                            disabled={onnxOff}
                            title={onnxOff ? tr('tracking.onnxDisabled') : undefined}
                            onClick={() => onRegisterOnnx(e.path)}
                          >
                            {tr('tracking.registerModel')}
                          </Button>
                        )}
                        {canEdit && onRegisterOnnx && onnxOff && /\.onnx$/i.test(e.name) && (
                          <span className="self-center text-xs text-ink-500">{tr('tracking.onnxDisabled')}</span>
                        )}
                        <Button icon={Eye} onClick={() => setSelected(e.path)}>
                          {t('artifacts.previewShort')}
                        </Button>
                        <Button
                          icon={Download}
                          onClick={() => void download(e)}
                          aria-label={tr('tracking.downloadFile', { name: e.path })}
                        >
                          {tr('tracking.download')}
                        </Button>
                        {canEdit && (
                          <Button
                            icon={Trash2}
                            onClick={() => setToDelete(e)}
                            aria-label={t('artifacts.deleteFile', { name: e.path })}
                          >
                            {t('artifacts.delete')}
                          </Button>
                        )}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {selected && (
        <PreviewPane
          key={selected}
          runId={runId}
          path={selected}
          onDownload={() => {
            const e = entries.find((x) => x.path === selected);
            if (e) void download(e);
          }}
        />
      )}
      <ConfirmDialog
        open={!!toDelete}
        title={t('artifacts.deleteTitle')}
        body={t('artifacts.deleteBody', { name: toDelete?.path ?? '' })}
        confirmLabel={t('artifacts.delete')}
        pending={del.isPending}
        error={del.isError ? errorMessage(del.error) : undefined}
        onConfirm={() => toDelete && del.mutate(toDelete)}
        onClose={() => {
          setToDelete(null);
          del.reset();
        }}
      />
    </div>
  );
}

export function PreviewPane({ runId, path, onDownload }: { runId: string; path: string; onDownload: () => void }) {
  const { t } = useTranslation('tracking');
  const q = useQuery({
    queryKey: ['tracking-preview', runId, path],
    queryFn: () => trackingV2Api.preview(runId, path),
    retry: false,
  });
  return (
    <section className="card space-y-2" aria-label={t('artifacts.previewOf', { name: path })}>
      <h3 className="break-all text-sm font-semibold">
        <WithHelp id="runs.trackingPreview">{path}</WithHelp>
      </h3>
      {q.isLoading && <p className="text-sm text-ink-500">{t('artifacts.loadingPreview')}</p>}
      {q.isError && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(q.error)}
        </p>
      )}
      {q.data && <PreviewBody runId={runId} path={path} p={q.data} onDownload={onDownload} />}
    </section>
  );
}

function PreviewBody({
  runId,
  path,
  p,
  onDownload,
}: {
  runId: string;
  path: string;
  p: TrackingPreview;
  onDownload: () => void;
}) {
  const { t } = useTranslation('tracking');
  const [percent, setPercent] = useState(false);
  const truncated = 'truncated' in p && p.truncated ? <p className="text-xs text-ink-500">{t('artifacts.truncated')}</p> : null;
  switch (p.kind) {
    case 'image':
      return <ImagePreview runId={runId} path={path} />;
    case 'audio':
      return <AudioPreview runId={runId} path={path} />;
    case 'table':
      return <TableViewer runId={runId} path={path} />;
    case 'csv':
      if (p.queryable) return <TableViewer runId={runId} path={path} />;
      return (
        <>
          <div className="max-h-96 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900">
                <tr>
                  {p.columns.map((c, i) => (
                    <th key={i} className="whitespace-nowrap px-3 py-1.5 text-left font-medium">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {p.rows.map((r, i) => (
                  <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                    {r.map((c, j) => (
                      <td key={j} className="whitespace-nowrap px-3 py-1 font-mono">
                        {c}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {truncated}
        </>
      );
    case 'json':
      return (
        <>
          <JsonTree data={p.data} />
          {truncated}
        </>
      );
    case 'text':
      return (
        <>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-ink-50 p-3 font-mono text-xs dark:bg-ink-900" data-i18n-ignore>
            {p.text}
          </pre>
          {truncated}
        </>
      );
    case 'html':
      return (
        <>
          {/* No scripts, no same-origin, no navigation: the file is shown, never run. */}
          <iframe
            title={t('artifacts.htmlFrame', { name: path })}
            sandbox=""
            srcDoc={p.text ?? p.html ?? ''}
            className="h-96 w-full rounded-lg border border-ink-200 bg-white dark:border-ink-800"
          />
          <p className="text-xs text-ink-500">{t('artifacts.htmlNote')}</p>
          {truncated}
        </>
      );
    case 'confusion_matrix':
      return (
        <div className="space-y-2">
          <label className="inline-flex items-center gap-2 text-xs">
            <input type="checkbox" checked={percent} onChange={(e) => setPercent(e.target.checked)} />
            {t('confusion.showPercent')}
          </label>
          <ConfusionMatrixGrid labels={p.labels} matrix={p.matrix} percent={percent} />
        </div>
      );
    default:
      return (
        <div className="flex flex-wrap items-center gap-3 text-sm text-ink-600 dark:text-ink-300">
          <span>{t('artifacts.binary')}</span>
          <Button icon={Download} onClick={onDownload}>
            {t('artifacts.download')}
          </Button>
        </div>
      );
  }
}

function AudioPreview({ runId, path }: { runId: string; path: string }) {
  const { t } = useTranslation('tracking');
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let alive = true;
    trackingV2Api
      .rawBlob(runId, path)
      .then((b) => {
        if (!alive) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch((e) => alive && setErr(errorMessage(e)));
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [runId, path]);
  if (err)
    return (
      <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
        {err}
      </p>
    );
  if (!src) return <p className="text-sm text-ink-500">{t('artifacts.loadingPreview')}</p>;
  // eslint-disable-next-line jsx-a11y/media-has-caption -- logged audio has no captions to offer
  return <audio controls src={src} aria-label={path} className="w-full" />;
}

function ImagePreview({ runId, path }: { runId: string; path: string }) {
  const { t } = useTranslation('tracking');
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let alive = true;
    trackingV2Api
      .rawBlob(runId, path)
      .then((b) => {
        if (!alive) return;
        url = URL.createObjectURL(b);
        setSrc(url);
      })
      .catch((e) => alive && setErr(errorMessage(e)));
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [runId, path]);
  if (err)
    return (
      <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
        {err}
      </p>
    );
  if (!src) return <p className="text-sm text-ink-500">{t('artifacts.loadingPreview')}</p>;
  return <img src={src} alt={path} className="max-h-96 max-w-full rounded-lg border border-ink-200 dark:border-ink-800" />;
}

/** A folder with an `MLmodel` file is a model in the open MLflow format: package it so it can be served. */
function ServeModelBox({ runId, path }: { runId: string; path: string }) {
  const { t } = useTranslation('boards');
  const [name, setName] = useState('');
  const m = useMutation({
    mutationFn: () => trackingBoardsApi.packageModel(runId, { name: name.trim(), path: path || 'model' }),
  });
  return (
    <section className="card space-y-2" aria-label={t('serve.title')}>
      <h3 className="text-sm font-semibold">
        <WithHelp id="workspace.trkServeMlmodel">{t('serve.title')}</WithHelp>
      </h3>
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('serve.body')}</p>
      {m.isSuccess ? (
        <p className="text-sm">
          {t('serve.done', { name: m.data.name, flavor: m.data.flavor })}{' '}
          <Link className="text-accent-600 hover:underline dark:text-accent-400" to={`/workspaces/${m.data.workspace_id}/model-packages/${m.data.id}`}>
            {t('serve.open')}
          </Link>
        </p>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <label className="field">
            <span className="muted small">{t('serve.name')}</span>
            <input className="input" value={name} maxLength={128} onChange={(e) => setName(e.target.value)} />
          </label>
          <Button variant="primary" icon={Rocket} disabled={!name.trim() || m.isPending} onClick={() => m.mutate()}>
            {m.isPending ? t('serve.working') : t('serve.action')}
          </Button>
        </div>
      )}
      {m.isError && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(m.error)}
        </p>
      )}
    </section>
  );
}

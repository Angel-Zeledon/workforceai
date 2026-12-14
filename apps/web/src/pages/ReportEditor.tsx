/**
 * /workspaces/:wsId/reports/:reportId: a report is a list of blocks (text,
 * metric chart, table, params diff, scatter, parallel coordinates) drawn live
 * from the current data of the runs they name. Saving writes a new version;
 * older versions open read-only and can be restored. Viewers only read.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import {
  AlignLeft,
  BarChart3,
  Download,
  GitCompareArrows,
  History,
  LineChart,
  Save,
  ScatterChart,
  Table2,
  Undo2,
  type LucideIcon,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import {
  MAX_REPORT_BLOCKS,
  REPORT_BLOCK_TYPES,
  trackingReportsApi,
  type Report,
  type ReportBlock,
  type ReportBlockType,
  type ReportVersion,
} from '@/api/trackingReports';
import { Dialog } from '@/components/Dialog';
import { BlockEditor } from '@/components/tracking/reports/BlockEditor';
import { ReportBlockView } from '@/components/tracking/reports/ReportBlockView';
import { moveItem, newBlock, slugify } from '@/components/tracking/reports/blockUtils';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';

interface Item {
  key: number;
  block: ReportBlock;
}

const TYPE_ICON: Record<ReportBlockType, LucideIcon> = {
  markdown: AlignLeft,
  chart: LineChart,
  table: Table2,
  params_diff: GitCompareArrows,
  scatter: ScatterChart,
  parallel: BarChart3,
};

export function ReportEditor() {
  const { t } = useTranslation('reports');
  const { wsId = '', reportId = '' } = useParams<{ wsId: string; reportId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const keySeq = useRef(0);
  const loadedFor = useRef('');
  const withKey = (block: ReportBlock): Item => ({ key: ++keySeq.current, block });

  const report = useQuery({ queryKey: ['tracking-report', reportId], queryFn: () => trackingReportsApi.getReport(reportId) });
  const [title, setTitle] = useState('');
  const [items, setItems] = useState<Item[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState('');
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [viewing, setViewing] = useState<ReportVersion | null>(null);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  useEffect(() => {
    const r = report.data;
    if (!r) return;
    const k = `${r.id}:${r.current_version}`;
    if (loadedFor.current === k) return;
    loadedFor.current = k;
    setTitle(r.title);
    setItems((r.content?.blocks ?? []).map(withKey));
    setDirty(false);
    // withKey only bumps a counter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [report.data]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const versions = useQuery({
    queryKey: ['tracking-report-versions', reportId],
    queryFn: () => trackingReportsApi.reportVersions(reportId),
    enabled: versionsOpen,
  });

  const afterSave = (saved: Report, content: { blocks: ReportBlock[] }) => {
    loadedFor.current = `${saved.id}:${saved.current_version}`;
    qc.setQueryData(['tracking-report', reportId], { ...saved, content: saved.content ?? content });
    void qc.invalidateQueries({ queryKey: ['tracking-reports', wsId] });
    void qc.invalidateQueries({ queryKey: ['tracking-report-versions', reportId] });
  };

  const save = useMutation({
    mutationFn: (v: { title: string; blocks: ReportBlock[]; note: string }) =>
      trackingReportsApi.saveReport(reportId, { title: v.title, content: { blocks: v.blocks }, ...(v.note.trim() ? { note: v.note.trim() } : {}) }),
    onSuccess: (saved, v) => {
      afterSave(saved, { blocks: v.blocks });
      if (viewing) {
        // A restore: the editor now shows the restored content.
        setTitle(v.title);
        setItems(v.blocks.map(withKey));
      }
      setDirty(false);
      setSaving(false);
      setNote('');
      setViewing(null);
      setMessage({ kind: 'ok', text: t('editor.saved', { version: saved.current_version }) });
    },
    onError: (e) => setMessage({ kind: 'error', text: errorMessage(e) }),
  });

  const openVersion = useMutation({
    mutationFn: (n: number) => trackingReportsApi.reportVersion(reportId, n),
    onSuccess: (v) => {
      setViewing(v);
      setVersionsOpen(false);
    },
    onError: (e) => setMessage({ kind: 'error', text: errorMessage(e) }),
  });

  const exportReport = useMutation({
    mutationFn: (format: 'html' | 'pdf') =>
      trackingReportsApi.downloadReport(reportId, format, slugify(report.data?.title ?? 'report'), viewing?.version),
    onError: (e) => setMessage({ kind: 'error', text: errorMessage(e) }),
  });

  if (report.isLoading) return <p className="py-6 text-sm text-ink-500">{t('states.loading')}</p>;
  if (report.isError || !report.data) return <RetryErrorCard error={report.error} onRetry={() => void report.refetch()} />;

  const canEdit = canWrite && !viewing;
  const shown: Item[] = viewing ? viewing.content.blocks.map((block, i) => ({ key: -1 - i, block })) : items;
  const edit = (fn: (xs: Item[]) => Item[]) => {
    setItems(fn);
    setDirty(true);
  };
  const add = (type: ReportBlockType) => edit((xs) => (xs.length >= MAX_REPORT_BLOCKS ? xs : [...xs, withKey(newBlock(type))]));
  const restore = () => {
    if (!viewing) return;
    save.mutate({
      title: viewing.title,
      blocks: viewing.content.blocks,
      note: t('versions.restoredNote', { version: viewing.version }),
    });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={viewing ? viewing.title : title || report.data.title}
        meta={
          <span className="inline-flex flex-wrap items-center gap-x-3">
            <Link to={`/workspaces/${wsId}/reports`} className="text-accent-600 hover:underline dark:text-accent-400">
              {t('list.title')}
            </Link>
            <span>{t('editor.version', { version: viewing ? viewing.version : report.data.current_version })}</span>
            {!canWrite && <span className="pill-neutral">{t('editor.readOnly')}</span>}
            {dirty && <span className="pill-accent">{t('editor.unsaved')}</span>}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canEdit && (
              <button type="button" className="btn-primary inline-flex items-center gap-1.5" disabled={!dirty} onClick={() => setSaving(true)}>
                <Save className="h-4 w-4" aria-hidden />
                {t('editor.save')}
              </button>
            )}
            <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setVersionsOpen(true)}>
              <History className="h-4 w-4" aria-hidden />
              {t('versions.open')}
            </button>
            {(['html', 'pdf'] as const).map((f) => (
              <button
                key={f}
                type="button"
                className="btn-secondary inline-flex items-center gap-1.5"
                disabled={(dirty && !viewing) || exportReport.isPending}
                title={dirty && !viewing ? t('editor.saveFirst') : undefined}
                onClick={() => exportReport.mutate(f)}
              >
                <Download className="h-4 w-4" aria-hidden />
                {t(`editor.export_${f}`)}
              </button>
            ))}
          </div>
        }
      />

      {message && (
        <p role={message.kind === 'error' ? 'alert' : 'status'} className={`text-sm ${message.kind === 'error' ? 'text-danger-600' : 'text-success-700 dark:text-success-400'}`}>
          {message.text}
        </p>
      )}

      {viewing && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent-200 bg-accent-50 px-4 py-3 text-sm dark:border-accent-500/30 dark:bg-accent-500/10">
          <span>{t('versions.viewing', { version: viewing.version, date: formatDateTime(viewing.created_at) })}</span>
          <span className="flex gap-2">
            {canWrite && (
              <button type="button" className="btn-primary inline-flex items-center gap-1.5" disabled={save.isPending} onClick={restore}>
                <Undo2 className="h-4 w-4" aria-hidden />
                {t('versions.restore')}
              </button>
            )}
            <button type="button" className="btn-secondary" onClick={() => setViewing(null)}>
              {t('versions.backToCurrent')}
            </button>
          </span>
        </div>
      )}

      {canEdit && (
        <HelpLabel help="data.repTitle" label={t('editor.title')} className="block max-w-xl text-xs text-ink-500">
          
          <input
            className="input mt-1 w-full text-base"
            value={title}
            maxLength={200}
            onChange={(e) => {
              setTitle(e.target.value);
              setDirty(true);
            }}
          />
        </HelpLabel>
      )}

      {shown.length === 0 && <p className="text-sm text-ink-500">{canWrite ? t('editor.empty') : t('editor.emptyReadOnly')}</p>}

      <div className="space-y-4">
        {shown.map((it, i) =>
          canEdit ? (
            <BlockEditor
              key={it.key}
              block={it.block}
              index={i}
              count={shown.length}
              wsId={wsId}
              projectId={report.data.project_id}
              readOnly={false}
              onChange={(b) => {
                setItems((xs) => xs.map((x) => (x.key === it.key ? { ...x, block: b } : x)));
                setDirty(true);
              }}
              onMove={(to) => edit((xs) => moveItem(xs, i, to))}
              onRemove={() => edit((xs) => xs.filter((x) => x.key !== it.key))}
            />
          ) : (
            <section key={it.key} aria-label={`${t('blocks.block')} ${i + 1}: ${t(`blocks.types.${it.block.type}`)}`} className="card">
              <ReportBlockView block={it.block} />
            </section>
          ),
        )}
      </div>

      {canEdit && (
        <div className="space-y-2">
          <h2 className="flex items-center gap-1 text-sm font-semibold">
            {t('editor.addBlock')}
            <HelpTip id="workspace.trkReportBlocks" />
          </h2>
          <div className="flex flex-wrap gap-2">
            {REPORT_BLOCK_TYPES.map((type) => {
              const Icon = TYPE_ICON[type];
              return (
                <button
                  key={type}
                  type="button"
                  className="btn-secondary inline-flex items-center gap-1.5"
                  disabled={items.length >= MAX_REPORT_BLOCKS}
                  onClick={() => add(type)}
                >
                  <Icon className="h-4 w-4" aria-hidden />
                  {t(`blocks.types.${type}`)}
                </button>
              );
            })}
          </div>
        </div>
      )}

      <Dialog
        open={saving}
        onClose={() => setSaving(false)}
        size="sm"
        title={t('editor.saveTitle')}
        footer={
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setSaving(false)}>
              {t('actions.cancel')}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={save.isPending}
              onClick={() => save.mutate({ title: title.trim() || report.data!.title, blocks: items.map((i) => i.block), note })}
            >
              {t('editor.saveVersion')}
            </button>
          </div>
        }
      >
        <HelpLabel help="data.repNote" label={t('editor.note')} className="block text-sm">
          
          <textarea className="input mt-1 w-full" rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </HelpLabel>
        <p className="mt-2 text-xs text-ink-500">{t('editor.noteHint')}</p>
        {save.isError && (
          <p role="alert" className="mt-2 text-sm text-danger-600">
            {errorMessage(save.error)}
          </p>
        )}
      </Dialog>

      <Dialog open={versionsOpen} onClose={() => setVersionsOpen(false)} size="md" title={t('versions.title')} description={t('versions.description')}>
        {versions.isLoading ? (
          <p className="text-sm text-ink-500">{t('states.loading')}</p>
        ) : versions.isError ? (
          <p role="alert" className="text-sm text-danger-600">
            {errorMessage(versions.error)}
          </p>
        ) : (
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {(versions.data ?? [])
              .slice()
              .sort((a, b) => b.version - a.version)
              .map((v) => (
                <li key={v.version} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span className="min-w-0">
                    <span className="font-medium">{t('editor.version', { version: v.version })}</span>
                    <span className="ml-2 text-xs text-ink-500">{formatDateTime(v.created_at)}</span>
                    {v.note && <span className="block truncate text-xs text-ink-600 dark:text-ink-300">{v.note}</span>}
                  </span>
                  <button
                    type="button"
                    className="btn-secondary"
                    aria-label={t('versions.viewVersion', { version: v.version })}
                    disabled={openVersion.isPending}
                    onClick={() => openVersion.mutate(v.version)}
                  >
                    {t('versions.view')}
                  </button>
                </li>
              ))}
          </ul>
        )}
      </Dialog>
    </div>
  );
}

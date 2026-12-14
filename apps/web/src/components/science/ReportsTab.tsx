/** Reports tab: list, create, edit blocks (heading, text, equation, run result), reorder and export. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, FileText, Plus, Trash2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { scienceApi, type ExportFormat, type Report, type ReportBlock, type ScienceCatalog, type ScienceLimits } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';
import { LatexMath, TextPreview } from './LatexMath';
import { langOf, loc } from './localized';
import { downloadBlob } from './snippets';
import { INPUT } from './styles';

const FORMATS: ExportFormat[] = ['md', 'tex', 'html'];

interface BlockEditorProps {
  wsId: string;
  block: ReportBlock;
  index: number;
  count: number;
  runs: Array<{ value: string; label: string }>;
  disabled: boolean;
  onChange: (b: ReportBlock) => void;
  onMove: (dir: -1 | 1) => void;
  onRemove: () => void;
}

function BlockEditor({ wsId, block, index, count, runs, disabled, onChange, onMove, onRemove }: BlockEditorProps) {
  const { t } = useTranslation('science');
  const n = index + 1;
  return (
    <li className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800" data-testid="report-block">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">{t(`reports.blockTypes.${block.type}`)}</span>
        {!disabled ? (
          <div className="flex items-center gap-1">
            <Button variant="ghost" icon={ArrowUp} disabled={index === 0} aria-label={t('reports.moveUp', { n })} onClick={() => onMove(-1)} />
            <Button variant="ghost" icon={ArrowDown} disabled={index === count - 1} aria-label={t('reports.moveDown', { n })} onClick={() => onMove(1)} />
            <Button variant="ghost" icon={Trash2} aria-label={t('reports.removeBlock', { n })} onClick={onRemove} />
          </div>
        ) : null}
      </div>
      {block.type === 'heading' ? (
        <input aria-label={t('reports.headingText', { n })} className={INPUT} disabled={disabled} value={block.text} onChange={(e) => onChange({ ...block, text: e.target.value })} />
      ) : null}
      {block.type === 'text' ? (
        <>
          <textarea aria-label={t('reports.textBody', { n })} rows={4} className={INPUT} disabled={disabled} value={block.text} placeholder={t('reports.textHint')} onChange={(e) => onChange({ ...block, text: e.target.value })} />
          {block.text.includes('$') ? <TextPreview wsId={wsId} text={block.text} /> : null}
        </>
      ) : null}
      {block.type === 'equation' ? (
        <>
          <input aria-label={t('reports.latex', { n })} className={`${INPUT} font-mono`} disabled={disabled} value={block.latex} placeholder="\frac{a}{b} = c" onChange={(e) => onChange({ ...block, latex: e.target.value })} />
          <div className="min-h-6 py-1" aria-label={t('reports.preview')}>
            <LatexMath wsId={wsId} latex={block.latex} />
          </div>
        </>
      ) : null}
      {block.type === 'run' ? (
        <Select
          aria-label={t('reports.pickRun', { n })}
          disabled={disabled}
          value={block.run_id}
          onChange={(v) => onChange({ type: 'run', run_id: v })}
          options={[{ value: '', label: t('reports.chooseRun') }, ...(runs.some((r) => r.value === block.run_id) || !block.run_id ? runs : [{ value: block.run_id, label: block.run_id }, ...runs])]}
        />
      ) : null}
    </li>
  );
}

interface EditorProps {
  wsId: string;
  id: string;
  catalog: ScienceCatalog;
  canWrite: boolean;
  onGone: () => void;
}

function Editor({ wsId, id, catalog, canWrite, onGone }: EditorProps) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['science-report', wsId, id], queryFn: () => scienceApi.getReport(wsId, id) });
  const runs = useQuery({ queryKey: ['science-runs', wsId, '', 'picker'], queryFn: () => scienceApi.runs(wsId, { limit: 100 }) });
  const [name, setName] = useState('');
  const [blocks, setBlocks] = useState<ReportBlock[]>([]);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    if (q.data) {
      setName(q.data.name);
      setBlocks(q.data.blocks);
      setDirty(false);
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => scienceApi.updateReport(wsId, id, { name: name.trim(), blocks }),
    onSuccess: (r: Report) => {
      qc.setQueryData(['science-report', wsId, id], r);
      void qc.invalidateQueries({ queryKey: ['science-reports', wsId] });
      setDirty(false);
    },
  });
  const remove = useMutation({
    mutationFn: () => scienceApi.removeReport(wsId, id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['science-reports', wsId] });
      void qc.invalidateQueries({ queryKey: ['science-limits', wsId] });
      onGone();
    },
  });
  const exporter = useMutation({
    mutationFn: async (f: ExportFormat) => {
      const { blob, filename } = await scienceApi.exportReport(wsId, id, f);
      downloadBlob(blob, filename);
    },
  });
  const runOptions = (runs.data?.items ?? []).map((r) => ({
    value: r.id,
    label: `${r.name || loc(catalog.tools.find((x) => x.id === r.tool)?.title, lang) || r.tool} · ${formatDateTime(r.created_at)}`,
  }));

  if (q.isError) return <RetryErrorCard error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('loading')}</p>;
  const edit = (next: ReportBlock[]) => {
    setBlocks(next);
    setDirty(true);
  };
  const add = (b: ReportBlock) => edit([...blocks, b]);
  const failure = save.error ?? remove.error ?? exporter.error;
  const ro = !canWrite;

  return (
    <section className="card space-y-4" aria-label={t('reports.editor')} data-testid="report-editor">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[14rem] flex-1">
          <label className="mb-1 block text-[13px] font-semibold" htmlFor="rep-name">
            {t('reports.name')}
          </label>
          <input
            id="rep-name"
            className={INPUT}
            disabled={ro}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setDirty(true);
            }}
          />
        </div>
        {canWrite ? (
          <>
            <Button variant="primary" disabled={!dirty || !name.trim() || save.isPending} onClick={() => save.mutate()}>
              {t('reports.save')}
            </Button>
            <Button className="text-danger-600 dark:text-danger-400" disabled={remove.isPending} onClick={() => remove.mutate()}>
              {t('reports.delete')}
            </Button>
          </>
        ) : null}
      </div>

      <ol className="space-y-3">
        {blocks.map((b, i) => (
          <BlockEditor
            key={i}
            wsId={wsId}
            block={b}
            index={i}
            count={blocks.length}
            runs={runOptions}
            disabled={ro}
            onChange={(nb) => edit(blocks.map((x, k) => (k === i ? nb : x)))}
            onMove={(d) => {
              const next = [...blocks];
              const other = next[i + d];
              if (!other) return;
              next[i + d] = next[i]!;
              next[i] = other;
              edit(next);
            }}
            onRemove={() => edit(blocks.filter((_, k) => k !== i))}
          />
        ))}
      </ol>
      {blocks.length === 0 ? <p className="text-sm text-ink-500 dark:text-ink-400">{t('reports.noBlocks')}</p> : null}
      {canWrite ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-ink-500 dark:text-ink-400">{t('reports.addBlock')}</span>
          <Button icon={Plus} onClick={() => add({ type: 'heading', text: '' })}>
            {t('reports.blockTypes.heading')}
          </Button>
          <Button icon={Plus} onClick={() => add({ type: 'text', text: '' })}>
            {t('reports.blockTypes.text')}
          </Button>
          <Button icon={Plus} onClick={() => add({ type: 'equation', latex: '' })}>
            {t('reports.blockTypes.equation')}
          </Button>
          <Button icon={Plus} onClick={() => add({ type: 'run', run_id: '' })}>
            {t('reports.blockTypes.run')}
          </Button>
          <HelpTip id="science.reportBlocks" />
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 border-t border-ink-100 pt-3 dark:border-ink-800">
        <span className="text-[13px] font-semibold">{t('reports.export')}</span>
        {FORMATS.map((f) => (
          <Button key={f} disabled={dirty || exporter.isPending} onClick={() => exporter.mutate(f)}>
            {t(`reports.formats.${f}`)}
          </Button>
        ))}
        {dirty ? <span className="text-xs text-ink-500 dark:text-ink-400">{t('reports.saveFirst')}</span> : null}
      </div>
      {failure ? (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(failure)}
        </p>
      ) : null}
    </section>
  );
}

interface ReportsTabProps {
  wsId: string;
  catalog: ScienceCatalog;
  limits: ScienceLimits | undefined;
  canWrite: boolean;
  selected: string;
  onSelect: (id: string) => void;
}

export function ReportsTab({ wsId, catalog, limits, canWrite, selected, onSelect }: ReportsTabProps) {
  const { t } = useTranslation('science');
  const qc = useQueryClient();
  const [newName, setNewName] = useState('');
  const list = useQuery({ queryKey: ['science-reports', wsId], queryFn: () => scienceApi.reports(wsId) });
  const create = useMutation({
    mutationFn: () => scienceApi.createReport(wsId, { name: newName.trim(), blocks: [] }),
    onSuccess: (r) => {
      setNewName('');
      void qc.invalidateQueries({ queryKey: ['science-reports', wsId] });
      void qc.invalidateQueries({ queryKey: ['science-limits', wsId] });
      onSelect(r.id);
    },
  });
  const cap = limits?.saved_reports ?? null;
  const used = list.data?.total ?? limits?.saved_reports_used ?? 0;
  const atCap = cap != null && used >= cap;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2 text-sm text-ink-600 dark:text-ink-300">
        <span>{t('reports.intro')}</span>
        <HelpTip id="science.reports" />
        {cap != null ? (
          <span className="pill" data-testid="reports-cap">
            {t('reports.cap', { used, cap })}
          </span>
        ) : null}
      </div>
      {canWrite ? (
        <form
          className="card flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (newName.trim() && !atCap) create.mutate();
          }}
        >
          <div className="min-w-[14rem] flex-1">
            <label className="mb-1 block text-[13px] font-semibold" htmlFor="rep-new">
              {t('reports.newName')}
            </label>
            <input id="rep-new" className={INPUT} value={newName} onChange={(e) => setNewName(e.target.value)} />
          </div>
          <Button type="submit" variant="primary" disabled={!newName.trim() || atCap || create.isPending}>
            {t('reports.create')}
          </Button>
          {atCap ? <p className="w-full text-xs text-danger-600 dark:text-danger-400">{t('reports.atCap', { cap })}</p> : null}
          {create.isError ? (
            <p role="alert" className="w-full text-sm text-danger-600 dark:text-danger-400">
              {errorMessage(create.error)}
            </p>
          ) : null}
        </form>
      ) : null}
      {list.isError ? (
        <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
      ) : list.isLoading ? (
        <p className="text-sm text-ink-500 dark:text-ink-400" role="status">
          {t('loading')}
        </p>
      ) : (list.data?.items.length ?? 0) === 0 ? (
        <EmptyState icon={FileText} title={t('reports.emptyTitle')} description={t('reports.emptyBody')} />
      ) : (
        <ul className="card divide-y divide-ink-100 dark:divide-ink-800" data-testid="report-list">
          {list.data!.items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{r.name}</p>
                <p className="text-xs text-ink-500 dark:text-ink-400">
                  {t('reports.blocksCount', { count: r.blocks_count })} · {formatDateTime(r.updated_at)}
                </p>
              </div>
              <Button aria-pressed={selected === r.id} onClick={() => onSelect(selected === r.id ? '' : r.id)}>
                {selected === r.id ? t('reports.close') : t('reports.open')}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {selected ? <Editor wsId={wsId} id={selected} catalog={catalog} canWrite={canWrite} onGone={() => onSelect('')} /> : null}
    </div>
  );
}

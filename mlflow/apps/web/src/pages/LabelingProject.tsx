/** /workspaces/:wsId/labeling/:projectId: work queue, review, progress and project setup. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { membersApi } from '@/api/endpoints';
import {
  labelingApi,
  type Box,
  type LabelingItem,
  type LabelingProject as Project,
  type LabelValue,
  type Span,
} from '@/api/labeling';
import {
  addSpan,
  boxFromDrag,
  canSubmit,
  kappaBand,
  labelColor,
  labelText,
  pct,
  segments,
  shortcutMap,
  spanFromSelection,
  toggleLabel,
} from '@/components/labeling/helpers';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

type Tab = 'work' | 'review' | 'progress' | 'setup';

export function LabelingProject() {
  const { t } = useTranslation('data');
  const { projectId = '' } = useParams();
  const project = useQuery({ queryKey: ['labeling-project', projectId], queryFn: () => labelingApi.get(projectId) });
  const [tab, setTab] = useState<Tab>('work');
  const p = project.data;
  if (!p) return null;
  const staff = p.my_role === 'manager' || p.my_role === 'reviewer';
  const tabs: { value: Tab; label: string }[] = [
    { value: 'work', label: t('labeling.tabs.work') },
    ...(staff
      ? [
          { value: 'review' as const, label: t('labeling.tabs.review') },
          { value: 'progress' as const, label: t('labeling.tabs.progress') },
        ]
      : []),
    ...(p.my_role === 'manager' ? [{ value: 'setup' as const, label: t('labeling.tabs.setup') }] : []),
  ];
  return (
    <div className="space-y-4">
      <PageHeader title={p.name} subtitle={p.schema.instructions || undefined} />
      <Tabs tabs={tabs} value={tab} onChange={setTab} aria-label={t('labeling.title')} />
      {tab === 'work' ? <Work project={p} /> : null}
      {tab === 'review' ? <Review project={p} /> : null}
      {tab === 'progress' ? <Progress project={p} /> : null}
      {tab === 'setup' ? <Setup project={p} /> : null}
    </div>
  );
}

// ------------------------------------------------------------------ work

function Work({ project }: { project: Project }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const next = useQuery({
    queryKey: ['labeling-next', project.id],
    queryFn: () => labelingApi.next(project.id),
    refetchOnWindowFocus: false,
  });
  const item = next.data?.item ?? null;
  const [value, setValue] = useState<LabelValue | null>(null);
  const started = useRef(Date.now());
  useEffect(() => {
    started.current = Date.now();
    setValue(item?.suggestion && project.show_suggestions ? item.suggestion.label : (item?.my_label ?? null));
  }, [item?.id, item?.suggestion, item?.my_label, project.show_suggestions]);
  const send = useMutation({
    mutationFn: (skip: boolean) =>
      labelingApi.answer(
        project.id,
        item!.id,
        skip
          ? { skip: true }
          : { label: value as LabelValue, seconds: Math.round((Date.now() - started.current) / 100) / 10 },
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['labeling-next', project.id] }),
  });
  const keys = shortcutMap(project.schema.labels);
  const choose = useCallback(
    (name: string) => {
      if (project.task === 'classification') setValue(name);
      else if (project.task === 'multilabel') setValue((v) => toggleLabel((v as string[]) ?? [], name));
    },
    [project.task],
  );
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'Enter') {
        // On a button Enter presses that button; only a label that is already chosen lets it save.
        const button = el.closest('button, a');
        if (button && !(button.hasAttribute('data-label') && button.getAttribute('aria-pressed') === 'true')) return;
        if (!item || !canSubmit(project.task, value) || send.isPending) return;
        e.preventDefault();
        send.mutate(false);
      }
      else if (e.key === 's' && item && !send.isPending) send.mutate(true);
      else if (keys[e.key.toLowerCase()]) choose(keys[e.key.toLowerCase()]!);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });
  if (project.status !== 'active') return <p className="text-sm text-ink-500">{t('labeling.work.paused')}</p>;
  if (!item) return <p className="text-sm text-ink-500">{t('labeling.work.empty')}</p>;
  return (
    <Card
      header={
        <span>
          {t('labeling.work.left', { count: next.data?.assigned_left ?? 0 })} ·{' '}
          {t('labeling.work.done', { count: next.data?.done_by_me ?? 0 })}
        </span>
      }
    >
      <ItemBody project={project} item={item} value={value} setValue={setValue} />
      {item.suggestion && project.show_suggestions ? (
        <p className="mt-2 text-xs text-ink-500">
          {t('labeling.work.suggested', {
            label: labelText(item.suggestion.label),
            source: t(`labeling.source.${item.suggestion.source}`),
          })}{' '}
          {item.suggestion.confidence !== null ? pct(item.suggestion.confidence) : ''}{' '}
          <HelpTip id="data.labelingPrelabel" />
        </p>
      ) : null}
      {project.task === 'classification' || project.task === 'multilabel' ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {project.schema.labels.map((l) => {
            const on = Array.isArray(value) ? (value as string[]).includes(l.name) : value === l.name;
            return (
              <button
                key={l.name}
                type="button"
                onClick={() => choose(l.name)}
                aria-pressed={on}
                data-label={l.name}
                className={`rounded-md border px-3 py-1.5 text-sm ${on ? 'text-white' : ''}`}
                style={{ borderColor: labelColor(project.schema.labels, l.name), background: on ? labelColor(project.schema.labels, l.name) : undefined }}
              >
                {l.name} {l.key ? <kbd className="ml-1 text-xs opacity-70">{l.key}</kbd> : null}
              </button>
            );
          })}
        </div>
      ) : null}
      {send.isError ? <ErrorBanner error={send.error} className="mt-2" /> : null}
      <div className="mt-4 flex gap-2">
        <Button variant="primary" disabled={!canSubmit(project.task, value) || send.isPending} onClick={() => send.mutate(false)}>
          {t('labeling.work.submit')} <kbd className="ml-1 text-xs opacity-70">Enter</kbd>
        </Button>
        <Button disabled={send.isPending} onClick={() => send.mutate(true)}>
          {t('labeling.work.skip')} <kbd className="ml-1 text-xs opacity-70">s</kbd>
        </Button>
      </div>
    </Card>
  );
}

function ItemBody({
  project,
  item,
  value,
  setValue,
}: {
  project: Project;
  item: LabelingItem;
  value: LabelValue | null;
  setValue: (v: LabelValue | null) => void;
}) {
  const { t } = useTranslation('data');
  const [current, setCurrent] = useState(project.schema.labels[0]?.name ?? '');
  const labels = project.schema.labels;
  const picker = (
    <div className="mb-2 flex flex-wrap gap-2 text-sm">
      {labels.map((l) => (
        <button
          key={l.name}
          type="button"
          onClick={() => setCurrent(l.name)}
          aria-pressed={current === l.name}
          className={`rounded-md border px-2 py-1 ${current === l.name ? 'font-semibold' : ''}`}
          style={{ borderColor: labelColor(labels, l.name) }}
        >
          {l.name}
        </button>
      ))}
    </div>
  );
  if (project.task === 'spans') {
    const text = item.payload.text ?? '';
    const spans = (Array.isArray(value) ? value : []) as Span[];
    return (
      <div>
        {picker}
        <p
          className="whitespace-pre-wrap rounded-md border border-ink-200 p-3 text-sm"
          onMouseUp={() => {
            const sel = window.getSelection();
            if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return;
            const r = sel.getRangeAt(0);
            const root = sel.anchorNode?.parentElement?.closest('[data-text-root]');
            if (!root) return;
            const pre = document.createRange();
            pre.selectNodeContents(root);
            pre.setEnd(r.startContainer, r.startOffset);
            const start = pre.toString().length;
            const s = spanFromSelection(text, start, start + r.toString().length, current);
            if (s) setValue(addSpan(spans, s));
            sel.removeAllRanges();
          }}
        >
          <span data-text-root>
            {segments(text, spans).map((seg, i) =>
              seg.span ? (
                <mark key={i} style={{ background: labelColor(labels, seg.span.label) + '55' }}>
                  {seg.text}
                </mark>
              ) : (
                <span key={i}>{seg.text}</span>
              ),
            )}
          </span>
        </p>
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {spans.map((s, i) => (
            <button key={i} type="button" onClick={() => setValue(spans.filter((_, j) => j !== i))} className="rounded border px-1.5 py-0.5">
              {text.slice(s.start, s.end).slice(0, 24)} · {s.label} ×
            </button>
          ))}
        </div>
        <p className="mt-1 text-xs text-ink-500">{t('labeling.work.spanHint')}</p>
      </div>
    );
  }
  if (project.modality === 'image') {
    return (
      <div>
        {project.task === 'boxes' ? picker : null}
        <ImageCanvas
          src={labelingApi.imageUrl(project.id, item.id)}
          boxes={project.task === 'boxes' ? ((Array.isArray(value) ? value : []) as Box[]) : []}
          drawable={project.task === 'boxes'}
          labels={labels}
          current={current}
          onChange={(b) => setValue(b)}
        />
      </div>
    );
  }
  if (project.modality === 'tabular') {
    return (
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
        {Object.entries(item.payload.fields ?? {}).map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-ink-500">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return <p className="whitespace-pre-wrap text-sm">{item.payload.text}</p>;
}

function ImageCanvas({
  src,
  boxes,
  drawable,
  labels,
  current,
  onChange,
}: {
  src: string;
  boxes: Box[];
  drawable: boolean;
  labels: Project['schema']['labels'];
  current: string;
  onChange: (b: Box[]) => void;
}) {
  const { t } = useTranslation('data');
  const ref = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ x: number; y: number } | null>(null);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  useEffect(() => {
    // The image route needs the bearer token, so it is fetched and shown from a blob.
    let revoked = false;
    let url: string | null = null;
    import('@/api/client').then(({ api }) =>
      api.get(src.replace('/api/v1', ''), { responseType: 'blob' }).then((r) => {
        if (revoked) return;
        url = URL.createObjectURL(r.data as Blob);
        setBlobUrl(url);
      }),
    );
    return () => {
      revoked = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [src]);
  const point = (e: React.MouseEvent) => {
    const r = ref.current!.getBoundingClientRect();
    return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
  };
  return (
    <div>
      <div
        ref={ref}
        className="relative inline-block max-w-full select-none"
        onMouseDown={(e) => drawable && setDrag(point(e))}
        onMouseUp={(e) => {
          if (!drag) return;
          const q = point(e);
          const b = boxFromDrag(drag.x, drag.y, q.x, q.y, current);
          setDrag(null);
          if (b) onChange([...boxes, b]);
        }}
      >
        {blobUrl ? <img src={blobUrl} alt="" draggable={false} className="max-h-[60vh] max-w-full" /> : null}
        {boxes.map((b, i) => (
          <button
            key={i}
            type="button"
            aria-label={t('labeling.work.removeBox', { label: b.label })}
            onMouseDown={(e) => e.stopPropagation()}
            onMouseUp={(e) => e.stopPropagation()}
            onClick={() => onChange(boxes.filter((_, j) => j !== i))}
            className="absolute border-2"
            style={{
              left: `${b.x * 100}%`,
              top: `${b.y * 100}%`,
              width: `${b.w * 100}%`,
              height: `${b.h * 100}%`,
              borderColor: labelColor(labels, b.label),
            }}
          />
        ))}
      </div>
      {drawable ? <p className="mt-1 text-xs text-ink-500">{t('labeling.work.boxHint')}</p> : null}
    </div>
  );
}

// ---------------------------------------------------------------- review

function Review({ project }: { project: Project }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [status, setStatus] = useState('conflict');
  const q = useQuery({
    queryKey: ['labeling-review', project.id, status],
    queryFn: () => labelingApi.review(project.id, status),
  });
  const decide = useMutation({
    mutationFn: (v: { id: string; label: LabelValue }) => labelingApi.adjudicate(project.id, v.id, v.label),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['labeling-review', project.id] }),
  });
  return (
    <div className="space-y-3">
      <div className="flex gap-2 text-sm">
        {['conflict', 'open', 'agreed', 'adjudicated'].map((s) => (
          <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)} className={`rounded-md border px-2 py-1 ${status === s ? 'font-semibold' : ''}`}>
            {t(`labeling.itemStatus.${s}` as 'labeling.itemStatus.open')}
          </button>
        ))}
      </div>
      {(q.data?.items ?? []).map((it) => (
        <Card key={it.id}>
          <p className="line-clamp-3 text-sm">{it.payload.text ?? Object.values(it.payload.fields ?? {}).join(' | ') ?? it.payload.name}</p>
          <ul className="mt-2 text-xs text-ink-500">
            {(it.annotations ?? []).map((a) => (
              <li key={a.user_id}>{labelText(a.label)}</li>
            ))}
          </ul>
          {it.status === 'conflict' && (project.task === 'classification' || project.task === 'multilabel') ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {project.schema.labels.map((l) => (
                <Button
                  key={l.name}
                  onClick={() => decide.mutate({ id: it.id, label: project.task === 'classification' ? l.name : [l.name] })}
                >
                  {l.name}
                </Button>
              ))}
            </div>
          ) : null}
        </Card>
      ))}
      {q.data && q.data.items.length === 0 ? <p className="text-sm text-ink-500">{t('labeling.review.none')}</p> : null}
      {decide.isError ? <ErrorBanner error={decide.error} /> : null}
    </div>
  );
}

// -------------------------------------------------------------- progress

function Progress({ project }: { project: Project }) {
  const { t } = useTranslation('data');
  const q = useQuery({ queryKey: ['labeling-progress', project.id], queryFn: () => labelingApi.progress(project.id) });
  const g = q.data;
  if (!g) return null;
  const a = g.agreement;
  const band = kappaBand(a.fleiss_kappa ?? a.cohen_kappa_mean);
  return (
    <div className="space-y-3">
      <Card header={t('labeling.progress.overall')}>
        <div className="h-2 rounded bg-ink-100">
          <div className="h-2 rounded bg-accent-600" style={{ width: `${g.percent_done}%` }} />
        </div>
        <p className="mt-2 text-sm">
          {t('labeling.progress.summary', { labeled: g.labeled, total: g.total, percent: g.percent_done })}
        </p>
        <p className="text-xs text-ink-500">
          {(['open', 'agreed', 'conflict', 'adjudicated'] as const)
            .map((s) => `${t(`labeling.itemStatus.${s}`)}: ${g.counts[s] ?? 0}`)
            .join(' · ')}
        </p>
      </Card>
      <Card header={<span className="inline-flex items-center gap-1">{t('labeling.progress.agreement')} <HelpTip id="data.labelingKappa" /></span>}>
        <p className="text-sm">
          {t('labeling.progress.percentAgreement')}: {pct(a.percent_agreement)} · Fleiss: {a.fleiss_kappa?.toFixed(2) ?? '-'} · Cohen:{' '}
          {a.cohen_kappa_mean?.toFixed(2) ?? '-'} {band ? `(${t(`labeling.band.${band}` as 'labeling.band.slight')})` : ''}
        </p>
      </Card>
      <Card header={t('labeling.progress.people')}>
        <ul className="text-sm">
          {g.annotators.map((x) => (
            <li key={x.user_id}>
              {x.name ?? x.user_id}: {x.answered} · {x.avg_seconds ?? '-'} s · {pct(x.agreement_with_final)}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

// ----------------------------------------------------------------- setup

function Setup({ project }: { project: Project }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ['labeling-members', project.id], queryFn: () => labelingApi.members(project.id) });
  const people = useQuery({ queryKey: ['members', project.workspace_id], queryFn: () => membersApi.list(project.workspace_id) });
  const al = useQuery({ queryKey: ['labeling-al', project.id], queryFn: () => labelingApi.activeLearning(project.id) });
  const [who, setWho] = useState('');
  const [role, setRole] = useState<'annotator' | 'reviewer'>('annotator');
  const [column, setColumn] = useState('label');
  const [keepUnlabeled, setKeepUnlabeled] = useState(false);
  const progress = useQuery({ queryKey: ['labeling-progress', project.id], queryFn: () => labelingApi.progress(project.id) });
  const leftOut = progress.data ? progress.data.total - progress.data.labeled : 0;
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['labeling-members', project.id] });
    void qc.invalidateQueries({ queryKey: ['labeling-al', project.id] });
    void qc.invalidateQueries({ queryKey: ['labeling-project', project.id] });
  };
  const add = useMutation({ mutationFn: () => labelingApi.putMember(project.id, who, role), onSuccess: refresh });
  const drop = useMutation({ mutationFn: (id: string) => labelingApi.removeMember(project.id, id), onSuccess: refresh });
  const toggleAl = useMutation({
    mutationFn: (enabled: boolean) =>
      labelingApi.configureActiveLearning(project.id, { enabled, every: al.data?.every ?? 20, measure: al.data?.measure ?? 'margin' }),
    onSuccess: refresh,
  });
  const rank = useMutation({ mutationFn: () => labelingApi.runActiveLearning(project.id, al.data?.measure ?? 'margin'), onSuccess: refresh });
  const exp = useMutation({ mutationFn: () => labelingApi.exportLabels(project.id, { column, only_labeled: !keepUnlabeled }), onSuccess: refresh });
  const field = 'rounded-md border border-ink-300 px-2 py-1 text-sm dark:bg-ink-900';
  return (
    <>
      {dialog}
    <div className="space-y-3">
      <Card header={<span className="inline-flex items-center gap-1">{t('labeling.setup.team')} <HelpTip id="data.labelingAnnotators" /></span>}>
        <ul className="mb-3 text-sm">
          {(members.data ?? []).map((m) => (
            <li key={m.user_id} className="flex items-center justify-between">
              <span>{m.name ?? m.email} · {t(`labeling.role.${m.role}`)} · {m.answered}</span>
              <Button onClick={() => ask({ kind: 'remove', onConfirm: () => drop.mutate(m.user_id) })}>{t('labeling.setup.remove')}</Button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label={t('labeling.setup.person')} className={field} value={who} onChange={(e) => setWho(e.target.value)}>
            <option value="">-</option>
            {(people.data ?? []).map((m) => (
              <option key={m.user_id} value={m.user_id}>{m.display_name ?? m.email}</option>
            ))}
          </select>
          <HelpTip id="data.lblPerson" />
          <select aria-label={t('labeling.setup.role')} className={field} value={role} onChange={(e) => setRole(e.target.value as 'annotator' | 'reviewer')}>
            <option value="annotator">{t('labeling.role.annotator')}</option>
            <option value="reviewer">{t('labeling.role.reviewer')}</option>
          </select>
          <HelpTip id="data.lblRole" />
          <Button disabled={!who} onClick={() => add.mutate()}>{t('labeling.setup.add')}</Button>
        </div>
        {add.isError ? <ErrorBanner error={add.error} /> : null}
      </Card>
      <Card header={<span className="inline-flex items-center gap-1">{t('labeling.setup.active')} <HelpTip id="data.labelingActive" /></span>}>
        <p className="text-sm text-ink-500">{t('labeling.setup.activeBody', { labeled: al.data?.labeled ?? 0 })}</p>
        <div className="mt-2 flex gap-2">
          <Button onClick={() => toggleAl.mutate(!al.data?.enabled)}>
            {al.data?.enabled ? t('labeling.setup.turnOff') : t('labeling.setup.turnOn')}
          </Button>
          <Button onClick={() => rank.mutate()}>{t('labeling.setup.rank')}</Button>
        </div>
        {rank.isError ? <ErrorBanner error={rank.error} /> : null}
      </Card>
      <Card header={<WithHelp id="data.lblExport">{t('labeling.setup.export')}</WithHelp>}>
        <p className="text-sm text-ink-500">{t('labeling.setup.exportBody')}</p>
        <label className="mt-2 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={keepUnlabeled} onChange={(e) => setKeepUnlabeled(e.target.checked)} />
          {t('labeling.setup.keepUnlabeled')}
        </label>
        {!keepUnlabeled && leftOut > 0 ? (
          <p role="status" className="mt-1 text-sm text-amber-700 dark:text-amber-400">
            {t('labeling.setup.leftOut', { count: leftOut })}
          </p>
        ) : null}
        <div className="mt-2 flex items-center gap-2">
          <input aria-label={t('labeling.setup.column')} className={field} value={column} onChange={(e) => setColumn(e.target.value)} />
          <HelpTip id="data.lblExportColumn" />
          <Button variant="primary" onClick={() => exp.mutate()} disabled={!column || exp.isPending}>{t('labeling.setup.exportNow')}</Button>
        </div>
        {exp.data ? <p className="mt-2 text-sm">{t('labeling.setup.exported', { rows: exp.data.rows, version: exp.data.version })}</p> : null}
        {exp.isError ? <ErrorBanner error={exp.error} /> : null}
      </Card>
    </div>
    </>
  );
}

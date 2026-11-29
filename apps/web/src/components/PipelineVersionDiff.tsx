/**
 * "Compare versions": what changed between two saved versions of a pipeline,
 * written like a commit diff (green added, red removed, amber changed), with
 * the stored results of each version next to it. Nothing here is computed in
 * the browser: it renders `GET /pipeline-specs/:a/diff/:b`.
 */

import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight, Copy, RotateCcw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { describeApi, pipelineSpecsApi, pipelineStepsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type {
  DiffModelEntry,
  DiffRecipeChoice,
  DiffSteps,
  DiffValueChange,
  PipelineSpecDiff,
  PipelineSpecRead,
  StepCard,
  TaskType,
} from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { useOpText } from '@/components/useOpText';
import { formatDateTime } from '@/i18n/format';
import { useRunLinks } from '@/nav/runLinks';
import {
  changeCount,
  defaultPair,
  showDelta,
  showMetric,
  showValue,
  versionOption,
} from './PipelineVersionDiff.helpers';

type Sign = '+' | '-' | '~';

const TONE: Record<Sign, string> = {
  '+': 'bg-emerald-50 text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200',
  '-': 'bg-rose-50 text-rose-900 dark:bg-rose-950/40 dark:text-rose-200',
  '~': 'bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200',
};

function Line({ sign, children, nested = false }: { sign: Sign; children: ReactNode; nested?: boolean }) {
  return (
    <li
      data-sign={sign}
      className={`flex gap-2 rounded-md px-2 py-1 text-[12.5px] leading-snug ${TONE[sign]} ${nested ? 'ml-5' : ''}`}
    >
      <span aria-hidden className="w-3 shrink-0 select-none font-mono font-semibold">
        {sign}
      </span>
      <span className="min-w-0 break-words">{children}</span>
    </li>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  if (count === 0) return null;
  return (
    <section className="space-y-1.5">
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
        {title}
      </h3>
      <ul className="space-y-1">{children}</ul>
    </section>
  );
}

function Mono({ children }: { children: ReactNode }) {
  return <code className="rounded bg-black/5 px-1 font-mono text-[12px] dark:bg-white/10">{children}</code>;
}

export interface PipelineVersionDiffProps {
  open: boolean;
  onClose: () => void;
  versions: readonly PipelineSpecRead[];
  /** The version open in the editor: the default "to". */
  currentId: string;
  task: TaskType | undefined;
  canEdit: boolean;
  /** Save a version again as the newest one. */
  onRestore: (spec: PipelineSpecRead) => void;
  /** Duplicate a version as a new pipeline. */
  onDuplicate: (spec: PipelineSpecRead) => void;
}

export function PipelineVersionDiff({
  open,
  onClose,
  versions,
  currentId,
  task,
  canEdit,
  onRestore,
  onDuplicate,
}: PipelineVersionDiffProps) {
  const { t } = useTranslation('studio');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');

  useEffect(() => {
    if (!open) return;
    const pair = defaultPair(versions, currentId);
    if (pair) {
      setFrom(pair.from);
      setTo(pair.to);
    }
    // Only when the dialog opens: picking versions afterwards must stick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, currentId]);

  const sorted = useMemo(() => [...versions].sort((a, b) => a.version - b.version), [versions]);
  const byId = useMemo(() => new Map(sorted.map((v) => [v.id, v])), [sorted]);
  const newestId = sorted[sorted.length - 1]?.id;

  const ready = open && !!from && !!to;
  const diff = useQuery({
    queryKey: ['pipeline-specs', 'diff', from, to],
    queryFn: () => pipelineSpecsApi.diff(from, to),
    enabled: ready,
  });
  const catalog = useQuery({
    queryKey: ['pipeline-steps-catalog'],
    queryFn: () => pipelineStepsApi.catalog(),
    staleTime: 10 * 60 * 1000,
    enabled: open,
  });
  const models = useQuery({
    queryKey: ['describe', 'models', task],
    queryFn: () => describeApi.models(task!),
    enabled: open && !!task,
  });
  const catalogById = useMemo(
    () => new Map<string, StepCard>((catalog.data ?? []).map((c) => [c.id, c])),
    [catalog.data],
  );
  const text = useOpText(catalogById);
  const modelName = useMemo(() => {
    const names = new Map((models.data ?? []).map((m) => [m.id, m.name]));
    return (id: string) => names.get(id) ?? id;
  }, [models.data]);

  const target = byId.get(to);
  const picker = (value: string, set: (v: string) => void, label: string, id: string) => (
    <div className="min-w-0 flex-1">
      <label htmlFor={id} className="field">
        {label}
      </label>
      <select id={id} className="input" value={value} onChange={(e) => set(e.target.value)}>
        {sorted.map((v) => (
          <option key={v.id} value={v.id}>
            {versionOption(t('list.version', { version: v.version }), v.label)}
          </option>
        ))}
      </select>
    </div>
  );

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="xl"
      title={
        <span className="inline-flex items-center gap-1.5">
          {t('versions.title')}
          <HelpTip id="studio.versionCompare" />
        </span>
      }
      description={t('versions.body')}
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          {target && (
            <Button icon={Copy} onClick={() => onDuplicate(target)}>
              {t('versions.duplicate')}
            </Button>
          )}
          {target && canEdit && target.id !== newestId && (
            <Button icon={RotateCcw} onClick={() => onRestore(target)}>
              {t('versions.restore', { version: target.version })}
            </Button>
          )}
          <Button variant="primary" onClick={onClose}>
            {t('versions.close')}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row">
          {picker(from, setFrom, t('versions.from'), 'cmp-from')}
          {picker(to, setTo, t('versions.to'), 'cmp-to')}
        </div>
        {diff.isLoading && <p className="text-[13px] text-ink-500">{t('versions.loading')}</p>}
        {diff.error && <p className="error">{errorMessage(diff.error)}</p>}
        {diff.data && (
          <DiffBody
            data={diff.data}
            opName={(type, params) => text.name({ type, params })}
            modelName={modelName}
          />
        )}
      </div>
    </Dialog>
  );
}

function Commit({ side, tag }: { side: PipelineSpecDiff['a']; tag: string }) {
  const { t } = useTranslation('studio');
  return (
    <div className="min-w-0 flex-1 rounded-lg border border-ink-200 px-3 py-2 dark:border-ink-700">
      <div className="flex flex-wrap items-center gap-x-2 text-[12.5px]">
        <span className="font-semibold">{t('list.version', { version: side.version })}</span>
        <span className="text-ink-500 dark:text-ink-400">{tag}</span>
        <span className="text-ink-500 dark:text-ink-400">{formatDateTime(side.created_at)}</span>
        {side.deleted && <span className="pill-neutral">{t('versions.deletedPipeline')}</span>}
      </div>
      <p className="mt-0.5 break-words text-[13px]">
        {side.label ??
          (side.restored_from_version
            ? t('versions.restoredFrom', { version: side.restored_from_version })
            : null) ?? (
            <span className="text-ink-500">{t('versions.noMessage')}</span>
          )}
      </p>
    </div>
  );
}

function DiffBody({
  data,
  opName,
  modelName,
}: {
  data: PipelineSpecDiff;
  opName: (type: string, params: Record<string, unknown>) => string;
  modelName: (id: string) => string;
}) {
  const { t } = useTranslation('studio');
  const { diff } = data;
  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Commit side={data.a} tag={t('versions.from')} />
        <Commit side={data.b} tag={t('versions.to')} />
      </div>
      <Results data={data} />
      {diff.identical || changeCount(diff) === 0 ? (
        <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">
          {t('versions.identical')}
        </p>
      ) : (
        <div className="space-y-4">
          <StepLines
            title={t('versions.sections.steps')}
            steps={diff.steps}
            opName={opName}
            reordered={diff.steps.reordered}
          />
          <RecipeLines diff={diff.recipes} opName={opName} />
          <ModelLines models={diff.models} modelName={modelName} />
          <SettingLines title={t('versions.sections.validation')} changes={diff.validation} />
          <SettingLines title={t('versions.sections.forecast')} changes={diff.forecast} />
          <Section
            title={t('versions.sections.data')}
            count={(diff.dataset ? 1 : 0) + (diff.target ? 1 : 0) + (diff.name ? 1 : 0)}
          >
            {diff.dataset && (
              <Line sign="~">
                {t('versions.dataset', {
                  from: diff.dataset.from?.name ?? t('versions.noDataset'),
                  to: diff.dataset.to?.name ?? t('versions.noDataset'),
                })}
              </Line>
            )}
            {diff.target && (
              <Line sign="~">
                {t('versions.target', {
                  from: diff.target.from ?? '—',
                  to: diff.target.to ?? '—',
                })}
              </Line>
            )}
            {diff.name && (
              <Line sign="~">{t('versions.renamed', { from: diff.name.from, to: diff.name.to })}</Line>
            )}
          </Section>
          {diff.truncated && (
            <p role="status" className="text-[12.5px] text-ink-500 dark:text-ink-400">
              {t('versions.truncated')}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function Results({ data }: { data: PipelineSpecDiff }) {
  const { t } = useTranslation('studio');
  const links = useRunLinks();
  const r = data.results;
  const side = (run: PipelineSpecDiff['results']['a'], version: number, runs: number) =>
    run ? (
      <Link
        to={links.results(run.run_id)}
        className="inline-flex items-center gap-0.5 font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
      >
        {`${showMetric(run.value)}`}
        <ArrowUpRight size={12} aria-hidden />
        <span className="sr-only">{t('versions.openRun')}</span>
      </Link>
    ) : (
      <span className="text-ink-500">
        {runs === 0
          ? t('versions.noRun', { version })
          : t('versions.noScore', { version })}
      </span>
    );
  const tone =
    r.improved === null || r.delta === null
      ? ''
      : r.improved
        ? 'text-emerald-700 dark:text-emerald-300'
        : 'text-rose-700 dark:text-rose-300';
  return (
    <section
      aria-label={t('versions.results')}
      data-testid="version-results"
      className="space-y-1 rounded-lg border border-ink-200 px-3 py-2 text-[13px] dark:border-ink-700"
    >
      <h3 className="text-[12px] font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
        {r.metric ? t('versions.resultsMetric', { metric: r.metric }) : t('versions.results')}
      </h3>
      {r.metric === null ? (
        <p className="text-ink-500">
          {r.runs_a + r.runs_b === 0 ? t('versions.noRunsAtAll') : t('versions.noScoresAtAll')}
        </p>
      ) : (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <span>{t('list.version', { version: data.a.version })}</span>
          {side(r.a, data.a.version, r.runs_a)}
          <span aria-hidden>→</span>
          <span>{t('list.version', { version: data.b.version })}</span>
          {side(r.b, data.b.version, r.runs_b)}
          {r.delta !== null && (
            <span className={`font-semibold ${tone}`} data-testid="version-delta">
              {showDelta(r.delta)}
            </span>
          )}
        </p>
      )}
    </section>
  );
}

function ColumnsText({ columns }: { columns: string[] }) {
  const { t } = useTranslation('studio');
  if (columns.length === 0) return <span>{t('versions.allColumns')}</span>;
  return (
    <>
      {columns.map((c, i) => (
        <span key={c}>
          {i > 0 && ', '}
          <Mono>{c}</Mono>
        </span>
      ))}
    </>
  );
}

function ParamLines({ changes, nested = true }: { changes: DiffValueChange[]; nested?: boolean }) {
  return (
    <>
      {changes.map((c) => (
        <Line key={c.key} sign={c.kind === 'added' ? '+' : c.kind === 'removed' ? '-' : '~'} nested={nested}>
          <Mono>{c.key}</Mono>{' '}
          {c.kind === 'changed' ? (
            <>
              {showValue(c.from)} → {showValue(c.to)}
            </>
          ) : c.kind === 'added' ? (
            showValue(c.to)
          ) : (
            <s>{showValue(c.from)}</s>
          )}
        </Line>
      ))}
    </>
  );
}

function StepBlocks({
  steps,
  opName,
}: {
  steps: DiffSteps;
  opName: (type: string, params: Record<string, unknown>) => string;
}) {
  const { t } = useTranslation('studio');
  return (
    <>
      {steps.removed.map((s) => (
        <Line key={`r-${s.id}`} sign="-">
          <strong>{opName(s.type, s.params)}</strong> · <ColumnsText columns={s.columns} />
        </Line>
      ))}
      {steps.added.map((s) => (
        <Line key={`a-${s.id}`} sign="+">
          <strong>{opName(s.type, s.params)}</strong> · <ColumnsText columns={s.columns} />
        </Line>
      ))}
      {steps.changed.map((c) => (
        <li key={`c-${c.id}`} className="space-y-1">
          <ul className="space-y-1">
            <Line sign="~">
              <strong>{opName(c.type, {})}</strong>
            </Line>
            {c.enabled && (
              <Line sign="~" nested>
                {c.enabled.to ? t('versions.turnedOn') : t('versions.turnedOff')}
              </Line>
            )}
            {c.columns?.added.length ? (
              <Line sign="+" nested>
                {t('versions.columnsAdded')} <ColumnsText columns={c.columns.added} />
              </Line>
            ) : null}
            {c.columns?.removed.length ? (
              <Line sign="-" nested>
                {t('versions.columnsRemoved')} <ColumnsText columns={c.columns.removed} />
              </Line>
            ) : null}
            {c.params && <ParamLines changes={c.params} />}
          </ul>
        </li>
      ))}
    </>
  );
}

function StepLines({
  title,
  steps,
  opName,
  reordered,
}: {
  title: string;
  steps: DiffSteps;
  opName: (type: string, params: Record<string, unknown>) => string;
  reordered: boolean;
}) {
  const { t } = useTranslation('studio');
  const count = steps.counts.added + steps.counts.removed + steps.counts.changed + (reordered ? 1 : 0);
  return (
    <Section title={title} count={count}>
      <StepBlocks steps={steps} opName={opName} />
      {reordered && <Line sign="~">{t('versions.reordered')}</Line>}
    </Section>
  );
}

function RecipeLines({
  diff,
  opName,
}: {
  diff: PipelineSpecDiff['diff']['recipes'];
  opName: (type: string, params: Record<string, unknown>) => string;
}) {
  const { t } = useTranslation('studio');
  const count = diff.counts.added + diff.counts.removed + diff.counts.changed;
  return (
    <Section title={t('versions.sections.recipes')} count={count}>
      {diff.removed.map((v) => (
        <Line key={`r-${v.id}`} sign="-">
          {t('versions.recipeLine', { name: v.name, count: v.steps })}
        </Line>
      ))}
      {diff.added.map((v) => (
        <Line key={`a-${v.id}`} sign="+">
          {t('versions.recipeLine', { name: v.name, count: v.steps })}
        </Line>
      ))}
      {diff.changed.map((v) => (
        <li key={`c-${v.id}`} className="space-y-1">
          <ul className="space-y-1">
            <Line sign="~">
              {v.renamed_from ? t('versions.renamed', { from: v.renamed_from, to: v.name }) : v.name}
            </Line>
            <StepBlocks steps={v.steps} opName={opName} />
          </ul>
        </li>
      ))}
    </Section>
  );
}

function recipeText(r: DiffRecipeChoice | undefined, t: (k: string) => string): string {
  if (!r || r.mode === 'base') return t('versions.recipe.base');
  if (r.mode === 'auto') return t('versions.recipe.auto');
  return r.name ?? t('versions.recipe.custom');
}

function ModelEntryText({ entry, modelName }: { entry: DiffModelEntry; modelName: (id: string) => string }) {
  const { t } = useTranslation('studio');
  const extras = [
    entry.mode === 'manual' ? t('versions.manual') : null,
    entry.tuning ? t('versions.tuned', { method: showValue(entry.tuning.method) }) : null,
  ].filter(Boolean);
  return (
    <>
      <strong>{modelName(entry.id)}</strong>
      {extras.length > 0 && <span className="text-ink-600 dark:text-ink-300"> · {extras.join(' · ')}</span>}
    </>
  );
}

function ModelLines({
  models,
  modelName,
}: {
  models: PipelineSpecDiff['diff']['models'];
  modelName: (id: string) => string;
}) {
  const { t } = useTranslation('studio');
  const count =
    models.counts.added + models.counts.removed + models.counts.changed + models.options.length;
  const tt = t as unknown as (k: string) => string;
  return (
    <Section title={t('versions.sections.models')} count={count}>
      {models.removed.map((m) => (
        <Line key={`r-${m.id}`} sign="-">
          <ModelEntryText entry={m} modelName={modelName} />
        </Line>
      ))}
      {models.added.map((m) => (
        <Line key={`a-${m.id}`} sign="+">
          <ModelEntryText entry={m} modelName={modelName} />
        </Line>
      ))}
      {models.changed.map((c) => (
        <li key={`c-${c.id}`} className="space-y-1">
          <ul className="space-y-1">
            <Line sign="~">
              <strong>{modelName(c.id)}</strong>
            </Line>
            {c.mode && (
              <Line sign="~" nested>
                {c.mode.to === 'manual' ? t('versions.nowManual') : t('versions.nowAuto')}
              </Line>
            )}
            {c.params && <ParamLines changes={c.params} />}
            {c.tuning && (
              <>
                <Line sign={c.tuning.from ? (c.tuning.to ? '~' : '-') : '+'} nested>
                  {c.tuning.to
                    ? t('versions.tuning', { method: showValue(c.tuning.to.method) })
                    : t('versions.tuningOff')}
                </Line>
                {c.tuning.from && c.tuning.to && <ParamLines changes={c.tuning.changes} />}
              </>
            )}
            {c.recipe && (
              <Line sign="~" nested>
                {t('versions.recipeChange', {
                  from: recipeText(c.recipe.from, tt),
                  to: recipeText(c.recipe.to, tt),
                })}
              </Line>
            )}
          </ul>
        </li>
      ))}
      {models.options.map((o) => (
        <Line key={o.key} sign={o.kind === 'added' ? '+' : o.kind === 'removed' ? '-' : '~'}>
          <Mono>{o.key}</Mono> {o.kind === 'changed' ? `${showValue(o.from)} → ${showValue(o.to)}` : showValue(o.kind === 'added' ? o.to : o.from)}
        </Line>
      ))}
    </Section>
  );
}

function SettingLines({ title, changes }: { title: string; changes: DiffValueChange[] }) {
  return (
    <Section title={title} count={changes.length}>
      <ParamLines changes={changes} nested={false} />
    </Section>
  );
}

/**
 * "Label and extract": zero-shot labeling or field extraction on a text column.
 *
 * Three steps: describe the task, preview it on a few rows (results, estimated cost and,
 * when a column has the right answer, how often the AI agrees), then approve it for every
 * row. The run happens on the server; the result is a new version of the data with added
 * columns. Rows are sent to the workspace's AI provider, which the panel says plainly.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Sparkles, Trash2 } from 'lucide-react';
import { extractApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type {
  ExtractFieldType,
  ExtractJob,
  ExtractMode,
  ExtractSpecInput,
} from '@/api/extractTypes';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import {
  agreementChoices,
  buildSpec,
  extraTokens,
  suggestedBudget,
  type FieldRow,
} from './labelExtract.helpers';
import { BandBadge, Reasons, useReasonText } from './ExtractBand';
import { CalibrationSummary, ExtractReviewPanel } from './ExtractReviewPanel';
import { useConfirmAction } from '@/components/useConfirmAction';

const FIELD_TYPES: ExtractFieldType[] = ['text', 'number', 'date', 'enum'];

export interface LabelExtractPanelProps {
  dataSourceId: string;
}

export function LabelExtractPanel({ dataSourceId }: LabelExtractPanelProps) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const reasonText = useReasonText();
  const qc = useQueryClient();
  const [mode, setMode] = useState<ExtractMode>('classify');
  const [column, setColumn] = useState('');
  const [labelsText, setLabelsText] = useState('');
  const [examplesText, setExamplesText] = useState('');
  const [fields, setFields] = useState<FieldRow[]>([
    { key: 1, name: '', type: 'text', optionsText: '' },
  ]);
  const [instruction, setInstruction] = useState('');
  const [maskPii, setMaskPii] = useState(true);
  const [truth, setTruth] = useState('');
  const [job, setJob] = useState<ExtractJob | null>(null);
  const [budget, setBudget] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [newBudget, setNewBudget] = useState('');
  const [fraction, setFraction] = useState(0);

  const options = useQuery({
    queryKey: ['extract-options', dataSourceId],
    queryFn: () => extractApi.options(dataSourceId),
    retry: false,
  });
  const jobs = useQuery({
    queryKey: ['extract-jobs', dataSourceId],
    queryFn: () => extractApi.list(dataSourceId),
    retry: false,
  });
  const refreshList = () => qc.invalidateQueries({ queryKey: ['extract-jobs', dataSourceId] });

  const active = job && ['queued', 'running'].includes(job.status);
  useQuery({
    queryKey: ['extract-job', job?.id],
    queryFn: async () => {
      const next = await extractApi.get(job!.id);
      setJob(next);
      if (!['queued', 'running'].includes(next.status)) {
        void refreshList();
        void qc.invalidateQueries({ queryKey: ['ask-schema', dataSourceId] });
      }
      return next;
    },
    enabled: Boolean(active),
    refetchInterval: 2000,
  });

  const preview = useMutation({
    mutationFn: (spec: ExtractSpecInput) => extractApi.preview(dataSourceId, spec),
    onSuccess: (j) => {
      setJob(j);
      setConfirmed(false);
      const e = j.preview?.estimate;
      const f = e?.agreement_default_fraction ?? 0;
      setFraction(f);
      setBudget(String(suggestedBudget(e?.tokens_total ?? 0, e?.agreement_tokens_full ?? 0, f)));
      void refreshList();
    },
  });
  const start = useMutation({
    mutationFn: () => extractApi.start(job!.id, Number(budget), fraction),
    onSuccess: (j) => setJob(j),
  });
  const resume = useMutation({
    mutationFn: () => extractApi.resume(job!.id, newBudget ? Number(newBudget) : undefined),
    onSuccess: (j) => {
      setJob(j);
      setNewBudget('');
    },
  });
  const cancel = useMutation({
    mutationFn: () => extractApi.cancel(job!.id),
    onSuccess: (j) => {
      setJob(j);
      void refreshList();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => extractApi.remove(id),
    onSuccess: () => void refreshList(),
  });

  if (options.isPending) {
    return (
      <Card>
        <p className="text-sm text-ink-500">{t('extract.loading')}</p>
      </Card>
    );
  }
  if (options.error || !options.data) {
    return (
      <Card>
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {errorMessage(options.error)}
        </p>
      </Card>
    );
  }
  const o = options.data;
  const candidates = o.columns.filter((c) => c.text_candidate);
  const columnChoices = (candidates.length ? candidates : o.columns).map((c) => ({
    value: c.name,
    label: c.name,
  }));
  const spec = buildSpec({ mode, column, labelsText, examplesText, fields, instruction, maskPii, truth });
  const ready =
    Boolean(column) &&
    (mode === 'classify' ? (spec.labels?.length ?? 0) >= o.limits.min_labels : (spec.fields?.length ?? 0) >= 1);
  const est = job?.preview?.estimate;
  const acc = job?.preview?.accuracy;
  const error = preview.error ?? start.error ?? resume.error ?? cancel.error;
  const setField = (key: number, patch: Partial<FieldRow>) =>
    setFields((fs) => fs.map((f) => (f.key === key ? { ...f, ...patch } : f)));

  return (
    <>
      {dialog}
    <div className="space-y-4">
      <Card
        header={
          <>
            <Sparkles className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
            <span>{t('extract.title')}</span>
          </>
        }
      >
        <p className="mb-3 text-sm text-ink-600 dark:text-ink-300">{t('extract.intro')}</p>
        {!o.llm_available && (
          <p role="status" className="text-sm text-amber-700 dark:text-amber-400">
            {o.sharing_allowed ? t('extract.noModel') : t('extract.noSharing')}
          </p>
        )}
        {o.llm_available && (
          <p className="mb-3 flex items-start gap-1 text-xs text-ink-500">
            <span>{t('extract.privacy', { provider: o.provider ?? '' })}</span>
            <HelpTip id="data.extractPrivacy" />
          </p>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="lx-column" help="data.lxColumn">
              {t('extract.column')}
            </HelpLabel>
            <Select
              id="lx-column"
              value={column}
              onChange={setColumn}
              options={[{ value: '', label: t('extract.columnPick') }, ...columnChoices]}
            />
          </div>
          <div>
            <span className="label">{t('extract.task')}</span>
            <div className="flex gap-2" role="radiogroup" aria-label={t('extract.task')}>
              {(['classify', 'extract'] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="radio"
                  aria-checked={mode === m}
                  className={mode === m ? 'btn-primary !py-1 text-xs' : 'btn-secondary !py-1 text-xs'}
                  onClick={() => setMode(m)}
                >
                  {t(m === 'classify' ? 'extract.modeClassify' : 'extract.modeExtract')}
                </button>
              ))}
            </div>
          </div>
        </div>

        {mode === 'classify' ? (
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div>
              <HelpLabel htmlFor="lx-labels" help="data.extractLabels">
{t('extract.labels')}
</HelpLabel>
              <textarea
                id="lx-labels"
                className="input min-h-[6rem]"
                value={labelsText}
                onChange={(e) => setLabelsText(e.target.value)}
              />
              <p className="mt-1 text-xs text-ink-500">
                {t('extract.labelsHint', { max: o.limits.max_labels })}
              </p>
            </div>
            <div>
              <HelpLabel htmlFor="lx-examples" help="data.lxExamples">
                {t('extract.examples')}
              </HelpLabel>
              <textarea
                id="lx-examples"
                className="input min-h-[6rem]"
                value={examplesText}
                onChange={(e) => setExamplesText(e.target.value)}
              />
              <p className="mt-1 text-xs text-ink-500">
                {t('extract.examplesHint', { max: o.limits.max_examples })}
              </p>
            </div>
          </div>
        ) : (
          <div className="mt-3 space-y-2">
            <span className="label inline-flex items-center gap-1">
              {t('extract.fields')}
              <HelpTip id="data.extractFields" />
            </span>
            {fields.map((f) => (
              <div key={f.key} className="flex flex-wrap items-end gap-2">
                <div className="min-w-[8rem] flex-1">
                  <label htmlFor={`lx-fn-${f.key}`} className="sr-only">
                    {t('extract.fieldName')}
                  </label>
                  <input
                    id={`lx-fn-${f.key}`}
                    className="input"
                    placeholder={t('extract.fieldName')}
                    value={f.name}
                    onChange={(e) => setField(f.key, { name: e.target.value })}
                  />
                </div>
                <Select
                  aria-label={t('extract.fieldType')}
                  className="w-40"
                  value={f.type}
                  onChange={(v) => setField(f.key, { type: v as ExtractFieldType })}
                  options={FIELD_TYPES.map((ft) => ({ value: ft, label: t(`extract.types.${ft}`) }))}
                />
                {f.type === 'enum' && (
                  <input
                    aria-label={t('extract.fieldOptions')}
                    className="input min-w-[10rem] flex-1"
                    placeholder={t('extract.fieldOptions')}
                    value={f.optionsText}
                    onChange={(e) => setField(f.key, { optionsText: e.target.value })}
                  />
                )}
                <input
                  aria-label={t('extract.fieldDescription')}
                  className="input min-w-[10rem] flex-1"
                  placeholder={t('extract.fieldDescription')}
                  value={f.description ?? ''}
                  onChange={(e) => setField(f.key, { description: e.target.value })}
                />
                <button
                  type="button"
                  className="btn-ghost !px-2 !py-1"
                  aria-label={t('extract.removeField')}
                  disabled={fields.length === 1}
                  onClick={() => setFields((fs) => fs.filter((x) => x.key !== f.key))}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              </div>
            ))}
            {fields.length < o.limits.max_fields && (
              <button
                type="button"
                className="btn-secondary !py-1 text-xs"
                onClick={() =>
                  setFields((fs) => [...fs, { key: Date.now(), name: '', type: 'text', optionsText: '' }])
                }
              >
                <Plus className="h-3.5 w-3.5" aria-hidden /> {t('extract.addField')}
              </button>
            )}
          </div>
        )}

        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="lx-instruction" help="data.lxInstruction">
              {t('extract.instruction')}
            </HelpLabel>
            <input
              id="lx-instruction"
              className="input"
              maxLength={300}
              placeholder={t('extract.instructionHint')}
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
            />
          </div>
          {mode === 'classify' && (
            <div>
              <HelpLabel htmlFor="lx-truth" help="data.lxTruth">
                {t('extract.truth')}
              </HelpLabel>
              <Select
                id="lx-truth"
                value={truth}
                onChange={setTruth}
                options={[
                  { value: '', label: t('extract.truthNone') },
                  ...o.columns.filter((c) => c.name !== column).map((c) => ({ value: c.name, label: c.name })),
                ]}
              />
            </div>
          )}
        </div>
        <span className="inline-flex items-center gap-1.5"><label className="mt-3 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={maskPii} onChange={(e) => setMaskPii(e.target.checked)} />
          {t('extract.maskPii')}
        </label><HelpTip id="data.lxMaskPii" /></span>

        <div className="mt-3 flex items-center gap-2">
          <button
            type="button"
            className="btn-primary"
            disabled={!o.llm_available || !ready || preview.isPending}
            onClick={() => preview.mutate(spec)}
          >
            {preview.isPending ? t('extract.previewing') : t('extract.preview', { n: o.limits.preview_rows })}
          </button>
          <HelpTip id="data.extractPreview" />
        </div>
        {error && (
          <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
            {errorMessage(error)}
          </p>
        )}
      </Card>

      {job?.preview && (
        <Card header={<span>{t('extract.previewTitle')}</span>}>
          {est && (
            <p className="text-sm">
              {t('extract.estimate', {
                tokens: formatInteger(est.tokens_total),
                calls: formatInteger(est.calls),
                rows: formatInteger(est.rows_with_text),
              })}{' '}
              <span className="text-xs text-ink-500">{t('extract.estimateNote')}</span>
            </p>
          )}
          {acc && (
            <p className="mt-1 text-sm">
              {acc.accuracy === null
                ? t('extract.accuracyNone')
                : t('extract.accuracy', {
                    pct: `${Math.round(acc.accuracy * 100)}%`,
                    correct: acc.correct,
                    compared: acc.compared,
                  })}
            </p>
          )}
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="text-ink-500">
                  <th className="py-1 pr-2">{t('extract.colRow')}</th>
                  <th className="py-1 pr-2">{t('extract.colText')}</th>
                  <th className="py-1 pr-2">{t('extract.colResult')}</th>
                  <th className="py-1 pr-2">
                    <span className="inline-flex items-center gap-1">
                      {t('extract.colConfidence')}
                      <HelpTip id="data.extractConfidence" />
                    </span>
                  </th>
                  {acc && <th className="py-1">{t('extract.colTrue')}</th>}
                </tr>
              </thead>
              <tbody>
                {job.preview.rows.map((r) => (
                  <tr key={r.row} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="py-1 pr-2 tabular-nums">{r.row}</td>
                    <td className="max-w-[18rem] truncate py-1 pr-2" title={r.snippet}>
                      {r.snippet}
                    </td>
                    <td className="py-1 pr-2">
                      {r.undetermined && Object.values(r.values).every((v) => v === null) ? (
                        <span className="text-amber-700 dark:text-amber-400">
                          {t('extract.undetermined')}
                          {r.reason ? ` (${reasonText(r.reason)})` : ''}
                        </span>
                      ) : (
                        Object.entries(r.values)
                          .map(([k, v]) => (job.mode === 'classify' ? String(v ?? '') : `${k}: ${v ?? '-'}`))
                          .join(', ')
                      )}
                    </td>
                    <td className="py-1 pr-2">
                      <div className="flex flex-col gap-0.5">
                        <BandBadge band={r.band} />
                        <Reasons reasons={r.reasons} />
                      </div>
                    </td>
                    {acc && <td className="py-1">{r.true ?? ''}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {job.status === 'previewed' && (
            <div className="mt-4 space-y-2 border-t border-ink-100 pt-3 dark:border-ink-800">
              <div>
                <HelpLabel htmlFor="lx-agreement" help="data.extractAgreement">
{t('extract.agreementLabel')}
</HelpLabel>
                <Select
                  id="lx-agreement"
                  className="w-64"
                  value={String(fraction)}
                  onChange={(v) => {
                    const f = Number(v);
                    setFraction(f);
                    setBudget(
                      String(suggestedBudget(est?.tokens_total ?? 0, est?.agreement_tokens_full ?? 0, f)),
                    );
                  }}
                  options={agreementChoices(est?.agreement_default_fraction ?? 0).map((f) => ({
                    value: String(f),
                    label:
                      f === 0
                        ? t('extract.agreementNone')
                        : f === 1
                          ? t('extract.agreementAll')
                          : t('extract.agreementShare', { pct: `${Math.round(f * 100)}%` }),
                  }))}
                />
                <p className="mt-1 text-xs text-ink-500">
                  {fraction === 0
                    ? t('extract.agreementNoneNote')
                    : t('extract.agreementCost', {
                        extra: formatInteger(extraTokens(est?.agreement_tokens_full ?? 0, fraction)),
                        total: formatInteger(
                          (est?.tokens_total ?? 0) + extraTokens(est?.agreement_tokens_full ?? 0, fraction),
                        ),
                      })}
                </p>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <HelpLabel htmlFor="lx-budget" help="data.extractBudget">
{t('extract.budget')}
</HelpLabel>
                  <input
                    id="lx-budget"
                    className="input w-40"
                    inputMode="numeric"
                    value={budget}
                    onChange={(e) => setBudget(e.target.value.replace(/\D/g, ''))}
                  />
                </div>
                <p className="text-xs text-ink-500">{t('extract.budgetHint')}</p>
              </div>
              <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                {t('extract.confirm')}
              </label><HelpTip id="data.lxConfirm" /></span>
              <button
                type="button"
                className="btn-primary"
                disabled={!confirmed || !Number(budget) || start.isPending}
                onClick={() => start.mutate()}
              >
                {start.isPending ? t('extract.starting') : t('extract.start')}
              </button>
            </div>
          )}
        </Card>
      )}

      {job && job.status !== 'previewed' && (
        <Card header={<span>{t(`extract.status.${job.status}`)}</span>}>
          <div
            className="h-2 w-full overflow-hidden rounded bg-ink-100 dark:bg-ink-800"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={job.total_rows}
            aria-valuenow={job.done_rows}
          >
            <div
              className="h-full bg-accent-600"
              style={{ width: `${job.total_rows ? Math.round((job.done_rows / job.total_rows) * 100) : 0}%` }}
            />
          </div>
          <p className="mt-1 text-xs text-ink-500">
            {t('extract.progress', { done: formatInteger(job.done_rows), total: formatInteger(job.total_rows) })}{' '}
            {t('extract.tokensUsed', { used: formatInteger(job.tokens_used) })}
          </p>
          {job.stop_reason && job.status === 'paused' && (
            <p role="status" className="mt-2 text-sm">
              {t(`extract.stop.${job.stop_reason}`, { defaultValue: job.stop_reason })}
            </p>
          )}
          {job.error_code && job.status !== 'paused' && (
            <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
              {localizeCode(job.error_code, null, job.error_code)}
            </p>
          )}
          {job.status === 'succeeded' && job.output_columns && (
            <p className="mt-2 text-sm">{t('extract.done', { columns: job.output_columns.join(', ') })}</p>
          )}
          {job.calibration && job.calibration.reviewed > 0 && (
            <div className="mt-2">
              <CalibrationSummary calibration={job.calibration} />
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-end gap-2">
            {['queued', 'running', 'paused'].includes(job.status) && (
              <button type="button" className="btn-secondary" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
                {t('extract.cancel')}
              </button>
            )}
            {['paused', 'failed', 'cancelled'].includes(job.status) && (
              <>
                <div>
                  <label htmlFor="lx-newbudget" className="sr-only">
                    {t('extract.newBudget')}
                  </label>
                  <input
                    id="lx-newbudget"
                    className="input w-44"
                    inputMode="numeric"
                    placeholder={t('extract.newBudget')}
                    value={newBudget}
                    onChange={(e) => setNewBudget(e.target.value.replace(/\D/g, ''))}
                  />
                </div>
                <button type="button" className="btn-primary" disabled={resume.isPending} onClick={() => resume.mutate()}>
                  {t('extract.resume')}
                </button>
              </>
            )}
          </div>
        </Card>
      )}

      {job?.status === 'succeeded' && <ExtractReviewPanel key={job.id} job={job} />}

      <Card header={<span>{t('extract.jobs')}</span>}>
        {(jobs.data ?? []).length === 0 ? (
          <p className="text-sm text-ink-500">{t('extract.noJobs')}</p>
        ) : (
          <ul className="divide-y divide-ink-100 text-sm dark:divide-ink-800">
            {(jobs.data ?? []).map((j) => (
              <li key={j.id} className="flex items-center gap-2 py-1.5">
                <button type="button" className="btn-ghost !px-2 !py-0.5 text-xs" onClick={() => setJob(j)}>
                  {j.text_column}
                </button>
                <span className="text-xs text-ink-500">{t(`extract.status.${j.status}`)}</span>
                <span className="ml-auto text-xs tabular-nums text-ink-500">
                  {formatInteger(j.done_rows)}/{formatInteger(j.total_rows)}
                </span>
                {!['queued', 'running'].includes(j.status) && (
                  <button
                    type="button"
                    className="btn-ghost !px-2 !py-0.5"
                    aria-label={t('extract.delete')}
                    onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(j.id) })}
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden />
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
    </>
  );
}

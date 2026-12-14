/**
 * "Fairness at the decision": who gets the favourable answer at the cut-off in use.
 * Approval rate and impact ratio per group (four-fifths rule), error-rate parity
 * on labelled rows, confidence intervals so small groups are never flagged on noise.
 * Protected columns can come from a separate file joined by id. Nothing is applied.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Gavel } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { dataSourcesApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDate, formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import type {
  DecisionFlag,
  DecisionGroup,
  DecisionRequest,
  DecisionState,
  DecisionStatus,
  Interval,
  TestOnlySpec,
} from './fairnessDecisionTypes';
import { CustomGroupsEditor, fromCustomGroups, toCustomGroups, type DraftAttribute } from './CustomGroupsEditor';
import { FairnessMonitorCard } from './FairnessMonitorCard';

const PILL: Record<DecisionStatus, string> = {
  ok: 'pill-success',
  inconclusive: 'pill-warn',
  flag: 'pill-danger',
  insufficient: 'pill-neutral',
  reference: 'pill-neutral',
};

function StatusPill({ status }: { status: DecisionStatus }) {
  const { t } = useTranslation('runs');
  return <span className={PILL[status]}>{t(`fairnessDecision.status.${status}`)}</span>;
}

function pct(v: number | null | undefined): string {
  return v == null ? '-' : formatPercent(v, 1);
}

function withCi(v: number | null | undefined, ci: Interval): string {
  if (v == null) return '-';
  return ci ? `${pct(v)} (${pct(ci[0])} - ${pct(ci[1])})` : pct(v);
}

function ratio(v: number | null | undefined, ci: Interval): string {
  if (v == null) return '-';
  const f = (x: number) => formatNumber(x, { maximumFractionDigits: 2 });
  return ci ? `${f(v)} (${f(ci[0])} - ${f(ci[1])})` : f(v);
}

function flagText(
  t: (k: string, o?: Record<string, unknown>) => string,
  f: DecisionFlag,
): string {
  const n = (x: number | null) => formatNumber(x, { maximumFractionDigits: 2 });
  return t(`fairnessDecision.flagText.${f.measure}`, {
    group: f.group,
    value: n(f.value),
    low: n(f.ci_low),
    high: n(f.ci_high),
  });
}

export function FairnessDecisionPanel({
  runId,
  trialId,
  workspaceId,
}: {
  runId: string;
  trialId: string;
  workspaceId: string | null;
}) {
  const { t } = useTranslation('runs');
  const text = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const key = ['runs', runId, 'trials', trialId, 'fairness-decision'];
  const state = useQuery({
    queryKey: key,
    queryFn: () => runsApi.trialFairnessDecision(runId, trialId),
    retry: false,
  });
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId!),
    enabled: !!workspaceId,
    retry: false,
  });
  const [picked, setPicked] = useState<string[]>([]);
  const [favourable, setFavourable] = useState<'yes' | 'no'>('yes');
  const [positive, setPositive] = useState('');
  const [threshold, setThreshold] = useState('');
  const [source, setSource] = useState('');
  const [idColumn, setIdColumn] = useState('');
  const [joinColumn, setJoinColumn] = useState('');
  const [testColumns, setTestColumns] = useState('');
  const [customDrafts, setCustomDrafts] = useState<DraftAttribute[]>([]);
  const stored = state.data?.analysis ?? null;

  useEffect(() => {
    if (stored) {
      setPicked(stored.attributes.filter((a) => a.kind === 'dataset').map((a) => a.column));
      setFavourable(stored.favourable);
      if (stored.positive_class) setPositive(stored.positive_class);
      setCustomDrafts(fromCustomGroups(stored.request?.custom_groups));
    }
  }, [stored]);

  const cols = testColumns
    .split(',')
    .map((c) => c.trim())
    .filter(Boolean)
    .slice(0, 5);
  const testOnly: TestOnlySpec | undefined =
    source && idColumn.trim() && cols.length > 0
      ? {
          data_source_id: source,
          id_column: idColumn.trim(),
          ...(joinColumn.trim() ? { join_column: joinColumn.trim() } : {}),
          columns: cols,
        }
      : undefined;
  const attributes = [...picked, ...(testOnly ? testOnly.columns : [])];
  const customGroups = toCustomGroups(customDrafts);
  const hasChoice = attributes.length > 0 || customGroups.length > 0;
  // The monitor only sees the separate file's columns, so it keeps only groups built from those.
  const monitorCustom = customGroups.filter((a) =>
    a.groups.every((g) => g.all.every((r) => (testOnly?.columns ?? []).includes(r.column))),
  );

  const thresholdValue = threshold.trim() === '' ? undefined : Number(threshold.replace(',', '.'));
  const thresholdBad = thresholdValue !== undefined && !(thresholdValue >= 0 && thresholdValue <= 1);

  const run = useMutation({
    mutationFn: () => {
      const body: DecisionRequest = {
        columns: attributes.map((column) => ({ column })),
        ...(customGroups.length > 0 ? { custom_groups: customGroups } : {}),
        favourable,
        positive_class: positive || state.data?.default_positive_class || undefined,
        ...(testOnly ? { test_only: testOnly } : {}),
        ...(thresholdValue !== undefined ? { threshold: thresholdValue } : {}),
      };
      return runsApi.runFairnessDecision(runId, trialId, body);
    },
    onSuccess: (analysis) => {
      qc.setQueryData<DecisionState>(key, (old) => (old ? { ...old, analysis } : old));
    },
  });

  if (state.isPending) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('fairness.loading')}</p>;
  if (state.error) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(state.error)}
      </p>
    );
  }
  const data = state.data;
  const max = data.max_attributes;
  const toggle = (c: string, on: boolean) =>
    setPicked((p) => (on ? (p.length < max ? [...p, c] : p) : p.filter((x) => x !== c)));
  const cutoffText =
    data.cutoff.threshold == null
      ? text('fairnessDecision.cutoffNone')
      : `${formatNumber(data.cutoff.threshold, { maximumFractionDigits: 3 })} (${text(
          `fairnessDecision.cutoffSource.${data.cutoff.source}`,
        )})`;

  return (
    <div className="mt-6 space-y-4" data-testid="fairness-decision">
      <Card
        header={
          <>
            <Gavel className="h-4 w-4 text-ink-500" aria-hidden />
            {t('fairnessDecision.title')}
          </>
        }
      >
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('fairnessDecision.lead')}</p>
        <p className="mt-2 text-sm">
          <span className="text-ink-500">{t('fairnessDecision.cutoff')}:</span>{' '}
          <strong>{cutoffText}</strong>
        </p>

        <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <HelpLabel help="runs.fairnessFavourable" label={<>{t('fairnessDecision.favourable')}</>} className="flex items-center gap-2">
<select
              className="input w-auto py-1 text-sm"
              aria-label={t('fairnessDecision.favourable')}
              value={favourable}
              onChange={(e) => setFavourable(e.target.value === 'no' ? 'no' : 'yes')}
            >
              <option value="yes">{t('fairnessDecision.favYes')}</option>
              <option value="no">{t('fairnessDecision.favNo')}</option>
            </select>
</HelpLabel>
          <label className="flex items-center gap-2">
            {t('fairnessDecision.positive')}
            <select
              className="input w-auto min-w-[6rem] py-1 text-sm"
              aria-label={t('fairnessDecision.positive')}
              value={positive || data.default_positive_class || ''}
              onChange={(e) => setPositive(e.target.value)}
            >
              {data.classes.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2">
            {t('fairnessDecision.threshold')}
            <input
              className="input w-20 py-1 text-sm"
              inputMode="decimal"
              aria-label={t('fairnessDecision.threshold')}
              placeholder="0.5"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
            />
          </label>
        </div>

        <p className="mb-2 mt-4 text-xs text-ink-500 dark:text-ink-400">
          {t('fairnessDecision.pick')} - {t('fairnessDecision.pickHint', { count: max })}
        </p>
        <div className="flex flex-wrap gap-x-4 gap-y-2" role="group" aria-label={t('fairnessDecision.pick')}>
          {data.candidates.slice(0, 40).map((c) => (
            <label key={c.column} className="inline-flex items-center gap-2 text-sm">
              <Checkbox
                checked={picked.includes(c.column)}
                onChange={(on) => toggle(c.column, on)}
                disabled={!picked.includes(c.column) && picked.length >= max}
                aria-label={c.column}
              />
              <span>{c.column}</span>
              {c.suggested && <span className="pill-neutral">{t('fairness.suggested')}</span>}
            </label>
          ))}
        </div>

        <CustomGroupsEditor
          runId={runId}
          trialId={trialId}
          columns={[...data.candidates.map((c) => c.column), ...cols]}
          testOnly={testOnly}
          value={customDrafts}
          onChange={setCustomDrafts}
        />

        <fieldset className="mt-4 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
          <legend className="px-1 text-sm font-medium">
            {t('fairnessDecision.testOnly')} <HelpTip id="runs.fairnessTestOnly" />
          </legend>
          <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('fairnessDecision.testOnlyHint')}</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="text-sm">
              {t('fairnessDecision.source')}
              <select
                className="input mt-1 w-full py-1 text-sm"
                aria-label={t('fairnessDecision.source')}
                value={source}
                onChange={(e) => setSource(e.target.value)}
              >
                <option value="">{t('fairnessDecision.sourceNone')}</option>
                {(sources.data ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              {t('fairnessDecision.idColumn')}
              <input
                className="input mt-1 w-full py-1 text-sm"
                aria-label={t('fairnessDecision.idColumn')}
                value={idColumn}
                onChange={(e) => setIdColumn(e.target.value)}
              />
            </label>
            <label className="text-sm">
              {t('fairnessDecision.joinColumn')}
              <input
                className="input mt-1 w-full py-1 text-sm"
                aria-label={t('fairnessDecision.joinColumn')}
                value={joinColumn}
                onChange={(e) => setJoinColumn(e.target.value)}
              />
            </label>
            <label className="text-sm">
              {t('fairnessDecision.testColumns')}
              <input
                className="input mt-1 w-full py-1 text-sm"
                aria-label={t('fairnessDecision.testColumns')}
                placeholder="sex, age"
                value={testColumns}
                onChange={(e) => setTestColumns(e.target.value)}
              />
            </label>
          </div>
        </fieldset>

        <div className="mt-3 flex items-center gap-3">
          <Button
            variant="primary"
            disabled={!hasChoice || run.isPending || thresholdBad}
            onClick={() => run.mutate()}
          >
            {run.isPending ? t('fairnessDecision.running') : stored ? t('fairnessDecision.rerun') : t('fairnessDecision.run')}
          </Button>
          {run.error && (
            <span role="alert" className="text-sm text-red-600 dark:text-red-400">
              {errorMessage(run.error)}
            </span>
          )}
        </div>
      </Card>

      {stored && (
        <Card
          header={
            <>
              {t('fairnessDecision.resultTitle')} <StatusPill status={stored.status} />
            </>
          }
        >
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {t('fairnessDecision.checkedOn', {
              date: formatDate(stored.computed_at),
              rows: formatInteger(stored.rows_scored),
            })}
            {stored.test_only &&
              ` ${t('fairnessDecision.matched', {
                matched: formatInteger(stored.test_only.matched_rows),
                rows: formatInteger(stored.rows_scored),
                rate: formatPercent(stored.test_only.match_rate, 0),
              })}`}
          </p>
          <div className="mt-2">
            <h4 className="flex items-center gap-1 text-sm font-medium">
              {t('fairnessDecision.flagsTitle')} <HelpTip id="runs.fairnessInconclusive" />
            </h4>
            {stored.flags.length === 0 ? (
              <p className="text-sm text-ink-600 dark:text-ink-300">{t('fairnessDecision.noFlags')}</p>
            ) : (
              <ul className="list-disc pl-5 text-sm">
                {stored.flags.map((f, i) => (
                  <li key={`${f.attribute}-${f.group}-${f.measure}-${i}`}>
                    <strong>{f.attribute}</strong>: {flagText(text, f)}
                  </li>
                ))}
              </ul>
            )}
          </div>
          {stored.attributes.map((a) => (
            <div key={a.column} className="mt-4">
              <h4 className="flex flex-wrap items-center gap-2 text-sm font-medium">
                {a.column}
                {a.kind === 'test_only' && <span className="pill-neutral">{t('fairnessDecision.testOnlyBadge')}</span>}
                <StatusPill status={a.summary.status} />
              </h4>
              {a.reference_group && (
                <p className="text-xs text-ink-500">
                  {t('fairnessDecision.reference', { group: a.reference_group })}
                </p>
              )}
              <GroupTable groups={a.groups} labelled={a.groups.some((g) => g.labelled)} />
            </div>
          ))}
          {stored.warnings.length > 0 && (
            <ul className="mt-3 list-disc pl-5 text-sm text-ink-600 dark:text-ink-300">
              {stored.warnings.map((w, i) => (
                <li key={`${w.kind}-${i}`}>
                  {text(`fairnessDecision.warn.${w.kind}`, {
                    ...w.params,
                    groups: Array.isArray(w.params.groups) ? (w.params.groups as string[]).join(', ') : '',
                    rows: stored.min_group_rows,
                    rate: formatPercent(Number(w.params.match_rate ?? 0), 0),
                  })}
                </li>
              ))}
            </ul>
          )}
          {stored.mitigations.length > 0 && (
            <div className="mt-3 text-sm">
              <ul className="list-disc pl-5">
                {stored.mitigations.map((m) => (
                  <li key={m.kind}>{text(`fairnessDecision.advice.${m.kind}`)}</li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-ink-500">{t('fairnessDecision.adviceNote')}</p>
            </div>
          )}
        </Card>
      )}

      <FairnessMonitorCard
        workspaceId={workspaceId}
        trialId={trialId}
        draft={
          testOnly
            ? {
                columns: testOnly.columns.map((column) => ({ column })),
                ...(monitorCustom.length > 0 ? { custom_groups: monitorCustom } : {}),
                test_only: testOnly,
                favourable,
              }
            : null
        }
      />
    </div>
  );
}

function GroupTable({ groups, labelled }: { groups: DecisionGroup[]; labelled: boolean }) {
  const { t } = useTranslation('runs');
  return (
    <div className="mt-1 overflow-x-auto">
      <table className="w-full min-w-[34rem] text-sm">
        <thead>
          <tr className="text-left text-xs text-ink-500">
            <th className="py-1 pr-3">{t('fairnessDecision.col.group')}</th>
            <th className="py-1 pr-3 text-right">{t('fairnessDecision.col.rows')}</th>
            <th className="py-1 pr-3 text-right">
              {t('fairnessDecision.col.approval')} <HelpTip id="runs.fairnessAir" />
            </th>
            <th className="py-1 pr-3 text-right">{t('fairnessDecision.col.air')}</th>
            {labelled && <th className="py-1 pr-3 text-right">{t('fairnessDecision.col.tpr')}</th>}
            {labelled && <th className="py-1 pr-3 text-right">{t('fairnessDecision.col.fpr')}</th>}
            <th className="py-1">{t('fairnessDecision.col.status')}</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <tr key={g.value} className="border-t border-ink-100 dark:border-ink-800">
              <td className="py-1.5 pr-3">{g.value}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatInteger(g.n)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{withCi(g.approval_rate, g.approval_ci)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{ratio(g.air, g.air_ci)}</td>
              {labelled && (
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {g.labelled ? withCi(g.labelled.tpr, g.labelled.tpr_ci) : '-'}
                </td>
              )}
              {labelled && (
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {g.labelled ? withCi(g.labelled.fpr, g.labelled.fpr_ci) : '-'}
                </td>
              )}
              <td className="py-1.5">
                <StatusPill status={g.status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

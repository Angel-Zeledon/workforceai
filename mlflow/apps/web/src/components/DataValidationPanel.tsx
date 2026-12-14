/** Data checks of one data source: validation suites, what each stage does, results. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { datavalApi, EXTRA_RULE_TYPES, STAGES, type RuleResult, type Stage, type StagePolicy, type Suite } from '@/api/dataval';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { QuarantinePanel } from './QuarantinePanel';
import { ValidationImportPanel } from './ValidationImportDialog';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

const STATUS_PILL: Record<string, string> = {
  pass: 'pill-success',
  warn: 'pill-warn',
  fail: 'pill-danger',
  error: 'pill-danger',
};

export function ResultPill({ status }: { status: string }) {
  const { t } = useTranslation('data');
  return <span className={STATUS_PILL[status] ?? 'pill-neutral'}>{t(`validation.status.${status}`, { defaultValue: status })}</span>;
}

const RULE_TEMPLATES = {
  expression: { type: 'expression', expr: '[price] > 0', severity: 'fail' },
  aggregate: { type: 'aggregate', stat: 'mean', column: 'price', min: 0, max: 100, severity: 'warn' },
} as const;

/** The rules JSON with a template rule of ``kind`` appended (an unreadable text is left as it is). */
// eslint-disable-next-line react-refresh/only-export-components
export function addRuleTemplate(json: string, kind: keyof typeof RULE_TEMPLATES): string {
  try {
    const list: unknown = JSON.parse(json || '[]');
    if (!Array.isArray(list)) return json;
    return JSON.stringify([...list, RULE_TEMPLATES[kind]], null, 2);
  } catch {
    return json;
  }
}

function ruleLabel(r: RuleResult): string {
  const p = r.params ?? {};
  const col = (p.column ?? (Array.isArray(p.columns) ? p.columns.join(', ') : p.left)) as string | undefined;
  return col ? `${r.type} · ${col}` : r.type;
}

function RunResults({ runId }: { runId: string }) {
  const { t } = useTranslation('data');
  const run = useQuery({ queryKey: ['validation-run', runId], queryFn: () => datavalApi.getRun(runId) });
  if (run.isPending) return <p className="text-sm text-ink-500">{t('validation.loading')}</p>;
  if (run.error) return <ErrorBanner error={run.error} />;
  const results = run.data.results ?? [];
  if (run.data.error) {
    return <p className="text-sm text-danger-700 dark:text-danger-400">{t('validation.runError')}</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
          <tr>
            <th className="px-2 py-1.5 text-left font-medium">{t('validation.col.rule')}</th>
            <th className="px-2 py-1.5 text-left font-medium">{t('validation.col.result')}</th>
            <th className="px-2 py-1.5 text-left font-medium">{t('validation.col.detail')}</th>
          </tr>
        </thead>
        <tbody>
          {results.map((r, i) => (
            <tr key={`${r.rule_id}-${i}`} className="border-t border-ink-200 dark:border-ink-800">
              <td className="px-2 py-1.5">
                <code>{ruleLabel(r)}</code>
              </td>
              <td className="px-2 py-1.5">
                <ResultPill status={r.status} />
              </td>
              <td className="px-2 py-1.5 text-ink-600 dark:text-ink-300">
                {t(`validation.msg.${r.code}`, { ...(r.params ?? {}), defaultValue: r.message })}
                {r.examples && r.examples.length > 0 && (
                  <span className="ml-1 text-ink-500">({r.examples.map(String).join(', ')})</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SuiteCard({ suite, canWrite, onChanged }: { suite: Suite; canWrite: boolean; onChanged: () => void }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [json, setJson] = useState('');
  const [runId, setRunId] = useState<string | null>(suite.last_run?.id ?? null);
  const [err, setErr] = useState<string | null>(null);
  const fail = (e: unknown) => setErr(errorMessage(e));

  const run = useMutation({
    mutationFn: () => datavalApi.run(suite.id),
    onSuccess: (r) => {
      setRunId(r.id);
      setOpen(true);
      onChanged();
    },
    onError: fail,
  });
  const update = useMutation({
    mutationFn: (body: Parameters<typeof datavalApi.update>[1]) => datavalApi.update(suite.id, body),
    onSuccess: () => {
      setEditing(false);
      onChanged();
    },
    onError: fail,
  });
  const schedule = useMutation({
    mutationFn: (f: string) => datavalApi.schedule(suite.id, f),
    onSuccess: onChanged,
    onError: fail,
  });
  const remove = useMutation({ mutationFn: () => datavalApi.remove(suite.id), onSuccess: onChanged, onError: fail });

  const policyOptions = (['off', 'warn', 'block'] as const).map((v) => ({ value: v, label: t(`validation.policy.${v}`) }));
  const last = suite.last_run;
  return (
    <>
      {dialog}
    <div className="card space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">{suite.name}</h3>
        {last ? <ResultPill status={last.status} /> : <span className="pill-neutral">{t('validation.never')}</span>}
        {!suite.enabled && <span className="pill-neutral">{t('validation.disabled')}</span>}
        <span className="text-xs text-ink-500">
          {t('validation.ruleCount', { count: suite.rules.length })}
          {last?.created_at ? ` · ${formatDateTime(last.created_at)}` : ''}
        </span>
        <div className="ml-auto flex flex-wrap gap-2">
          <Button disabled={!canWrite || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? t('validation.running') : t('validation.runNow')}
          </Button>
          <Button variant="ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? t('validation.hide') : t('validation.show')}
          </Button>
        </div>
      </div>

      {err && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {err}
        </p>
      )}
      {open && (
        <>
          <section>
            <h4 className="mb-1 text-xs font-medium text-ink-500">
              <WithHelp id="data.validationStage">{t('validation.stages')}</WithHelp>
            </h4>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              {STAGES.map((s: Stage) => (
                <label key={s} className="text-xs">
                  <span className="mb-0.5 block text-ink-500">{t(`validation.stage.${s}`)}</span>
                  <Select
                    aria-label={t(`validation.stage.${s}`)}
                    options={policyOptions}
                    value={suite.policy[s]}
                    disabled={!canWrite}
                    onChange={(v) => update.mutate({ policy: { ...suite.policy, [s]: v as StagePolicy } })}
                  />
                </label>
              ))}
            </div>
          </section>
          <section className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-ink-500">{t('validation.scheduleLabel')}</span>
            <Select
              aria-label={t('validation.scheduleLabel')}
              className="w-36"
              disabled={!canWrite}
              value={suite.schedule.frequency}
              options={(['off', 'hourly', 'daily', 'weekly'] as const).map((f) => ({
                value: f,
                label: t(`validation.freq.${f}`),
              }))}
              onChange={(f) => schedule.mutate(f)}
            />
            {suite.schedule.next_run_at && (
              <span className="text-ink-500">{t('validation.nextRun', { when: formatDateTime(suite.schedule.next_run_at) })}</span>
            )}
          </section>
          <label className="flex items-center gap-2 text-xs" data-testid="quarantine-toggle">
            <Checkbox
              checked={!!suite.quarantine_enabled}
              disabled={!canWrite}
              aria-label={t('validation.quarantine.toggle')}
              onChange={(on) => update.mutate({ quarantine_enabled: on })}
            />
            <WithHelp id="data.quarantine">{t('validation.quarantine.toggle')}</WithHelp>
          </label>
          {suite.quarantine_enabled ? <QuarantinePanel suite={suite} canWrite={canWrite} workspaceId={suite.workspace_id} /> : null}
          {runId ? <RunResults runId={runId} /> : <p className="text-sm text-ink-500">{t('validation.noRunYet')}</p>}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="ghost"
              disabled={!canWrite}
              onClick={() => {
                setJson(JSON.stringify(suite.rules, null, 2));
                setEditing((e) => !e);
              }}
            >
              {t('validation.editRules')}
            </Button>
            <Button
              variant="ghost"
              disabled={!canWrite}
              onClick={() => update.mutate({ enabled: !suite.enabled })}
            >
              {suite.enabled ? t('validation.disable') : t('validation.enable')}
            </Button>
            <Button
              variant="ghost"
              disabled={!canWrite || remove.isPending}
              onClick={() => {
                ask({ kind: 'delete', name: suite.name, body: t('validation.confirmDelete', { name: suite.name }), onConfirm: () => remove.mutate() });
              }}
            >
              {t('validation.delete')}
            </Button>
          </div>
          {editing && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-2">
                {EXTRA_RULE_TYPES.map((kind) => (
                  <Button key={kind} variant="ghost" onClick={() => setJson((j) => addRuleTemplate(j, kind))}>
                    {t(`validation.addRule.${kind}`)}
                  </Button>
                ))}
              </div>
              <textarea
                className="input min-h-40 font-mono text-xs"
                aria-label={t('validation.editRules')}
                value={json}
                onChange={(e) => setJson(e.target.value)}
              />
              <Button
                variant="primary"
                onClick={() => {
                  try {
                    update.mutate({ rules: JSON.parse(json) as Record<string, unknown>[] });
                  } catch {
                    setErr(t('validation.badJson'));
                  }
                }}
              >
                {t('validation.saveRules')}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
    </>
  );
}

export function DataValidationPanel({ dataSourceId, canWrite }: { dataSourceId: string; canWrite: boolean }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const key = ['validation-suites', dataSourceId];
  const suites = useQuery({ queryKey: key, queryFn: () => datavalApi.suites(dataSourceId) });
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const suggest = useMutation({
    mutationFn: async () => {
      const s = await datavalApi.suggest(dataSourceId);
      const taken = new Set((suites.data ?? []).map((x) => x.name));
      let name = t('validation.suggestedName');
      for (let n = 2; taken.has(name); n += 1) name = `${t('validation.suggestedName')} ${n}`;
      return datavalApi.create(dataSourceId, { name, rules: s.rules });
    },
    onSuccess: refresh,
    onError: (e) => setSuggestError(errorMessage(e)),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm text-ink-500">
          <WithHelp id="data.validationSuite">{t('validation.intro')}</WithHelp>
        </p>
        <Button
          className="ml-auto"
          variant="primary"
          disabled={!canWrite || suggest.isPending}
          onClick={() => suggest.mutate()}
        >
          {suggest.isPending ? t('validation.suggesting') : t('validation.suggest')}
        </Button>
      </div>
      {canWrite ? <ValidationImportPanel dataSourceId={dataSourceId} onImported={refresh} /> : null}
      {suggestError && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {suggestError}
        </p>
      )}
      {suites.isPending && <p className="text-sm text-ink-500">{t('validation.loading')}</p>}
      {suites.error && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(suites.error)}
        </p>
      )}
      {suites.data && suites.data.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
          <h3 className="text-base font-semibold">{t('validation.emptyTitle')}</h3>
          <p className="mt-1 text-sm text-ink-500">{t('validation.emptyBody')}</p>
        </div>
      )}
      {suites.data?.map((s) => (
        <SuiteCard key={s.id} suite={s} canWrite={canWrite} onChanged={refresh} />
      ))}
    </div>
  );
}

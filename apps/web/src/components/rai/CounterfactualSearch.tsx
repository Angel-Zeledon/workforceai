/**
 * "What would have to change to get a different answer?": pick the goal, keep
 * some inputs fixed, and list the smallest changes that reach it. Used by the
 * model's Responsible AI tab and the what-if panel.
 */
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useMutation } from '@tanstack/react-query';
import { ArrowRight, Lock, Search } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import type { CounterfactualBody, CounterfactualResult, RaiGoal, Scalar } from '@/api/rai';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { Select } from '@/components/ui/Select';
import { show } from '@/components/whatif/whatifLogic';

type Op = 'at_least' | 'at_most' | 'about';

export interface CfFeature {
  name: string;
  changeable: boolean;
  blocked: 'protected' | 'id' | 'other' | null;
}

export interface CounterfactualSearchProps {
  task: 'classification' | 'regression';
  classes: string[] | null;
  features: CfFeature[];
  /** The row to change; null until one is picked. */
  row: Record<string, Scalar> | null;
  /** The model's answer for that row, to propose another class by default. */
  current?: Scalar;
  search: (body: Omit<CounterfactualBody, 'row'>) => Promise<CounterfactualResult>;
}

export function CounterfactualSearch({ task, classes, features, row, current, search }: CounterfactualSearchProps) {
  const { t } = useTranslation('rai');
  const id = useId();
  const isClass = task === 'classification';
  const other = (classes ?? []).filter((c) => c !== String(current ?? ''));
  const [cls, setCls] = useState('');
  const [op, setOp] = useState<Op>('at_least');
  const [num, setNum] = useState('');
  const [fixed, setFixed] = useState<string[]>([]);
  const [maxChanges, setMaxChanges] = useState('3');
  const wanted = cls || (other.length ? other[other.length - 1] : (classes?.[0] ?? ''));

  useEffect(() => {
    if (!isClass && num === '' && typeof current === 'number') setNum(String(Number(current.toPrecision(4))));
  }, [isClass, num, current]);

  const goal: RaiGoal | null = isClass
    ? wanted
      ? { class: wanted }
      : null
    : num.trim() !== '' && Number.isFinite(Number(num))
      ? { op, value: Number(num) }
      : null;

  const run = useMutation({
    mutationFn: () => search({ goal: goal as RaiGoal, immutable: fixed, max_changes: Number(maxChanges), count: 3 }),
  });
  const reset = () => run.reset();
  const toggle = (name: string, on: boolean) => {
    reset();
    setFixed((f) => (on ? [...f, name] : f.filter((x) => x !== name)));
  };
  const res = run.data;

  return (
    <div className="space-y-3" data-testid="counterfactual-search">
      <div className="grid gap-4 md:grid-cols-2">
        <fieldset>
          <legend className="mb-1.5 text-[12.5px] font-medium text-ink-700 dark:text-ink-300"><WithHelp id="analysis.cfFixed">{t('cf.fixedLegend')}</WithHelp></legend>
          <ul className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
            {features.map((f) => {
              const locked = !f.changeable;
              const on = locked || fixed.includes(f.name);
              return (
                <li key={f.name} className="flex flex-wrap items-center gap-2 text-[13px]">
                  <Checkbox checked={on} disabled={locked} onChange={(v) => toggle(f.name, v)} aria-label={t('cf.keepFixed', { feature: f.name })} />
                  <span className="text-ink-800 dark:text-ink-100">{f.name}</span>
                  {locked && (
                    <span className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
                      <Lock className="h-3 w-3" aria-hidden />
                      {t(`cf.blocked.${f.blocked ?? 'other'}`)}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </fieldset>
        <div className="space-y-3">
          {isClass ? (
            <div>
              <div className="mb-1 flex items-center gap-1">
              <label htmlFor={`${id}-goal`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
                {t('cf.wantedClass')}
              </label>
              <HelpTip id="analysis.cfWanted" />
              </div>
              <Select id={`${id}-goal`} value={wanted} options={(classes ?? []).map((c) => ({ value: c, label: c }))} onChange={(v) => { reset(); setCls(v); }} />
            </div>
          ) : (
            <div className="flex flex-wrap items-end gap-2">
              <div>
                <div className="mb-1 flex items-center gap-1">
                <label htmlFor={`${id}-op`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
                  {t('cf.wantedValue')}
                </label>
                <HelpTip id="analysis.cfWanted" />
                </div>
                <Select
                  id={`${id}-op`}
                  value={op}
                  options={[
                    { value: 'at_least', label: t('cf.atLeast') },
                    { value: 'at_most', label: t('cf.atMost') },
                    { value: 'about', label: t('cf.about') },
                  ]}
                  onChange={(v) => { reset(); setOp(v as Op); }}
                />
              </div>
              <input
                className="input w-32"
                type="number"
                inputMode="decimal"
                step="any"
                aria-label={t('cf.number')}
                value={num}
                onChange={(e) => { reset(); setNum(e.target.value); }}
              />
            </div>
          )}
          <div>
            <div className="mb-1 flex items-center gap-1">
            <label htmlFor={`${id}-max`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
              {t('cf.maxChanges')}
            </label>
            <HelpTip id="analysis.cfMaxChanges" />
            </div>
            <Select
              id={`${id}-max`}
              className="w-24"
              value={maxChanges}
              options={['1', '2', '3', '4', '5'].map((n) => ({ value: n, label: n }))}
              onChange={(v) => { reset(); setMaxChanges(v); }}
            />
          </div>
          <Button variant="primary" icon={Search} disabled={!row || !goal || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? t('cf.searching') : t('cf.find')}
          </Button>
          {!row && <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('cf.pickRow')}</p>}
        </div>
      </div>

      <div aria-live="polite">
        {run.isError && (
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        )}
        {res && <CounterfactualResults res={res} />}
      </div>
    </div>
  );
}

export function CounterfactualResults({ res }: { res: CounterfactualResult }) {
  const { t } = useTranslation('rai');
  if (res.already) {
    return (
      <p role="status" className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="cf-already">
        {t('cf.already')}
      </p>
    );
  }
  if (!res.found) {
    return (
      <p role="status" className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="cf-none">
        {res.truncated ? t('cf.noneTruncated') : t('cf.none')}
      </p>
    );
  }
  return (
    <div>
      <h4 className="text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('cf.found', { count: res.counterfactuals.length })}</h4>
      <ol className="mt-1.5 space-y-2" data-testid="cf-results">
        {res.counterfactuals.map((c, i) => (
          <li key={i} className="rounded-lg border border-[#ececef] px-3 py-2 text-[13px] text-ink-800 dark:border-ink-800 dark:text-ink-100">
            <ul className="space-y-0.5">
              {c.changes.map((ch) => (
                <li key={ch.feature} className="flex flex-wrap items-center gap-1.5" data-testid="cf-change">
                  <span className="font-medium">{ch.feature}</span>
                  <span className="font-mono text-ink-600 dark:text-ink-300">{show(ch.from) || t('cf.empty')}</span>
                  <ArrowRight className="h-3.5 w-3.5 text-ink-400" aria-hidden />
                  <span className="font-mono">{show(ch.to) || t('cf.empty')}</span>
                </li>
              ))}
            </ul>
            <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('cf.thenAnswer', { answer: show(c.prediction) })}</p>
          </li>
        ))}
      </ol>
      {res.truncated && <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('cf.truncated')}</p>}
      <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('cf.caveat')}</p>
    </div>
  );
}

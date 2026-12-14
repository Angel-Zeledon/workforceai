/**
 * "What if": pick a real test row or type values, move the sliders and watch the
 * model's answer change, see the main reasons, one feature against the answer,
 * and what would have to change to reach a different outcome. Everything is
 * computed on the server and nothing is saved.
 */
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';
import { Info, Lock, Lightbulb, RotateCcw, Search } from 'lucide-react';
import { useEffect, useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { parseApiError, errorMessage } from '@/api/errors';
import {
  whatifApi,
  type Scalar,
  type WhatIfChanges,
  type WhatIfFeature,
  type WhatIfGoal,
  type WhatIfMeta,
  type WhatIfRow,
  type WhatIfTarget,
} from '@/api/whatif';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ContributionBars } from '@/components/rai/ContributionBars';
import { CounterfactualSearch } from '@/components/rai/CounterfactualSearch';
import { Slider } from '@/components/ui/Slider';
import { formatNumber, formatPercent } from '@/i18n/format';
import { SensitivityChart } from './SensitivityChart';
import {
  DEBOUNCE_MS,
  defaultWantedClass,
  pickText,
  sameRow,
  show,
  sliderStep,
  typicalRow,
  useDebounced,
} from './whatifLogic';

const TYPICAL = '-1';

function targetKey(t: WhatIfTarget): string {
  return t.kind === 'trial' ? `trial:${t.runId}:${t.trialId}` : `deployment:${t.deploymentId}`;
}

export function WhatIfPanel({ target }: { target: WhatIfTarget }) {
  const { t } = useTranslation('runs');
  const key = targetKey(target);
  const meta = useQuery({
    queryKey: ['whatif', key, 'meta'],
    queryFn: () => whatifApi.meta(target),
    staleTime: 5 * 60_000,
    retry: false,
  });

  if (meta.isPending) {
    return (
      <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
        {t('whatif.loading')}
      </p>
    );
  }
  if (meta.isError) {
    const code = parseApiError(meta.error).code;
    const notForType = code === 'whatif_not_available_for_task';
    return (
      <Card>
        <p
          role={notForType ? 'status' : 'alert'}
          className={`flex items-start gap-2 text-[13px] ${notForType ? 'text-ink-700 dark:text-ink-200' : 'text-danger-600 dark:text-danger-400'}`}
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {errorMessage(meta.error)}
        </p>
      </Card>
    );
  }
  return <Explorer target={target} meta={meta.data} />;
}

function Explorer({ target, meta }: { target: WhatIfTarget; meta: WhatIfMeta }) {
  const { t } = useTranslation('runs');
  const key = targetKey(target);
  const typical = useMemo(() => typicalRow(meta), [meta]);
  const [start, setStart] = useState(meta.samples.length ? '0' : TYPICAL);
  const startRow = (s: string): WhatIfRow =>
    s === TYPICAL || !meta.samples[Number(s)] ? typical : { ...typical, ...meta.samples[Number(s)].values };
  const [row, setRow] = useState<WhatIfRow>(() => startRow(start));
  const settled = useDebounced(row, DEBOUNCE_MS);

  const pred = useQuery({
    queryKey: ['whatif', key, 'predict', settled],
    queryFn: () => whatifApi.predict(target, settled),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 60_000,
  });
  const pending = !sameRow(row, settled) || pred.isFetching;
  const p = pred.data;

  const pickStart = (s: string) => {
    setStart(s);
    setRow(startRow(s));
  };
  const set = (name: string, v: Scalar) => setRow((r) => ({ ...r, [name]: v }));
  const touched = !sameRow(row, startRow(start));
  const isClass = meta.task === 'classification';

  return (
    <div className="space-y-4">
      <div>
        <h3 className="flex items-center gap-1.5 text-[15px] font-semibold text-ink-900 dark:text-ink-50">
          {t('whatif.title')}
          <HelpTip id="runs.whatIf" />
        </h3>
        <p className="mt-0.5 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('whatif.lead')}</p>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card
          header={
            <>
              {t('whatif.values')}
              <Button
                variant="ghost"
                icon={RotateCcw}
                className="ml-auto"
                disabled={!touched}
                onClick={() => setRow(startRow(start))}
              >
                {t('whatif.reset')}
              </Button>
            </>
          }
        >
          <StartPicker meta={meta} value={start} onChange={pickStart} />
          <ul className="mt-3 space-y-3">
            {meta.features.map((f) => (
              <li key={f.name}>
                <FeatureControl feature={f} value={row[f.name] ?? null} onChange={(v) => set(f.name, v)} />
              </li>
            ))}
          </ul>
        </Card>

        <div className="space-y-4">
          <Card
            header={
              <>
                {t('whatif.result')}
                <span aria-live="polite" className="ml-auto text-[11.5px] font-normal text-ink-500 dark:text-ink-400">
                  {pending && t('whatif.updating')}
                </span>
              </>
            }
          >
            {pred.isError && !p ? (
              <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
                {errorMessage(pred.error)}
              </p>
            ) : p ? (
              <div className={pending ? 'opacity-70' : ''} data-testid="whatif-result">
                <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('whatif.predicts', { target: meta.target })}</p>
                <p className="mt-0.5 font-mono text-2xl font-semibold tabular-nums text-ink-900 dark:text-ink-50" data-testid="whatif-prediction">
                  {typeof p.prediction === 'number' ? formatNumber(p.prediction, { maximumSignificantDigits: 5 }) : show(p.prediction)}
                </p>
                {!isClass && meta.target_info.p05 !== undefined && meta.target_info.p95 !== undefined && (
                  <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">
                    {t('whatif.usualRange', {
                      low: formatNumber(meta.target_info.p05, { maximumSignificantDigits: 4 }),
                      high: formatNumber(meta.target_info.p95, { maximumSignificantDigits: 4 }),
                    })}
                  </p>
                )}
                {p.probabilities && (
                  <ul className="mt-2 space-y-1" aria-label={t('whatif.probabilities')}>
                    {Object.entries(p.probabilities)
                      .slice(0, 5)
                      .map(([cls, v]) => (
                        <li key={cls} className="flex items-center gap-2 text-[12.5px]">
                          <span className="w-24 shrink-0 truncate text-ink-700 dark:text-ink-200">{cls}</span>
                          <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                            <span className="block h-full rounded-full bg-accent-600" style={{ width: `${Math.round(v * 100)}%` }} />
                          </span>
                          <span className="w-12 text-right font-mono tabular-nums">{formatPercent(v, 0)}</span>
                        </li>
                      ))}
                  </ul>
                )}
                <Reasons reasons={p.reasons} isClass={isClass} predicted={show(p.prediction)} />
              </div>
            ) : (
              <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('whatif.updating')}</p>
            )}
          </Card>

          <SensitivityCard target={target} meta={meta} row={settled} predicted={p?.prediction ?? null} />
        </div>
      </div>

      <ChangesCard target={target} meta={meta} row={settled} predicted={p?.prediction ?? null} />
      <ExplainCard target={target} meta={meta} row={settled} predicted={p?.prediction ?? null} />
      <CounterfactualCard target={target} meta={meta} row={settled} predicted={p?.prediction ?? null} />
    </div>
  );
}

function StartPicker({ meta, value, onChange }: { meta: WhatIfMeta; value: string; onChange: (v: string) => void }) {
  const { t } = useTranslation('runs');
  const id = useId();
  const options = [
    ...meta.samples.map((s, i) => ({
      value: String(i),
      label: t('whatif.sampleRow', { n: i + 1, actual: show(s.actual) }),
    })),
    { value: TYPICAL, label: t('whatif.typicalRow') },
  ];
  return (
    <div>
      <span className="inline-flex items-center gap-1"><label htmlFor={id} className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
        {t('whatif.startFrom')}</label><HelpTip id="runs.whatIfTypical" /></span>
      <Select id={id} options={options} value={value} onChange={onChange} />
    </div>
  );
}

function FeatureControl({ feature: f, value, onChange }: { feature: WhatIfFeature; value: Scalar; onChange: (v: Scalar) => void }) {
  const { t } = useTranslation('runs');
  const id = useId();
  const locked = !f.changeable ? f.blocked : null;
  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center gap-1.5">
        <label htmlFor={id} className="text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
          {f.name}
        </label>
        {locked && (
          <span className="inline-flex items-center gap-1 rounded-full bg-ink-100 px-1.5 py-0.5 text-[10.5px] text-ink-600 dark:bg-ink-800 dark:text-ink-300">
            <Lock className="h-3 w-3" aria-hidden />
            {t(`whatif.blocked.${locked}`)}
          </span>
        )}
        {locked === 'protected' && <HelpTip id="runs.whatIfProtected" />}
      </div>
      {f.kind === 'number' && f.min !== undefined && f.max !== undefined ? (
        <div id={id}>
          <Slider
            min={f.min}
            max={f.max}
            step={sliderStep(f)}
            integer={f.integer}
            allowOutOfRange
            value={typeof value === 'number' ? value : null}
            onChange={onChange}
            aria-label={f.name}
          />
        </div>
      ) : f.kind === 'choice' ? (
        <Select
          id={id}
          value={String(value ?? '')}
          options={(f.choices ?? []).map((c) => ({ value: String(c), label: typeof c === 'boolean' ? (c ? t('whatif.yes') : t('whatif.no')) : String(c) }))}
          onChange={(v) => onChange(typeof f.choices?.[0] === 'boolean' ? v === 'true' : v)}
        />
      ) : (
        <p id={id} className="font-mono text-[12.5px] text-ink-600 dark:text-ink-300">
          {show(value) || t('whatif.empty')}
        </p>
      )}
    </div>
  );
}

function Reasons({ reasons, isClass, predicted }: { reasons: Array<{ feature: string; value: Scalar; effect: number }>; isClass: boolean; predicted: string }) {
  const { t } = useTranslation('runs');
  if (reasons.length === 0) return null;
  const max = Math.max(...reasons.map((r) => Math.abs(r.effect))) || 1;
  return (
    <div className="mt-3 border-t border-[#f1f1f3] pt-2.5 dark:border-ink-800">
      <h4 className="flex items-center gap-1 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">
        {t('whatif.reasons')}
        <HelpTip id="runs.whatIfReasons" />
      </h4>
      <ul className="mt-1.5 space-y-1">
        {reasons.map((r) => {
          const up = r.effect > 0;
          const word = isClass
            ? t(up ? 'whatif.reasonToward' : 'whatif.reasonAway', { cls: predicted })
            : t(up ? 'whatif.reasonRaises' : 'whatif.reasonLowers');
          return (
            <li key={r.feature} className="text-[12.5px]" data-testid="whatif-reason">
              <div className="flex items-baseline justify-between gap-2">
                <span className="min-w-0 truncate text-ink-800 dark:text-ink-100">
                  <span className="font-medium">{r.feature}</span> = <span className="font-mono">{show(r.value) || t('whatif.empty')}</span>
                </span>
                <span className="shrink-0 text-ink-500 dark:text-ink-400">{word}</span>
              </div>
              <span className="mt-0.5 block h-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                <span
                  className={`block h-full rounded-full ${up ? 'bg-accent-600' : 'bg-ink-400 dark:bg-ink-500'}`}
                  style={{ width: `${Math.max(4, Math.round((Math.abs(r.effect) / max) * 100))}%` }}
                />
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function SensitivityCard({ target, meta, row, predicted }: { target: WhatIfTarget; meta: WhatIfMeta; row: WhatIfRow; predicted: Scalar }) {
  const { t } = useTranslation('runs');
  const id = useId();
  const usable = meta.features.filter((f) => f.kind !== 'other');
  const [feature, setFeature] = useState(usable[0]?.name ?? '');
  const [cls, setCls] = useState<string>('');
  const wanted = meta.task === 'classification' ? cls || (predicted !== null ? String(predicted) : '') : '';
  const settled = useDebounced(row, DEBOUNCE_MS);
  const line = useQuery({
    queryKey: ['whatif', targetKey(target), 'line', feature, wanted, settled],
    queryFn: () => whatifApi.sensitivity(target, settled, feature, wanted || undefined),
    enabled: !!feature,
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 60_000,
  });
  return (
    <Card
      header={
        <>
          {t('whatif.sensitivity')}
          <HelpTip id="runs.whatIfSensitivity" />
        </>
      }
    >
      <div className="mb-2 flex flex-wrap items-end gap-3">
        <div className="min-w-[10rem] flex-1">
          <div className="flex items-center gap-1">
            <label htmlFor={id} className="mb-1 block text-[12px] text-ink-600 dark:text-ink-300">
            {t('whatif.vary')}
          </label>
            <HelpTip id="data.wiVary" />
          </div>
          <Select id={id} value={feature} options={usable.map((f) => ({ value: f.name, label: f.name }))} onChange={setFeature} />
        </div>
        {meta.task === 'classification' && meta.classes && (
          <div className="min-w-[8rem]">
            <div className="flex items-center gap-1">
              <label htmlFor={`${id}-c`} className="mb-1 block text-[12px] text-ink-600 dark:text-ink-300">
              {t('whatif.showClass')}
            </label>
              <HelpTip id="data.wiClass" />
            </div>
            <Select id={`${id}-c`} value={wanted} options={meta.classes.map((c) => ({ value: c, label: c }))} onChange={setCls} />
          </div>
        )}
      </div>
      {line.isError && !line.data ? (
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {errorMessage(line.error)}
        </p>
      ) : line.data ? (
        <SensitivityChart data={line.data} probability={meta.task === 'classification'} />
      ) : (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('whatif.updating')}</p>
      )}
    </Card>
  );
}

type Op = 'at_least' | 'at_most' | 'about';

function ChangesCard({ target, meta, row, predicted }: { target: WhatIfTarget; meta: WhatIfMeta; row: WhatIfRow; predicted: Scalar }) {
  const { t } = useTranslation('runs');
  const id = useId();
  const max = meta.limits.max_change_features;
  const [marked, setMarked] = useState<string[]>([]);
  const [cls, setCls] = useState<string>('');
  const [op, setOp] = useState<Op>('at_least');
  const [num, setNum] = useState<string>('');
  const isClass = meta.task === 'classification';
  const wanted = cls || (isClass ? defaultWantedClass(meta, predicted) : '');
  useEffect(() => {
    if (!isClass && num === '' && typeof predicted === 'number') setNum(String(Number(predicted.toPrecision(4))));
  }, [isClass, num, predicted]);

  const goal: WhatIfGoal | null = isClass
    ? wanted
      ? { class: wanted }
      : null
    : num.trim() !== '' && Number.isFinite(Number(num))
      ? { op, value: Number(num) }
      : null;

  const search = useMutation({
    mutationFn: () => whatifApi.changes(target, row, marked, goal as WhatIfGoal),
  });
  const toggle = (name: string, on: boolean) => {
    search.reset();
    setMarked((m) => (on ? [...m, name] : m.filter((x) => x !== name)));
  };
  const res: WhatIfChanges | undefined = search.data;

  return (
    <Card
      header={
        <>
          {t('whatif.changes.title')}
          <HelpTip id="runs.whatIfChangeable" />
        </>
      }
    >
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('whatif.changes.lead', { max })}</p>
      <div className="grid gap-4 md:grid-cols-2">
        <fieldset>
          <legend className="mb-1.5 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">{t('whatif.changes.mayChange', { max })}</legend>
          <ul className="space-y-1.5">
            {meta.features.map((f) => {
              const on = marked.includes(f.name);
              const lockedReason = !f.changeable ? t(`whatif.blocked.${f.blocked ?? 'other'}`) : null;
              const full = !on && marked.length >= max;
              return (
                <li key={f.name} className="flex items-center gap-2 text-[13px]">
                  <Checkbox
                    checked={on}
                    disabled={!f.changeable || full}
                    onChange={(v) => toggle(f.name, v)}
                    aria-label={f.name}
                    aria-describedby={lockedReason ? `${id}-${f.name}` : undefined}
                  />
                  <span className={f.changeable ? 'text-ink-800 dark:text-ink-100' : 'text-ink-400 dark:text-ink-500'}>{f.name}</span>
                  {lockedReason && (
                    <span id={`${id}-${f.name}`} className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
                      <Lock className="h-3 w-3" aria-hidden />
                      {lockedReason}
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
              <div className="flex items-center gap-1">
                <label htmlFor={`${id}-goal`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
                {t('whatif.changes.wantedClass')}
              </label>
                <HelpTip id="data.wiWantedClass" />
              </div>
              <Select
                id={`${id}-goal`}
                value={wanted}
                options={(meta.classes ?? []).map((c) => ({ value: c, label: c }))}
                onChange={(v) => {
                  search.reset();
                  setCls(v);
                }}
              />
            </div>
          ) : (
            <div className="flex flex-wrap items-end gap-2">
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor={`${id}-op`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
                  {t('whatif.changes.wantedValue')}
                </label>
                  <HelpTip id="data.wiWantedValue" />
                </div>
                <Select
                  id={`${id}-op`}
                  value={op}
                  options={[
                    { value: 'at_least', label: t('whatif.changes.atLeast') },
                    { value: 'at_most', label: t('whatif.changes.atMost') },
                    { value: 'about', label: t('whatif.changes.about') },
                  ]}
                  onChange={(v) => {
                    search.reset();
                    setOp(v as Op);
                  }}
                />
              </div>
              <input
                className="input w-32"
                type="number"
                inputMode="decimal"
                step="any"
                aria-label={t('whatif.changes.number')}
                value={num}
                onChange={(e) => {
                  search.reset();
                  setNum(e.target.value);
                }}
              />
            </div>
          )}
          <Button
            variant="primary"
            icon={Search}
            disabled={marked.length === 0 || !goal || search.isPending}
            onClick={() => search.mutate()}
          >
            {search.isPending ? t('whatif.changes.searching') : t('whatif.changes.find')}
          </Button>
          {marked.length === 0 && <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('whatif.changes.markOne')}</p>}
        </div>
      </div>

      <div aria-live="polite" className="mt-3">
        {search.isError && (
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
            {errorMessage(search.error)}
          </p>
        )}
        {res && <ChangesResult res={res} />}
      </div>
    </Card>
  );
}

function ChangesResult({ res }: { res: WhatIfChanges }) {
  const { t } = useTranslation('runs');
  if (res.already) {
    return (
      <p role="status" className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="whatif-already">
        {t('whatif.changes.already')}
      </p>
    );
  }
  if (!res.found) {
    return (
      <p role="status" className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="whatif-none">
        {res.truncated ? t('whatif.changes.noneTruncated') : t('whatif.changes.none')}
      </p>
    );
  }
  return (
    <div>
      <h4 className="text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('whatif.changes.found', { count: res.suggestions.length })}</h4>
      <ol className="mt-1.5 space-y-2" data-testid="whatif-suggestions">
        {res.suggestions.map((s, i) => (
          <li key={i} className="rounded-lg border border-[#ececef] px-3 py-2 text-[13px] text-ink-800 dark:border-ink-800 dark:text-ink-100">
            {pickText(s.text)}
          </li>
        ))}
      </ol>
      {res.truncated && <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('whatif.changes.truncated')}</p>}
      <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('whatif.changes.caveat')}</p>
    </div>
  );
}

/** Why the model gives this answer for the current values (nothing is saved). */
function ExplainCard({ target, meta, row, predicted }: { target: WhatIfTarget; meta: WhatIfMeta; row: WhatIfRow; predicted: Scalar }) {
  const { t } = useTranslation('rai');
  const isClass = meta.task === 'classification';
  const [cls, setCls] = useState('');
  const wanted = isClass ? cls || (predicted !== null ? String(predicted) : (meta.classes?.[0] ?? '')) : '';
  const explain = useMutation({ mutationFn: () => whatifApi.explain(target, row, wanted || undefined) });
  const reset = explain.reset;
  useEffect(() => {
    reset();
  }, [row, wanted, reset]);
  return (
    <Card header={t('whatifExplain.title')}>
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('whatifExplain.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        {isClass && meta.classes && (
          <div className="min-w-[8rem]">
            <div className="flex items-center gap-1">
              <label htmlFor="whatif-explain-class" className="mb-1 block text-[12px] text-ink-600 dark:text-ink-300">
              {t('whatifExplain.forClass')}
            </label>
              <HelpTip id="data.wiClass" />
            </div>
            <Select id="whatif-explain-class" value={wanted} options={meta.classes.map((c) => ({ value: c, label: c }))} onChange={setCls} />
          </div>
        )}
        <Button variant="primary" icon={Lightbulb} disabled={explain.isPending} onClick={() => explain.mutate()}>
          {explain.isPending ? t('whatifExplain.working') : t('whatifExplain.run')}
        </Button>
      </div>
      <div aria-live="polite" className="mt-3">
        {explain.isError && (
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
            {errorMessage(explain.error)}
          </p>
        )}
        {explain.data && <ContributionBars item={explain.data} probability={isClass} />}
      </div>
    </Card>
  );
}

/** Counterfactual examples for the current values. */
function CounterfactualCard({ target, meta, row, predicted }: { target: WhatIfTarget; meta: WhatIfMeta; row: WhatIfRow; predicted: Scalar }) {
  const { t } = useTranslation('rai');
  return (
    <Card header={t('whatifCf.title')}>
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('whatifCf.lead')}</p>
      <CounterfactualSearch
        task={meta.task}
        classes={meta.classes}
        features={meta.features.map((f) => ({ name: f.name, changeable: f.changeable, blocked: f.blocked }))}
        row={row}
        current={predicted}
        search={(body) => whatifApi.counterfactuals(target, { row, ...body })}
      />
    </Card>
  );
}

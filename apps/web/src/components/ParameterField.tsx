import { RotateCcw } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { ModelParameterCard, ParameterEffect } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { useHyperparamLocalizer } from '@/i18n/hyperparams';
import { Select } from '@/components/ui/Select';
import { Slider } from '@/components/ui/Slider';
import { Switch } from '@/components/ui/Switch';
import { formatLiteral, parseLiteral, sameValue } from './AlgorithmsStep.helpers';

export interface ParameterFieldProps {
  param: ModelParameterCard;
  /** Current override; meaningful only when `hasValue`. */
  value: unknown;
  hasValue: boolean;
  /** `{ set: false }` clears the override (back to the default). */
  onChange: (next: { set: true; value: unknown } | { set: false }) => void;
  error?: string | null;
  /** Key of this parameter in the `hyperparams` catalogue (`modelParamKey`);
   *  without it the help always shows the server's English. */
  helpKey?: string | null;
}

const inputCls =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

/** Python's `None`: a code literal (users may type it back), so never translated. */
const PY_NONE = 'None';

function defaultLabel(p: ModelParameterCard, t: TFunction<'experiments'>): string {
  const v = p.default;
  if (v === null || v === undefined) return PY_NONE;
  if (p.kind === 'bool') return v ? t('parameterField.boolOn') : t('parameterField.boolOff');
  return typeof v === 'string' ? v : JSON.stringify(v);
}

function hintSuffix(p: ModelParameterCard, t: TFunction<'experiments'>): string | null {
  const parts: string[] = [];
  const numeric = p.kind === 'int' || p.kind === 'float' || p.kind === 'unknown';
  if (numeric && p.minimum !== null && p.maximum !== null) {
    parts.push(t('parameterField.hintRange', { min: p.minimum, max: p.maximum }));
  }
  if (p.kind !== 'enum') parts.push(t('parameterField.hintDefault', { value: defaultLabel(p, t) }));
  return parts.length ? parts.join(' · ') : null;
}

export function ParameterField({ param, value, hasValue, onChange, error, helpKey }: ParameterFieldProps) {
  const { t } = useTranslation('experiments');
  const localize = useHyperparamLocalizer();
  const current = hasValue ? value : param.default;
  const commit = (v: unknown) =>
    sameValue(v, param.default) ? onChange({ set: false }) : onChange({ set: true, value: v });
  const clear = () => onChange({ set: false });

  const suffix = hintSuffix(param, t);
  const description = suffix;
  const bounded =
    (param.kind === 'int' || param.kind === 'float') &&
    param.minimum !== null &&
    param.maximum !== null;

  let control;
  if (param.kind === 'bool') {
    control = <Switch checked={Boolean(current)} onChange={commit} aria-label={param.name} />;
  } else if (param.kind === 'enum' && param.choices) {
    const keyOf = (v: unknown) => JSON.stringify(v ?? null);
    const labelOf = (v: unknown) =>
      v === null || v === undefined ? PY_NONE : typeof v === 'string' ? v : JSON.stringify(v);
    const choices = param.choices.filter((c) => !sameValue(c, param.default));
    const options = [
      {
        value: keyOf(param.default),
        label: t('parameterField.defaultOption', { value: labelOf(param.default) }),
      },
      ...choices.map((c) => ({ value: keyOf(c), label: labelOf(c) })),
    ];
    control = (
      <Select
        aria-label={param.name}
        options={options}
        value={keyOf(current)}
        onChange={(k) => commit(JSON.parse(k))}
      />
    );
  } else if (bounded) {
    // A non-numeric default (e.g. None) means "unset" until the user picks a number.
    const num =
      hasValue && typeof value === 'number'
        ? value
        : typeof param.default === 'number' && !hasValue
          ? param.default
          : null;
    const span = (param.maximum as number) - (param.minimum as number);
    control = (
      <Slider
        aria-label={param.name}
        min={param.minimum as number}
        max={param.maximum as number}
        step={param.kind === 'int' ? 1 : span > 0 ? span / 100 : 0.01}
        integer={param.kind === 'int'}
        allowOutOfRange
        value={num}
        placeholder={defaultLabel(param, t)}
        onChange={commit}
        onClear={clear}
      />
    );
  } else if (param.kind === 'int' || param.kind === 'float') {
    control = (
      <NumberBox
        param={param}
        current={hasValue ? value : undefined}
        onCommit={(v) => (v === undefined ? clear() : commit(v))}
      />
    );
  } else {
    control = (
      <LiteralBox
        param={param}
        current={current}
        onCommit={(v) => (v === undefined ? clear() : commit(v))}
        onPick={commit}
      />
    );
  }

  return (
    <div className="grid grid-cols-1 items-center gap-x-3.5 gap-y-[3px] py-2 sm:grid-cols-[150px_1fr]">
      <span className="flex items-center gap-1.5">
        <span className="break-all font-mono text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          {param.name}
        </span>
        <InfoTooltip label={t('parameterField.aboutAria', { name: param.name })}>
          <ParameterHelp param={localize(param, helpKey)} />
        </InfoTooltip>
      </span>
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">{control}</div>
        {hasValue && (
          <button
            type="button"
            aria-label={t('parameterField.resetAria', { name: param.name })}
            title={t('parameterField.resetTitle')}
            onClick={clear}
            className="shrink-0 rounded p-[5px] text-ink-500 dark:text-ink-400 hover:bg-ink-100 hover:text-ink-800 dark:hover:bg-ink-800 dark:hover:text-ink-100"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden />
          </button>
        )}
      </div>
      {description && <p className="text-xs text-ink-500 dark:text-ink-400 sm:col-start-2">{description}</p>}
      {error && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-500 sm:col-start-2"
        >
          {error}
        </p>
      )}
    </div>
  );
}

function EffectSection({ effect }: { effect: ParameterEffect }) {
  const { t } = useTranslation('experiments');
  return (
    <>
      <EffectBody effect={effect} />
      {effect.condition && (
        <p className="mt-2 text-ink-500 dark:text-ink-400">
          {t('parameterField.help.onlyWhen', { condition: effect.condition })}
        </p>
      )}
    </>
  );
}

function EffectBody({ effect }: { effect: ParameterEffect }) {
  const { t } = useTranslation('experiments');
  switch (effect.kind) {
    case 'numeric':
      return (
        <Section title={t('parameterField.help.effectTitle')}>
          <p>
            <strong className="font-semibold">{t('parameterField.help.increasing')}</strong>{' '}
            {effect.increase}
          </p>
          <p className="mt-1">
            <strong className="font-semibold">{t('parameterField.help.decreasing')}</strong>{' '}
            {effect.decrease}
          </p>
        </Section>
      );
    case 'choice':
      return (
        <Section title={t('parameterField.help.optionsTitle')}>
          <ul className="space-y-1">
            {Object.entries(effect.options).map(([value, meaning]) => (
              <li key={value}>
                <code className="font-mono font-semibold">{value}</code>: {meaning}
              </li>
            ))}
          </ul>
        </Section>
      );
    case 'toggle':
      return (
        <Section title={t('parameterField.help.toggleTitle')}>
          <p>
            <strong className="font-semibold">{t('parameterField.help.on')}</strong> {effect.on}
          </p>
          <p className="mt-1">
            <strong className="font-semibold">{t('parameterField.help.off')}</strong> {effect.off}
          </p>
        </Section>
      );
    case 'note':
      return (
        <Section title={t('parameterField.help.noteTitle')}>
          <p>{effect.text}</p>
        </Section>
      );
  }
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-2 first:mt-0">
      <div className="text-[10.5px] font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
        {title}
      </div>
      <div>{children}</div>
    </div>
  );
}

/** Tooltip body: what it is, the allowed/suggested range, and what moving it does.
 *  The descriptions come from the engine (`describe_model`) in English; the
 *  caller swaps in the `hyperparams` catalogue text for other languages. */
function ParameterHelp({ param }: { param: ModelParameterCard }) {
  const { t } = useTranslation('experiments');
  const what = param.long_description || param.description;
  const suggested =
    param.minimum !== null && param.maximum !== null
      ? t('parameterField.help.suggested', { min: param.minimum, max: param.maximum })
      : null;
  const rangeLines = [
    param.valid_range ? t('parameterField.help.allowed', { range: param.valid_range }) : null,
    suggested,
    t('parameterField.help.default', { value: defaultLabel(param, t) }),
  ].filter((l): l is string => Boolean(l));
  return (
    <>
      {what && <Section title={t('parameterField.help.whatTitle')}>{what}</Section>}
      <Section title={t('parameterField.help.rangeTitle')}>
        {rangeLines.map((l) => (
          <div key={l}>{l}</div>
        ))}
      </Section>
      {param.effect && <EffectSection effect={param.effect} />}
    </>
  );
}

function NumberBox({
  param,
  current,
  onCommit,
}: {
  param: ModelParameterCard;
  current: unknown;
  onCommit: (v: number | undefined) => void;
}) {
  const { t } = useTranslation('experiments');
  const [text, setText] = useState(current === undefined ? '' : String(current));
  useEffect(() => setText(current === undefined ? '' : String(current)), [current]);
  return (
    <input
      type="number"
      aria-label={param.name}
      className={inputCls}
      placeholder={defaultLabel(param, t)}
      min={param.minimum ?? undefined}
      max={param.maximum ?? undefined}
      step={param.kind === 'int' ? 1 : 'any'}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const n = Number(text);
        if (text.trim() === '' || !Number.isFinite(n)) {
          setText('');
          if (current !== undefined) onCommit(undefined);
        } else if (String(current) !== text) {
          onCommit(param.kind === 'int' ? Math.round(n) : n);
        }
      }}
    />
  );
}

/** Text box for `str` (kept verbatim) and `unknown` (JSON literal) kinds. */
function LiteralBox({
  param,
  current,
  onCommit,
  onPick,
}: {
  param: ModelParameterCard;
  current: unknown;
  onCommit: (v: unknown) => void;
  onPick: (v: unknown) => void;
}) {
  const { t } = useTranslation('experiments');
  const listId = useId();
  const [text, setText] = useState(formatLiteral(current));
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    setText(formatLiteral(current));
    setTouched(false);
  }, [current]);
  const isStr = param.kind === 'str';
  return (
    <>
      <input
        type="text"
        aria-label={param.name}
        className={`${inputCls} font-mono`}
        placeholder={defaultLabel(param, t)}
        list={param.choices?.length ? listId : undefined}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setTouched(true);
        }}
        onBlur={() => {
          if (!touched) return;
          setTouched(false);
          if (text.trim() === '') onCommit(undefined);
          else onCommit(isStr ? text : parseLiteral(text));
        }}
      />
      {param.choices && param.choices.length > 0 && (
        <>
          <datalist id={listId}>
            {param.choices.map((c) => (
              <option key={JSON.stringify(c)} value={formatLiteral(c)} />
            ))}
          </datalist>
          <ul
            aria-label={t('parameterField.suggestionsAria', { name: param.name })}
            className="mt-1.5 flex flex-wrap gap-1.5"
          >
            {param.choices.map((c) => (
              <li key={JSON.stringify(c)}>
                <button
                  type="button"
                  onClick={() => onPick(c)}
                  className="rounded-md border border-ink-200 px-1.5 py-0.5 font-mono text-[11.5px] text-ink-600 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-300 dark:hover:bg-ink-800"
                >
                  {c === null ? PY_NONE : formatLiteral(c)}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

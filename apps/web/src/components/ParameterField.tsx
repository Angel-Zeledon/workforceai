import { useEffect, useState } from 'react';
import type { ModelParameterCard } from '@/api/types';
import { Select } from '@/components/ui/Select';
import { Slider } from '@/components/ui/Slider';
import { Switch } from '@/components/ui/Switch';
import { formatLiteral, parseLiteral, sameValue } from './AlgorithmsStep.helpers';

export interface ParameterFieldProps {
  param: ModelParameterCard;
  /** Current override, or `undefined` when the user has not changed it. */
  value: unknown;
  hasValue: boolean;
  /** `undefined` clears the override (back to the default). */
  onChange: (next: { set: true; value: unknown } | { set: false }) => void;
  error?: string | null;
}

const inputCls =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

function describeRange(p: ModelParameterCard): string | null {
  if (p.kind !== 'int' && p.kind !== 'float') return null;
  if (p.minimum !== null && p.maximum !== null) return `range ${p.minimum}–${p.maximum}`;
  return null;
}

function defaultLabel(v: unknown): string {
  if (v === null || v === undefined) return 'None';
  return typeof v === 'string' ? v : JSON.stringify(v);
}

export function ParameterField({ param, value, hasValue, onChange, error }: ParameterFieldProps) {
  const current = hasValue ? value : param.default;
  const commit = (v: unknown) =>
    sameValue(v, param.default) ? onChange({ set: false }) : onChange({ set: true, value: v });

  const suffix = [describeRange(param), `default ${defaultLabel(param.default)}`]
    .filter(Boolean)
    .join(' · ');
  const known = param.kind === 'int' || param.kind === 'float';
  const description = [param.description, known ? suffix : null].filter(Boolean).join(' · ');

  let control;
  if (param.kind === 'bool') {
    control = (
      <Switch checked={Boolean(current)} onChange={commit} aria-label={param.name} />
    );
  } else if (param.kind === 'enum' && param.choices) {
    const keyOf = (v: unknown) => JSON.stringify(v ?? null);
    const choices = param.choices.filter((c) => !sameValue(c, param.default));
    const options = [
      { value: keyOf(param.default), label: `${defaultLabel(param.default)} · default` },
      ...choices.map((c) => ({ value: keyOf(c), label: defaultLabel(c) })),
    ];
    control = (
      <Select
        aria-label={param.name}
        options={options}
        value={keyOf(current)}
        onChange={(k) => commit(JSON.parse(k))}
      />
    );
  } else if (
    (param.kind === 'int' || param.kind === 'float') &&
    param.minimum !== null &&
    param.maximum !== null
  ) {
    const num = typeof current === 'number' ? current : param.minimum;
    const span = param.maximum - param.minimum;
    control = (
      <Slider
        aria-label={param.name}
        min={param.minimum}
        max={param.maximum}
        step={param.kind === 'int' ? 1 : span > 0 ? span / 100 : 0.01}
        integer={param.kind === 'int'}
        allowOutOfRange
        value={num}
        onChange={commit}
      />
    );
  } else if (param.kind === 'int' || param.kind === 'float') {
    control = (
      <NumberBox
        param={param}
        current={hasValue ? value : undefined}
        onCommit={(v) => (v === undefined ? onChange({ set: false }) : commit(v))}
      />
    );
  } else {
    control = (
      <LiteralBox
        param={param}
        current={current}
        onCommit={(v) => (v === undefined ? onChange({ set: false }) : commit(v))}
      />
    );
  }

  return (
    <div className="grid grid-cols-1 items-center gap-x-3.5 gap-y-[3px] py-2 sm:grid-cols-[150px_1fr]">
      <span className="break-all font-mono text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
        {param.name}
      </span>
      <div>{control}</div>
      {description && (
        <p className="text-xs text-ink-400 sm:col-start-2">{description}</p>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger-600 sm:col-start-2">
          {error}
        </p>
      )}
    </div>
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
  const [text, setText] = useState(current === undefined ? '' : String(current));
  useEffect(() => setText(current === undefined ? '' : String(current)), [current]);
  return (
    <input
      type="number"
      aria-label={param.name}
      className={inputCls}
      placeholder={param.default === null ? 'default' : String(param.default)}
      min={param.minimum ?? undefined}
      max={param.maximum ?? undefined}
      step={param.kind === 'int' ? 1 : 'any'}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const n = Number(text);
        if (text.trim() === '' || !Number.isFinite(n)) {
          setText('');
          onCommit(undefined);
        } else {
          onCommit(param.kind === 'int' ? Math.round(n) : n);
        }
      }}
    />
  );
}

function LiteralBox({
  param,
  current,
  onCommit,
}: {
  param: ModelParameterCard;
  current: unknown;
  onCommit: (v: unknown) => void;
}) {
  const [text, setText] = useState(formatLiteral(current));
  useEffect(() => setText(formatLiteral(current)), [current]);
  const listId = param.choices?.length ? `choices-${param.name}` : undefined;
  return (
    <>
      <input
        type="text"
        aria-label={param.name}
        className={`${inputCls} font-mono`}
        placeholder={param.default === null || param.default === undefined ? 'None' : undefined}
        list={listId}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          if (text.trim() === '') onCommit(param.default ?? null);
          else onCommit(parseLiteral(text));
        }}
      />
      {listId && (
        <datalist id={listId}>
          {param.choices!.map((c) => (
            <option key={JSON.stringify(c)} value={formatLiteral(c)} />
          ))}
        </datalist>
      )}
    </>
  );
}

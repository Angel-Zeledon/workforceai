/**
 * Editable search space: one row per setting with its range (or choices), log scale and an optional
 * "only when" condition, with inline validation. Used by the Optimization form (free editing) and,
 * in `rangesOnly` mode, by the Tune dialog and the Algorithms step, where the settings belong to the
 * model: only their ranges can change, or a setting be left out of the search.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import type { HpoParam } from '@/api/types';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { parseBound, parseChoices, validateSpace, type SpaceErrorCode } from './hpoSpace';

const FIELD =
  'w-full rounded-md border border-ink-200 bg-white px-2 py-1.5 text-sm dark:border-ink-700 dark:bg-ink-900';

export interface HpoSpaceEditorProps {
  space: HpoParam[];
  onChange: (next: HpoParam[]) => void;
  /** Model settings: names and types are fixed, nothing can be added. */
  rangesOnly?: boolean;
  /** Accessible group name; defaults to "Settings to search". */
  legend?: string;
}

function BoundBox({
  label,
  help,
  value,
  onChange,
  invalid,
  describedBy,
}: {
  label: string;
  help: HelpId;
  value: number | undefined;
  onChange: (n: number | undefined) => void;
  invalid: boolean;
  describedBy?: string;
}) {
  // Typing "1e-" or "-" must not be overwritten by the parsed value, so the text is kept locally
  // until the box loses focus.
  const [text, setText] = useState<string | null>(null);
  return (
    <HelpLabel help={help} label={label} className="text-xs">
      <input
        type="number"
        step="any"
        className={FIELD}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? describedBy : undefined}
        value={text ?? (value === undefined ? '' : String(value))}
        onChange={(e) => {
          setText(e.target.value);
          onChange(parseBound(e.target.value));
        }}
        onBlur={() => setText(null)}
      />
    </HelpLabel>
  );
}

function ChoicesBox({
  value,
  onChange,
  label,
  invalid,
  describedBy,
}: {
  value: (string | number | boolean)[];
  onChange: (c: (string | number)[]) => void;
  label: string;
  invalid: boolean;
  describedBy?: string;
}) {
  const [text, setText] = useState(value.join(', '));
  return (
    <HelpLabel help="analysis.hpoChoices" label={label} className="text-xs">
      <input
        className={FIELD}
        value={text}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? describedBy : undefined}
        onChange={(e) => {
          setText(e.target.value);
          onChange(parseChoices(e.target.value));
        }}
      />
    </HelpLabel>
  );
}

function ParamRow({
  param,
  others,
  errors,
  rangesOnly,
  onChange,
  onRemove,
}: {
  param: HpoParam;
  others: string[];
  errors: SpaceErrorCode[];
  rangesOnly: boolean;
  onChange: (p: HpoParam) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('hpo');
  const errId = useId();
  const numeric = param.type === 'float' || param.type === 'int';
  const boundsBad = errors.some((c) => c === 'number' || c === 'order' || c === 'integer' || c === 'log');
  return (
    <li className="grid grid-cols-12 items-end gap-2 rounded-md border border-ink-100 p-2 dark:border-ink-800">
      {rangesOnly ? (
        <div className="col-span-12 flex items-center justify-between gap-2 text-sm sm:col-span-3 sm:block">
          <span className="font-medium">{param.name}</span>
          <span className="ml-2 text-xs text-ink-500 sm:ml-0 sm:block">{t(`dialog.types.${param.type}`)}</span>
        </div>
      ) : (
        <>
<HelpLabel help="analysis.hpoParamName" label={t('dialog.paramName')} className="col-span-12 text-xs sm:col-span-3">
            <input
              className={FIELD}
              value={param.name}
              aria-invalid={errors.includes('name') || errors.includes('duplicate') || undefined}
              aria-describedby={errId}
              onChange={(e) => onChange({ ...param, name: e.target.value })}
            />
          </HelpLabel>
<HelpLabel help="analysis.hpoParamType" label={t('dialog.paramType')} className="col-span-12 text-xs sm:col-span-2">
            <select
              className={FIELD}
              value={param.type}
              onChange={(e) => onChange({ ...param, type: e.target.value as HpoParam['type'] })}
            >
              {(['float', 'int', 'categorical', 'bool'] as const).map((k) => (
                <option key={k} value={k}>
                  {t(`dialog.types.${k}`)}
                </option>
              ))}
            </select>
          </HelpLabel>
        </>
      )}
      {numeric ? (
        <>
          <div className="col-span-6 sm:col-span-2">
            <BoundBox
              label={t('dialog.low')}
              help="analysis.hpoRangeBound"
              value={param.low}
              invalid={boundsBad}
              describedBy={errId}
              onChange={(n) => onChange({ ...param, low: n })}
            />
          </div>
          <div className="col-span-6 sm:col-span-2">
            <BoundBox
              label={t('dialog.high')}
              help="analysis.hpoRangeBound"
              value={param.high}
              invalid={boundsBad}
              describedBy={errId}
              onChange={(n) => onChange({ ...param, high: n })}
            />
          </div>
          <div className="col-span-10 flex items-center gap-1.5 pb-1.5 text-xs sm:col-span-2">
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={!!param.log}
                onChange={(e) => onChange({ ...param, log: e.target.checked })}
              />
              {t('dialog.log')}
            </label>
            <HelpTip id="runs.hpoLogScale" />
          </div>
        </>
      ) : param.type === 'categorical' ? (
        <div className="col-span-12 sm:col-span-6">
          <ChoicesBox
            label={t('dialog.choices')}
            value={param.choices ?? []}
            invalid={errors.includes('choices')}
            describedBy={errId}
            onChange={(choices) => onChange({ ...param, choices })}
          />
        </div>
      ) : (
        <span className="col-span-6" />
      )}
      <div className="col-span-2 flex justify-end pb-1 sm:col-span-1">
        <button
          type="button"
          aria-label={t(rangesOnly ? 'dialog.skipParam' : 'dialog.removeParam', { name: param.name })}
          title={t(rangesOnly ? 'dialog.skipParam' : 'dialog.removeParam', { name: param.name })}
          className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
          onClick={onRemove}
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
      {!rangesOnly && others.length > 0 ? (
        <div className="col-span-12 flex flex-wrap items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
          <span>{t('dialog.when')}</span>
          <HelpTip id="analysis.hpoWhen" />
          <select
            className="rounded-md border border-ink-200 bg-white px-1.5 py-1 dark:border-ink-700 dark:bg-ink-900"
            value={param.when?.param ?? ''}
            aria-label={t('dialog.when')}
            onChange={(e) =>
              onChange({ ...param, when: e.target.value ? { param: e.target.value, in: param.when?.in ?? [] } : null })
            }
          >
            <option value="">{t('dialog.none')}</option>
            {others.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
          {param.when ? (
            <>
              <span>{t('dialog.whenIn')}</span>
              <input
                className="w-40 rounded-md border border-ink-200 bg-white px-1.5 py-1 dark:border-ink-700 dark:bg-ink-900"
                defaultValue={param.when.in.join(', ')}
                aria-label={t('dialog.whenIn')}
                onBlur={(e) =>
                  onChange({
                    ...param,
                    when: {
                      param: param.when!.param,
                      in: e.target.value
                        .split(',')
                        .map((c) => c.trim())
                        .filter(Boolean),
                    },
                  })
                }
              />
            </>
          ) : null}
        </div>
      ) : null}
      {errors.length > 0 ? (
        <p id={errId} role="alert" className="col-span-12 text-xs text-red-600 dark:text-red-400">
          {errors.map((c) => t(`space.err.${c}`, { name: param.name })).join(' ')}
        </p>
      ) : null}
    </li>
  );
}

export function HpoSpaceEditor({ space, onChange, rangesOnly = false, legend }: HpoSpaceEditorProps) {
  const { t } = useTranslation('hpo');
  const errors = validateSpace(space);
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 text-sm font-medium">
        <WithHelp id="analysis.hpoSpace">{legend ?? t('dialog.space')}</WithHelp>
      </legend>
      <ul className="space-y-2">
        {space.map((p, i) => (
          <ParamRow
            key={rangesOnly ? p.name : i}
            param={p}
            others={space.slice(0, i).map((q) => q.name)}
            errors={errors.filter((e) => e.index === i).map((e) => e.code)}
            rangesOnly={rangesOnly}
            onChange={(next) => onChange(space.map((q, j) => (j === i ? next : q)))}
            onRemove={() => onChange(space.filter((_, j) => j !== i))}
          />
        ))}
      </ul>
      {!rangesOnly ? (
        <button
          type="button"
          className="inline-flex items-center gap-1.5 rounded-md border border-ink-200 px-2.5 py-1.5 text-sm hover:bg-ink-50 dark:border-ink-700 dark:hover:bg-ink-800"
          onClick={() => onChange([...space, { name: `p${space.length + 1}`, type: 'float', low: 0, high: 1 }])}
        >
          <Plus className="h-4 w-4" />
          {t('dialog.addParam')}
        </button>
      ) : null}
    </fieldset>
  );
}

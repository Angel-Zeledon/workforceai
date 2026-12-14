/**
 * Define your own groups by rules on columns (for example "age 18-25 and region X"),
 * and preview how many test rows each one holds before running the check.
 * The first group whose rules all hold wins; everyone else is "(other)".
 */
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMutation } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { formatInteger } from '@/i18n/format';
import type { CustomAttribute, CustomRule, RuleOp, TestOnlySpec } from './fairnessDecisionTypes';

const OPS: RuleOp[] = ['eq', 'ne', 'lt', 'le', 'gt', 'ge', 'in'];
const NUMERIC: RuleOp[] = ['lt', 'le', 'gt', 'ge'];
const MAX_ATTRS = 5;
const MAX_GROUPS = 12;
const MAX_RULES = 6;

/** What the form holds: values stay text until the request is built. */
export interface DraftRule {
  column: string;
  op: RuleOp;
  value: string;
}
export interface DraftGroup {
  label: string;
  rules: DraftRule[];
}
export interface DraftAttribute {
  name: string;
  groups: DraftGroup[];
}

const blankRule = (): DraftRule => ({ column: '', op: 'eq', value: '' });
const blankGroup = (): DraftGroup => ({ label: '', rules: [blankRule()] });
const blankAttr = (): DraftAttribute => ({ name: '', groups: [blankGroup()] });

function ruleValue(r: DraftRule): CustomRule['value'] {
  const v = r.value.trim();
  if (NUMERIC.includes(r.op)) return Number(v.replace(',', '.'));
  if (r.op === 'in') return v.split(',').map((x) => x.trim()).filter(Boolean);
  return v;
}

function ruleOk(r: DraftRule): boolean {
  if (!r.column.trim() || !r.value.trim()) return false;
  if (NUMERIC.includes(r.op)) return Number.isFinite(Number(r.value.trim().replace(',', '.')));
  if (r.op === 'in') return (ruleValue(r) as string[]).length > 0;
  return true;
}

/** The request form of the drafts; only complete attributes are kept. */
// eslint-disable-next-line react-refresh/only-export-components
export function toCustomGroups(drafts: DraftAttribute[]): CustomAttribute[] {
  return drafts
    .map((a) => ({
      name: a.name.trim(),
      groups: a.groups
        .filter((g) => g.label.trim() && g.rules.length > 0 && g.rules.every(ruleOk))
        .map((g) => ({
          label: g.label.trim(),
          all: g.rules.map((r) => ({ column: r.column.trim(), op: r.op, value: ruleValue(r) })),
        })),
    }))
    .filter((a) => a.name && a.groups.length > 0);
}

/** Rebuilds the form from a stored request, so a saved check can be edited. */
// eslint-disable-next-line react-refresh/only-export-components
export function fromCustomGroups(attrs: CustomAttribute[] | undefined): DraftAttribute[] {
  return (attrs ?? []).map((a) => ({
    name: a.name,
    groups: a.groups.map((g) => ({
      label: g.label,
      rules: g.all.map((r) => ({
        column: r.column,
        op: r.op,
        value: Array.isArray(r.value) ? r.value.join(', ') : String(r.value ?? ''),
      })),
    })),
  }));
}

export function CustomGroupsEditor({
  runId,
  trialId,
  columns,
  testOnly,
  value,
  onChange,
}: {
  runId: string;
  trialId: string;
  columns: string[];
  testOnly: TestOnlySpec | undefined;
  value: DraftAttribute[];
  onChange: (next: DraftAttribute[]) => void;
}) {
  const { t } = useTranslation('runs');
  const listId = useId();
  const [open, setOpen] = useState(value.length > 0);
  const complete = toCustomGroups(value);
  const preview = useMutation({
    mutationFn: () =>
      runsApi.previewFairnessGroups(runId, trialId, {
        custom_groups: complete,
        ...(testOnly ? { test_only: testOnly } : {}),
      }),
  });
  const setAttr = (i: number, patch: Partial<DraftAttribute>) =>
    onChange(value.map((a, k) => (k === i ? { ...a, ...patch } : a)));
  const setGroup = (i: number, j: number, patch: Partial<DraftGroup>) =>
    setAttr(i, { groups: value[i].groups.map((g, k) => (k === j ? { ...g, ...patch } : g)) });
  const setRule = (i: number, j: number, r: number, patch: Partial<DraftRule>) =>
    setGroup(i, j, { rules: value[i].groups[j].rules.map((x, k) => (k === r ? { ...x, ...patch } : x)) });

  if (!open) {
    return (
      <div className="mt-4">
        <Button onClick={() => { setOpen(true); if (value.length === 0) onChange([blankAttr()]); }}>
          <Plus className="h-4 w-4" aria-hidden /> {t('fairnessDecision.custom.add')}
        </Button>
      </div>
    );
  }

  return (
    <fieldset className="mt-4 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
      <legend className="px-1 text-sm font-medium">
        <WithHelp id="analysis.fairCustomGroups">{t('fairnessDecision.custom.title')}</WithHelp>
      </legend>
      <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('fairnessDecision.custom.hint')}</p>
      <datalist id={listId}>
        {columns.map((c) => (
          <option key={c} value={c} />
        ))}
      </datalist>
      {value.map((a, i) => (
        <div key={i} className="mb-3 rounded-md bg-ink-50 p-3 dark:bg-ink-900">
          <div className="flex items-end gap-2">
<HelpLabel help="analysis.fairAttributeName" label={t('fairnessDecision.custom.name')} className="flex-1 text-sm">
              <input
                className="input mt-1 w-full py-1 text-sm"
                aria-label={t('fairnessDecision.custom.name')}
                value={a.name}
                onChange={(e) => setAttr(i, { name: e.target.value })}
              />
            </HelpLabel>
            <Button
              aria-label={t('fairnessDecision.custom.removeSet', { n: i + 1 })}
              onClick={() => onChange(value.filter((_, k) => k !== i))}
            >
              <Trash2 className="h-4 w-4" aria-hidden />
            </Button>
          </div>
          {a.groups.map((g, j) => (
            <div key={j} className="mt-3 border-l-2 border-ink-200 pl-3 dark:border-ink-700">
              <div className="flex items-end gap-2">
<HelpLabel help="analysis.fairGroupLabel" label={t('fairnessDecision.custom.groupLabel')} className="flex-1 text-sm">
                  <input
                    className="input mt-1 w-full py-1 text-sm"
                    aria-label={t('fairnessDecision.custom.groupLabel')}
                    value={g.label}
                    onChange={(e) => setGroup(i, j, { label: e.target.value })}
                  />
                </HelpLabel>
                <Button
                  aria-label={t('fairnessDecision.custom.removeGroup', { label: g.label || j + 1 })}
                  disabled={a.groups.length <= 1}
                  onClick={() => setAttr(i, { groups: a.groups.filter((_, k) => k !== j) })}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </Button>
              </div>
              {g.rules.map((r, k) => (
                <div key={k} className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                  <span className="w-12 text-xs text-ink-500">{k === 0 ? t('fairnessDecision.custom.when') : t('fairnessDecision.custom.and')}</span>
                  {k === 0 ? <HelpTip id="analysis.fairRule" /> : null}
                  <input
                    className="input w-36 py-1 text-sm"
                    list={listId}
                    aria-label={t('fairnessDecision.custom.column')}
                    value={r.column}
                    onChange={(e) => setRule(i, j, k, { column: e.target.value })}
                  />
                  <select
                    className="input w-auto py-1 text-sm"
                    aria-label={t('fairnessDecision.custom.op')}
                    value={r.op}
                    onChange={(e) => setRule(i, j, k, { op: e.target.value as RuleOp })}
                  >
                    {OPS.map((o) => (
                      <option key={o} value={o}>
                        {t(`fairnessDecision.custom.ops.${o}`)}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input w-36 py-1 text-sm"
                    aria-label={t('fairnessDecision.custom.value')}
                    placeholder={r.op === 'in' ? 'A, B' : ''}
                    value={r.value}
                    onChange={(e) => setRule(i, j, k, { value: e.target.value })}
                  />
                  <Button
                    aria-label={t('fairnessDecision.custom.removeRule')}
                    disabled={g.rules.length <= 1}
                    onClick={() => setGroup(i, j, { rules: g.rules.filter((_, q) => q !== k) })}
                  >
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </Button>
                </div>
              ))}
              {g.rules.length < MAX_RULES && (
                <button
                  type="button"
                  className="mt-2 text-xs text-accent-600 hover:underline"
                  onClick={() => setGroup(i, j, { rules: [...g.rules, blankRule()] })}
                >
                  {t('fairnessDecision.custom.addRule')}
                </button>
              )}
            </div>
          ))}
          {a.groups.length < MAX_GROUPS && (
            <button
              type="button"
              className="mt-3 block text-xs text-accent-600 hover:underline"
              onClick={() => setAttr(i, { groups: [...a.groups, blankGroup()] })}
            >
              {t('fairnessDecision.custom.addGroup')}
            </button>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        {value.length < MAX_ATTRS && (
          <Button onClick={() => onChange([...value, blankAttr()])}>{t('fairnessDecision.custom.addSet')}</Button>
        )}
        <Button disabled={complete.length === 0 || preview.isPending} onClick={() => preview.mutate()}>
          {preview.isPending ? t('fairnessDecision.custom.previewing') : t('fairnessDecision.custom.preview')}
        </Button>
        {preview.error && (
          <span role="alert" className="text-sm text-red-600 dark:text-red-400">
            {errorMessage(preview.error)}
          </span>
        )}
      </div>
      {preview.data?.attributes.map((p) => (
        <table key={p.name} className="mt-3 w-full max-w-md text-sm" aria-label={t('fairnessDecision.custom.previewOf', { name: p.name })}>
          <caption className="pb-1 text-left text-xs text-ink-500">
            {t('fairnessDecision.custom.previewOf', { name: p.name })} ({t('fairnessDecision.custom.ofRows', { rows: formatInteger(p.rows) })})
          </caption>
          <tbody>
            {p.groups.map((g) => (
              <tr key={g.label} className="border-t border-ink-100 dark:border-ink-800">
                <td className="py-1 pr-3">{g.label}</td>
                <td className="py-1 pr-3 text-right tabular-nums">{formatInteger(g.n)}</td>
                <td className="py-1">
                  {g.small && <span className="pill-warn">{t('fairnessDecision.custom.small', { rows: preview.data.min_group_rows })}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </fieldset>
  );
}

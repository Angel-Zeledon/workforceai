/** Alert rules of the monitor: metric, comparison, threshold, how many windows, who is told. */
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
  CatalogEntry,
  MonitorChannelKind,
  MonitorComparator,
  MonitorLimits,
  MonitorRule,
} from '@/api/modelMonitor';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatNumber } from '@/i18n/format';
import { metricName } from './MonitorDashboard';
import { channelFromInput, channelToInput, newRule } from './modelMonitor.helpers';

const COMPARATORS: MonitorComparator[] = ['gt', 'gte', 'lt', 'lte'];
const KINDS: MonitorChannelKind[] = ['slack', 'email', 'webhook'];
const MAX_CHANNELS = 3;

interface ChannelDraft {
  kind: MonitorChannelKind;
  value: string;
}

export function RuleEditor({
  rules,
  catalog,
  limits,
  disabled,
  onChange,
}: {
  rules: MonitorRule[];
  catalog: CatalogEntry[];
  limits: MonitorLimits;
  disabled: boolean;
  onChange: (rules: MonitorRule[]) => void;
}) {
  const { t } = useTranslation('modelmonitor');
  const tt = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const [editing, setEditing] = useState<number | 'new' | null>(null);

  const apply = (rule: MonitorRule) => {
    if (editing === 'new') onChange([...rules, rule]);
    else if (typeof editing === 'number') onChange(rules.map((r, i) => (i === editing ? rule : r)));
    setEditing(null);
  };

  return (
    <div className="space-y-3" data-testid="rule-editor">
      {rules.length === 0 && editing === null && (
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('rules.empty')}</p>
      )}
      <ul className="space-y-2">
        {rules.map((r, i) => (
          <li key={r.id ?? `${r.name}-${i}`} className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-[#ececef] px-3 py-2 dark:border-ink-800" data-testid="rule-row">
            <Switch
              checked={r.enabled}
              disabled={disabled}
              aria-label={t(r.enabled ? 'rules.disableAria' : 'rules.enableAria', { name: r.name })}
              onChange={(v) => onChange(rules.map((x, j) => (j === i ? { ...x, enabled: v } : x)))}
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">{r.name}</p>
              <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
                {t('rules.sentence', {
                  metric: metricName(tt, r.metric),
                  comparator: t(`comparator.${r.comparator}`),
                  threshold: formatNumber(r.threshold, { maximumSignificantDigits: 4 }),
                  count: r.breach_windows,
                })}
                {r.channels.length > 0 && ` · ${r.channels.map((c) => t(`channel.${c.kind}`)).join(', ')}`}
                {r.retrain && ` · ${t('rules.retrains')}`}
              </p>
            </div>
            <Button icon={Pencil} disabled={disabled} aria-label={t('rules.editAria', { name: r.name })} onClick={() => setEditing(i)}>
              {t('rules.edit')}
            </Button>
            <Button
              variant="ghost"
              icon={Trash2}
              disabled={disabled}
              aria-label={t('rules.deleteAria', { name: r.name })}
              onClick={() => onChange(rules.filter((_, j) => j !== i))}
            />
          </li>
        ))}
      </ul>
      {editing !== null && (
        <RuleForm
          key={String(editing)}
          initial={editing === 'new' ? newRule(catalog[0]?.metric ?? 'prediction_psi') : (rules[editing] as MonitorRule)}
          catalog={catalog}
          onCancel={() => setEditing(null)}
          onApply={apply}
        />
      )}
      {editing === null && (
        <Button icon={Plus} disabled={disabled || rules.length >= limits.max_rules} onClick={() => setEditing('new')}>
          {t('rules.add')}
        </Button>
      )}
      {rules.length >= limits.max_rules && (
        <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('rules.limit', { max: limits.max_rules })}</p>
      )}
    </div>
  );
}

function RuleForm({
  initial,
  catalog,
  onCancel,
  onApply,
}: {
  initial: MonitorRule;
  catalog: CatalogEntry[];
  onCancel: () => void;
  onApply: (r: MonitorRule) => void;
}) {
  const { t } = useTranslation('modelmonitor');
  const tt = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const id = useId();
  const [rule, setRule] = useState<MonitorRule>(initial);
  const [threshold, setThreshold] = useState(String(initial.threshold));
  const [recovery, setRecovery] = useState(initial.recovery_threshold === null ? '' : String(initial.recovery_threshold));
  const [channels, setChannels] = useState<ChannelDraft[]>(initial.channels.map((c) => ({ kind: c.kind, value: channelToInput(c) })));
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<MonitorRule>) => setRule((r) => ({ ...r, ...patch }));

  const submit = () => {
    const thr = Number(threshold);
    const rec = recovery.trim() === '' ? null : Number(recovery);
    if (!rule.name.trim()) return setError(t('rules.errName'));
    if (threshold.trim() === '' || !Number.isFinite(thr)) return setError(t('rules.errThreshold'));
    if (rec !== null && !Number.isFinite(rec)) return setError(t('rules.errRecovery'));
    const upper = rule.comparator === 'gt' || rule.comparator === 'gte';
    if (rec !== null && ((upper && rec > thr) || (!upper && rec < thr))) return setError(t('rules.errRecoverySide'));
    const built = [];
    for (const c of channels) {
      const ch = channelFromInput(c.kind, c.value);
      if (!ch) return setError(t(`rules.channelInvalid.${c.kind}`));
      built.push(ch);
    }
    setError(null);
    onApply({ ...rule, name: rule.name.trim(), threshold: thr, recovery_threshold: rec, channels: built });
  };

  const options = catalog.map((c) => ({
    value: c.metric,
    label: `${t(`families.${c.family}`)} - ${metricName(tt, c.metric)}${c.needs_labels ? ` (${t('rules.needsAnswers')})` : ''}`,
  }));
  const label = 'mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300';
  const windowOptions = Array.from({ length: 10 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }));

  return (
    <div className="space-y-3 rounded-lg border border-accent-200 bg-accent-50/30 p-3 dark:border-accent-500/30 dark:bg-ink-950/40" data-testid="rule-form">
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={`${id}-name`} className={label}>
            {t('rules.name')}
          </label>
            <HelpTip id="deploy.monRuleName" />
          </div>
          <input id={`${id}-name`} className="input w-full" maxLength={128} value={rule.name} onChange={(e) => set({ name: e.target.value })} />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={`${id}-metric`} className={label}>
            {t('rules.metric')}
          </label>
            <HelpTip id="deploy.monMetric" />
          </div>
          <Select id={`${id}-metric`} value={rule.metric} options={options} onChange={(v) => set({ metric: v })} />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={`${id}-cmp`} className={label}>
            {t('rules.comparison')}
          </label>
            <HelpTip id="deploy.monComparator" />
          </div>
          <Select
            id={`${id}-cmp`}
            value={rule.comparator}
            options={COMPARATORS.map((c) => ({ value: c, label: t(`comparator.${c}`) }))}
            onChange={(v) => set({ comparator: v as MonitorComparator })}
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={`${id}-thr`} className={label}>
            {t('rules.threshold')}
          </label>
            <HelpTip id="deploy.monThreshold" />
          </div>
          <input id={`${id}-thr`} className="input w-full" type="number" step="any" inputMode="decimal" value={threshold} onChange={(e) => setThreshold(e.target.value)} />
        </div>
        <div>
          <span className="inline-flex items-center gap-1"><label htmlFor={`${id}-rec`} className={`${label} flex items-center gap-1`}>
            {t('rules.recovery')}</label><HelpTip id="deploy.monitorRecovery" /></span>
          <input id={`${id}-rec`} className="input w-full" type="number" step="any" inputMode="decimal" placeholder={t('rules.recoveryPlaceholder')} value={recovery} onChange={(e) => setRecovery(e.target.value)} />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor={`${id}-open`} className={label}>
              {t('rules.openAfter')}
            </label>
              <HelpTip id="deploy.monOpenAfter" />
            </div>
            <Select id={`${id}-open`} value={String(rule.breach_windows)} options={windowOptions} onChange={(v) => set({ breach_windows: Number(v) })} />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor={`${id}-close`} className={label}>
              {t('rules.closeAfter')}
            </label>
              <HelpTip id="deploy.monCloseAfter" />
            </div>
            <Select id={`${id}-close`} value={String(rule.clear_windows)} options={windowOptions} onChange={(v) => set({ clear_windows: Number(v) })} />
          </div>
        </div>
      </div>

      <fieldset>
        <legend className="mb-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">{t('rules.channels')}</legend>
        <ul className="space-y-2">
          {channels.map((c, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2">
              <Select
                aria-label={t('rules.channelKind')}
                className="w-32"
                value={c.kind}
                options={KINDS.map((k) => ({ value: k, label: t(`channel.${k}`) }))}
                onChange={(v) => setChannels((cs) => cs.map((x, j) => (j === i ? { kind: v as MonitorChannelKind, value: '' } : x)))}
              />
              <input
                className="input min-w-[12rem] flex-1"
                aria-label={t(`rules.channelValue.${c.kind}`)}
                placeholder={t(`rules.channelPlaceholder.${c.kind}`)}
                value={c.value}
                onChange={(e) => setChannels((cs) => cs.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))}
              />
              <Button variant="ghost" icon={Trash2} aria-label={t('rules.removeChannel')} onClick={() => setChannels((cs) => cs.filter((_, j) => j !== i))} />
            </li>
          ))}
        </ul>
        <Button className="mt-2" icon={Plus} disabled={channels.length >= MAX_CHANNELS} onClick={() => setChannels((cs) => [...cs, { kind: 'slack', value: '' }])}>
          {t('rules.addChannel')}
        </Button>
      </fieldset>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <div className="flex items-center gap-1">
          <label className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
          <Checkbox checked={rule.retrain} onChange={(v) => set({ retrain: v })} aria-label={t('rules.retrain')} />
          {t('rules.retrain')}
        </label>
          <HelpTip id="deploy.monRetrain" />
        </div>
        <div className="flex items-center gap-1">
          <label className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
          <Switch checked={rule.enabled} onChange={(v) => set({ enabled: v })} aria-label={t('rules.enabled')} />
          {t('rules.enabled')}
        </label>
          <HelpTip id="deploy.monEnabled" />
        </div>
      </div>

      {error && (
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={submit}>
          {t('rules.apply')}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t('rules.cancel')}
        </Button>
      </div>
    </div>
  );
}

import { Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ModelCard, TaskType } from '@/api/types';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import { Checkbox } from '@/components/ui/Checkbox';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { ModelSuitabilityNote } from './preflight/ModelSuitabilityNote';
import { TASK_TABS, groupModels, taskLabelKey } from './AlgorithmsStep.helpers';

export interface AlgorithmListProps {
  task: TaskType;
  models: ModelCard[];
  selectedIds: string[];
  onToggle: (id: string) => void;
  disabled?: boolean;
}

export function AlgorithmList({ task, models, selectedIds, onToggle, disabled }: AlgorithmListProps) {
  const { t } = useTranslation('experiments');
  const { family: localizeFamily } = useCatalogLocalizer();
  const [query, setQuery] = useState('');
  const groups = useMemo(() => groupModels(models, query), [models, query]);
  const selected = new Set(selectedIds);
  const labelKey = taskLabelKey(task);
  const taskName = labelKey ? t(labelKey) : task;
  // `groupModels` buckets models without a family under 'Other'.
  const familyLabel = (family: string) =>
    family === 'Other' ? t('algorithms.list.otherFamily') : localizeFamily(family);

  return (
    <div className="rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900">
      {/* Five task tabs do not fit a 252-315px panel: wrap onto a second row
          instead of clipping (the row never scrolls, so no scrollbar shows). */}
      <SegmentedControl
        aria-label={t('algorithms.list.taskAria')}
        className="mb-2.5 flex-wrap gap-0.5"
        buttonClassName="whitespace-nowrap !px-2.5"
        value={task}
        onChange={() => undefined}
        options={TASK_TABS.map((tab) => ({
          value: tab.value,
          label: t(tab.label),
          disabled: tab.value !== task,
          title: tab.value !== task ? t('algorithms.list.otherTaskTitle', { task: taskName }) : undefined,
        }))}
      />
      <label className="mb-1.5 flex items-center gap-2 rounded-[9px] border border-ink-200 px-2.5 py-[7px] text-[13px] text-ink-500 dark:text-ink-400 focus-within:border-accent-500 dark:border-ink-700">
        <Search className="h-4 w-4 shrink-0" aria-hidden />
        <input
          type="search"
          aria-label={t('algorithms.list.searchAria')}
          placeholder={t('algorithms.list.searchPlaceholder')}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-full bg-transparent text-ink-800 outline-none placeholder:text-ink-400 dark:text-ink-100"
        />
      </label>
      {groups.length === 0 && (
        <p className="px-1 py-3 text-[13px] text-ink-500 dark:text-ink-400">{t('algorithms.list.noMatch')}</p>
      )}
      {groups.map((g) => (
        <section key={g.family} aria-label={familyLabel(g.family)}>
          <h3 className="mb-1 ml-1 mt-3 text-[11px] font-medium uppercase tracking-[0.06em] text-ink-500 dark:text-ink-400">
            {familyLabel(g.family)}
          </h3>
          {g.models.map((m) => {
            const on = selected.has(m.id);
            return (
              <label
                key={m.id}
                className={`flex cursor-pointer items-center gap-2.5 rounded-lg px-2 py-[7px] text-[13.5px] ${
                  on
                    ? 'bg-accent-50 font-medium text-accent-900 dark:bg-accent-900/20 dark:text-accent-100'
                    : 'text-ink-700 dark:text-ink-300'
                }`}
              >
                <Checkbox
                  checked={on}
                  disabled={disabled || !m.is_available}
                  aria-label={m.name}
                  onChange={() => onToggle(m.id)}
                />
                <span className="min-w-0">
                  <span className="block truncate">{m.name}</span>
                  <ModelSuitabilityNote modelId={m.id} />
                </span>
              </label>
            );
          })}
        </section>
      ))}
    </div>
  );
}

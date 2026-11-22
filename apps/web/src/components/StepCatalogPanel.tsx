/**
 * Step catalog browser: the "palette" side panel of the Pipeline Studio
 * editor. Groups `GET /pipeline-steps/catalog` by `category` (first-seen
 * order in the catalog response, never a hardcoded category list) and
 * offers two equivalent ways to add a step to the canvas:
 *
 *   - Drag the row onto the canvas (native HTML5 DnD; see
 *     `PipelineStudioCanvas` for the drop handler).
 *   - Click the "Add" icon button (keyboard/touch accessible).
 *
 * Compact layout: category accordions (only the first open by default; a
 * search expands every matching category), one single-line row per step.
 * The list scrolls inside the panel under a sticky search header.
 *
 * A step whose optional server extra is missing (`available === false`)
 * stays listed, so users can discover it, but cannot be added: the row
 * shows a "Needs <extra> extra" badge and the install hint as its title.
 */

import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, PackagePlus, Plus } from 'lucide-react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';

import type { StepCard } from '@/api/types';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import { categoryLabel, getCategoryMeta } from './stepCategoryStyle';
import { STEP_DND_MIME } from './PipelineStudio.helpers';
import { isStepOffered } from './stepCompatibility';

export interface StepCatalogPanelProps {
  catalog: StepCard[];
  /** Dataset columns: steps no column can feed are not offered. */
  datasetColumns?: { name: string; kind: string }[];
  onAddStep: (card: StepCard) => void;
  disabled?: boolean;
  className?: string;
}

/** Why a step cannot be added on this server, or null when it can. Only
 *  names a pip command when the server says which extra is missing. */
function missingExtraHint(card: StepCard, t: TFunction<'studio'>): string | null {
  if (card.available !== false) return null;
  if (!card.requires_extra) return t('catalog.unavailableHint');
  return t('catalog.notInstalledHint', { command: `pip install 'pycaret[${card.requires_extra}]'` });
}

export function StepCatalogPanel({
  catalog,
  datasetColumns,
  onAddStep,
  disabled,
  className = '',
}: StepCatalogPanelProps) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const [search, setSearch] = useState('');
  // Categories the user toggled away from their default open/closed state.
  const [toggled, setToggled] = useState<Set<string>>(new Set());

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    const offered = datasetColumns ? catalog.filter((c) => isStepOffered(c, datasetColumns)) : catalog;
    const localized = offered.map(stepCard);
    const filtered = q
      ? localized.filter(
          (c) =>
            c.name.toLowerCase().includes(q) ||
            c.id.toLowerCase().includes(q) ||
            c.description.toLowerCase().includes(q),
        )
      : localized;
    const byCategory = new Map<string, StepCard[]>();
    for (const card of filtered) {
      const bucket = byCategory.get(card.category) ?? [];
      bucket.push(card);
      byCategory.set(card.category, bucket);
    }
    return [...byCategory.entries()];
  }, [catalog, datasetColumns, search, stepCard]);

  const searching = search.trim().length > 0;
  const firstCategory = catalog[0]?.category;
  // While searching every matching category is open (manual toggles are
  // ignored); otherwise only the first is open unless the user toggled it.
  const isOpen = (category: string) => {
    if (searching) return true;
    const def = category === firstCategory;
    return toggled.has(category) ? !def : def;
  };
  const toggle = (category: string) => {
    if (searching) return;
    setToggled((prev) => {
      const next = new Set(prev);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  };

  return (
    <aside
      className={`rounded-xl border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col overflow-hidden min-h-0 ${className}`}
    >
      <div className="px-3 py-2.5 border-b border-[#ececef] dark:border-ink-800 shrink-0">
        <input
          type="text"
          className="input text-sm"
          placeholder={t('catalog.searchPlaceholder')}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setToggled(new Set());
          }}
          aria-label={t('catalog.searchAria')}
        />
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto py-1">
        {grouped.length === 0 && (
          <p className="text-xs text-ink-500 dark:text-ink-400 text-center py-6">{t('catalog.noMatches')}</p>
        )}
        {grouped.map(([category, cards]) => {
          const meta = getCategoryMeta(category);
          const open = isOpen(category);
          const Chevron = open ? ChevronDown : ChevronRight;
          return (
            <section key={category}>
              <h3>
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => toggle(category)}
                  className="w-full flex items-center gap-2 px-3 py-1.5 text-[11px] uppercase tracking-wider text-ink-500 dark:text-ink-400 font-semibold hover:bg-ink-50 dark:hover:bg-ink-800/60 sticky top-0 bg-white dark:bg-ink-900 z-10"
                >
                  <Chevron size={12} aria-hidden />
                  <span className="flex-1 text-left">{categoryLabel(meta, t)}</span>
                  <span className="font-normal text-ink-500 dark:text-ink-400">{cards.length}</span>
                </button>
              </h3>
              {open && (
                <ul className="px-1.5 pb-1">
                  {cards.map((card) => {
                    const hint = missingExtraHint(card, t);
                    const blocked = Boolean(disabled) || hint !== null;
                    return (
                      <li
                        key={card.id}
                        draggable={!blocked}
                        onDragStart={(e) => {
                          e.dataTransfer.setData(STEP_DND_MIME, card.id);
                          e.dataTransfer.effectAllowed = 'copy';
                        }}
                        title={hint ? `${card.description} ${hint}` : card.description}
                        className={`flex items-center gap-2 rounded-lg px-1.5 py-1 hover:bg-ink-50 dark:hover:bg-ink-800/60 ${
                          hint ? 'cursor-default' : 'cursor-grab active:cursor-grabbing'
                        }`}
                      >
                        <span
                          className={`h-6 w-6 rounded flex items-center justify-center shrink-0 ${meta.iconBg} ${meta.iconFg}`}
                        >
                          {meta.icon}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5 min-w-0">
                            <span className="block text-[13px] font-medium text-ink-900 dark:text-ink-50 truncate">
                              {card.name}
                            </span>
                            {hint && (
                              <span className="inline-flex items-center gap-1 shrink-0 rounded-md bg-amber-50 px-1.5 py-px text-[10px] font-medium text-amber-700 dark:bg-amber-500/15 dark:text-amber-300">
                                <PackagePlus size={10} aria-hidden />
                                {card.requires_extra
                                  ? t('catalog.needsExtra', { extra: card.requires_extra })
                                  : t('catalog.unavailable')}
                              </span>
                            )}
                          </span>
                          <span className="block text-[11px] text-ink-500 dark:text-ink-400 truncate">
                            {card.description}
                          </span>
                        </span>
                        <button
                          type="button"
                          onClick={() => onAddStep(card)}
                          disabled={blocked}
                          aria-label={t('catalog.addStep', { name: card.name })}
                          title={hint ?? t('catalog.addStep', { name: card.name })}
                          className="h-6 w-6 shrink-0 rounded-md flex items-center justify-center text-accent-600 dark:text-accent-400 hover:bg-accent-50 dark:hover:bg-accent-500/10 disabled:opacity-50"
                        >
                          <Plus size={14} aria-hidden />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </aside>
  );
}

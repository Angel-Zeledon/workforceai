/**
 * Step catalog browser — the "palette" side panel of the Pipeline
 * Studio editor. Groups `GET /pipeline-steps/catalog` by `category`
 * (data-driven grouping order: first-seen order in the catalog response,
 * never a hardcoded category list) with a search box, and offers two
 * equivalent ways to add a step to the canvas:
 *
 *   - Drag the card onto the canvas (native HTML5 DnD; see
 *     `PipelineStudioCanvas` for the drop handler).
 *   - Click "+ Add" (keyboard/touch accessible, and what the tests
 *     below exercise instead of simulating native drag events).
 */

import { useMemo, useState } from 'react';
import type { StepCard } from '@/api/types';
import { getCategoryMeta } from './stepCategoryStyle';
import { STEP_DND_MIME } from './PipelineStudio.helpers';

export interface StepCatalogPanelProps {
  catalog: StepCard[];
  onAddStep: (card: StepCard) => void;
  disabled?: boolean;
}

export function StepCatalogPanel({ catalog, onAddStep, disabled }: StepCatalogPanelProps) {
  const [search, setSearch] = useState('');

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = q
      ? catalog.filter(
          (c) =>
            c.name.toLowerCase().includes(q) ||
            c.id.toLowerCase().includes(q) ||
            c.description.toLowerCase().includes(q),
        )
      : catalog;
    const byCategory = new Map<string, StepCard[]>();
    for (const card of filtered) {
      const bucket = byCategory.get(card.category) ?? [];
      bucket.push(card);
      byCategory.set(card.category, bucket);
    }
    return [...byCategory.entries()];
  }, [catalog, search]);

  return (
    <aside className="rounded-xl border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col overflow-hidden">
      <div className="px-3 py-2.5 border-b border-ink-200 dark:border-ink-800">
        <input
          type="text"
          className="input text-sm"
          placeholder="Search steps…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search steps"
        />
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-3 space-y-4">
        {grouped.length === 0 && (
          <p className="text-xs text-ink-500 text-center py-6">No steps match.</p>
        )}
        {grouped.map(([category, cards]) => {
          const meta = getCategoryMeta(category);
          return (
            <section key={category}>
              <h3 className="text-[11px] uppercase tracking-wider text-ink-500 font-semibold mb-1.5">
                {meta.label}
              </h3>
              <ul className="space-y-1.5">
                {cards.map((card) => (
                  <li key={card.id}>
                    <div
                      draggable={!disabled}
                      onDragStart={(e) => {
                        e.dataTransfer.setData(STEP_DND_MIME, card.id);
                        e.dataTransfer.effectAllowed = 'copy';
                      }}
                      className="group rounded-lg border border-ink-200 dark:border-ink-800 p-2.5 hover:border-accent-400 dark:hover:border-accent-500/50 transition-colors cursor-grab active:cursor-grabbing"
                    >
                      <div className="flex items-start gap-2">
                        <span
                          className={`h-6 w-6 rounded flex items-center justify-center shrink-0 ${meta.iconBg} ${meta.iconFg}`}
                        >
                          {meta.icon}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-ink-900 dark:text-ink-50 truncate">
                            {card.name}
                          </p>
                          <p className="text-[11px] text-ink-500 mt-0.5 line-clamp-2">
                            {card.description}
                          </p>
                          <div className="mt-1 flex flex-wrap gap-1">
                            {card.applicable_dtypes.map((d) => (
                              <span
                                key={d}
                                className="text-[10px] px-1 py-0.5 rounded bg-ink-100 dark:bg-ink-800 text-ink-500 font-mono"
                              >
                                {d}
                              </span>
                            ))}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => onAddStep(card)}
                        disabled={disabled}
                        aria-label={`Add ${card.name}`}
                        className="mt-2 w-full text-xs font-medium text-accent-600 dark:text-accent-400 hover:bg-accent-50 dark:hover:bg-accent-500/10 rounded px-2 py-1 transition-colors disabled:opacity-50"
                      >
                        + Add to pipeline
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
    </aside>
  );
}

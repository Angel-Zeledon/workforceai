/**
 * Model-selection block's side panel — single algorithm vs. "compare N"
 * — reusing the same engine introspection `NewExperiment.tsx` already
 * uses (`describe/models`, `describe/metrics`), not a separate copy of
 * the model catalog.
 */

import type { ModelCard, MetricCard, ModelSelection } from '@/api/types';

export interface ModelSelectionPanelProps {
  modelSelection: ModelSelection;
  models: ModelCard[];
  metrics: MetricCard[];
  onChange: (next: ModelSelection) => void;
  onClose: () => void;
  disabled?: boolean;
}

export function ModelSelectionPanel({
  modelSelection,
  models,
  metrics,
  onChange,
  onClose,
  disabled,
}: ModelSelectionPanelProps) {
  const mode = modelSelection.mode ?? 'single';
  const include = modelSelection.include ?? [];

  return (
    <div className="rounded-xl border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col overflow-hidden">
      <header className="px-4 py-3 border-b border-ink-200 dark:border-ink-800 flex items-start justify-between gap-2">
        <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">Model selection</p>
        <button
          type="button"
          aria-label="Close"
          onClick={onClose}
          className="h-6 w-6 rounded flex items-center justify-center text-ink-400 hover:text-ink-900 dark:hover:text-ink-50 hover:bg-ink-100 dark:hover:bg-ink-800 shrink-0"
        >
          ×
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        <div className="inline-flex rounded-md bg-ink-100 dark:bg-ink-800 p-0.5">
          <ModeButton
            label="Single algorithm"
            active={mode === 'single'}
            disabled={disabled}
            onClick={() => onChange({ ...modelSelection, mode: 'single' })}
          />
          <ModeButton
            label="Compare"
            active={mode === 'compare'}
            disabled={disabled}
            onClick={() => onChange({ ...modelSelection, mode: 'compare' })}
          />
        </div>

        {mode === 'single' ? (
          <div>
            <label className="text-xs font-medium text-ink-700 dark:text-ink-300 mb-1 block">
              Algorithm
            </label>
            <select
              className="input"
              value={modelSelection.model_id ?? ''}
              disabled={disabled}
              onChange={(e) =>
                onChange({ ...modelSelection, model_id: e.target.value || null })
              }
            >
              <option value="">— pick a model —</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.id})
                </option>
              ))}
            </select>
          </div>
        ) : (
          <>
            <div>
              <label className="text-xs font-medium text-ink-700 dark:text-ink-300 mb-1 block">
                Algorithms to compare
              </label>
              <ul className="space-y-1 max-h-48 overflow-y-auto">
                {models.map((m) => {
                  const checked = include.includes(m.id);
                  return (
                    <li key={m.id}>
                      <label className="flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          className="accent-accent-500"
                          checked={checked}
                          disabled={disabled}
                          onChange={() =>
                            onChange({
                              ...modelSelection,
                              include: checked
                                ? include.filter((id) => id !== m.id)
                                : [...include, m.id],
                            })
                          }
                        />
                        <span className="text-ink-700 dark:text-ink-300">
                          {m.name} <span className="font-mono text-ink-400">({m.id})</span>
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            </div>

            <div>
              <label className="text-xs font-medium text-ink-700 dark:text-ink-300 mb-1 block">
                Keep top N
              </label>
              <input
                type="number"
                className="input w-24"
                min={1}
                value={modelSelection.n_select ?? 1}
                disabled={disabled}
                onChange={(e) =>
                  onChange({
                    ...modelSelection,
                    n_select: Math.max(1, parseInt(e.target.value, 10) || 1),
                  })
                }
              />
            </div>

            <div>
              <label className="text-xs font-medium text-ink-700 dark:text-ink-300 mb-1 block">
                Sort by
              </label>
              <select
                className="input"
                value={modelSelection.sort ?? ''}
                disabled={disabled}
                onChange={(e) => onChange({ ...modelSelection, sort: e.target.value || null })}
              >
                <option value="">— engine default —</option>
                {metrics.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function ModeButton({
  label,
  active,
  disabled,
  onClick,
}: {
  label: string;
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={active}
      className={`text-xs px-2.5 py-1 rounded transition-colors ${
        active
          ? 'bg-white dark:bg-ink-900 text-ink-900 dark:text-ink-50 shadow-soft-1'
          : 'text-ink-600 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50'
      }`}
    >
      {label}
    </button>
  );
}

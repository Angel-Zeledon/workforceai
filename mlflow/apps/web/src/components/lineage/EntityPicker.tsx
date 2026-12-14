import { X } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { EntityHit } from '@/api/entities';
import { MIN_SEARCH_LENGTH, useEntitySearch } from '@/hooks/useEntitySearch';
import { GROUP_DOT, groupOf } from './lineageKinds';

export interface EntityPickerProps {
  wsId: string;
  /** Id of the input, so a `<label htmlFor>` can name it. */
  inputId?: string;
  value: EntityHit | null;
  onChange: (hit: EntityHit | null) => void;
  /** Hits to leave out (the item itself). */
  exclude?: { kind: string; id: string };
  className?: string;
}

/** Search box that lists matching entities of the workspace and returns the one chosen. */
export function EntityPicker({ wsId, inputId, value, onChange, exclude, className = '' }: EntityPickerProps) {
  const { t } = useTranslation('entities');
  const [text, setText] = useState('');
  const listId = useId();
  const search = useEntitySearch(wsId, text, { enabled: !value, limit: 12, perKind: 3 });
  const hits = search.hits.filter((h) => !(exclude && h.kind === exclude.kind && h.id === exclude.id));
  const kindLabel = (k: string) => t(`kinds.${k}`, { defaultValue: k });

  if (value) {
    return (
      <div className={`flex items-center gap-2 rounded-md border border-ink-200 px-2.5 py-1.5 text-sm dark:border-ink-700 ${className}`}>
        <span className={`h-2 w-2 shrink-0 rounded-full ${GROUP_DOT[groupOf(value.group)]}`} aria-hidden />
        <span className="min-w-0 flex-1 truncate" title={value.label}>
          <span className="text-ink-500 dark:text-ink-400">{kindLabel(value.kind)}: </span>
          <span className="font-medium">{value.label}</span>
        </span>
        <button
          type="button"
          className="rounded p-0.5 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
          aria-label={t('picker.clear')}
          onClick={() => {
            onChange(null);
            setText('');
          }}
        >
          <X className="h-3.5 w-3.5" aria-hidden />
        </button>
      </div>
    );
  }

  const typed = text.trim().length;
  return (
    <div className={className}>
      <input
        id={inputId}
        className="input"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={t('picker.placeholder')}
        aria-controls={listId}
        autoComplete="off"
      />
      <div id={listId} role="status" aria-live="polite" aria-label={t('picker.resultsLabel')} className="mt-1">
        {typed > 0 && typed < MIN_SEARCH_LENGTH && <p className="text-xs text-ink-500">{t('picker.tooShort')}</p>}
        {search.loading && hits.length === 0 && <p className="text-xs text-ink-500">{t('picker.searching')}</p>}
        {search.searching && !search.loading && hits.length === 0 && (
          <p className="text-xs text-ink-500">{t('picker.none', { q: text.trim() })}</p>
        )}
        {hits.length > 0 && (
          <ul className="max-h-48 overflow-y-auto rounded-md border border-ink-200 dark:border-ink-700">
            {hits.map((h) => (
              <li key={`${h.kind}:${h.id}`}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-sm hover:bg-accent-50 dark:hover:bg-accent-500/15"
                  onClick={() => onChange(h)}
                >
                  <span className={`h-2 w-2 shrink-0 rounded-full ${GROUP_DOT[groupOf(h.group)]}`} aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{h.label}</span>
                  <span className="shrink-0 text-xs text-ink-500 dark:text-ink-400">{kindLabel(h.kind)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

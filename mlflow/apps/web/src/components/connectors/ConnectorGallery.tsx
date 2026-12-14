import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ConnectorCatalog, ConnectorSpec } from '@/api/connectorsApi';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { MaturityBadge } from '@/components/ConnectionForm';
import { useKindLabel } from '@/components/connectionForm.helpers';
import { gapMatches, groupSpecs, groupsOf, specMatches } from './connectors.helpers';

export interface ConnectorGalleryProps {
  catalog: ConnectorCatalog;
  /** Kind (or upload-format kind) that is selected now. */
  selected: string;
  onSelect: (spec: ConnectorSpec) => void;
}

/** Sources grouped by family, with a search box; a kind with `also_in` shows in each group. */
export function ConnectorGallery({ catalog, selected, onSelect }: ConnectorGalleryProps) {
  const { t } = useTranslation('connectors');
  const [query, setQuery] = useState('');
  const kindLabel = useKindLabel();
  const labelOf = (s: ConnectorSpec) => (s.legacy_form ? kindLabel(s.kind) : s.label);
  const groupName = (g: string) => t(`groups.${g}` as 'groups.files');
  const groups = useMemo(
    () =>
      groupSpecs(catalog, (s) =>
        specMatches(s, query, groupsOf(s).map((g) => t(`groups.${g}` as 'groups.files'))),
      ),
    [catalog, query, t],
  );
  const gaps = catalog.gaps.filter((g) => gapMatches(g, query));

  return (
    <div className="space-y-4">
      <div>
        <div className="flex items-center gap-1">
          <label className="field" htmlFor="connector-search">
            {t('gallery.searchLabel')}
          </label>
          <HelpTip id="connectors.search" />
        </div>
        <input
          id="connector-search"
          type="search"
          className="input w-full"
          value={query}
          placeholder={t('gallery.searchPlaceholder')}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      {groups.length === 0 && gaps.length === 0 && (
        <p className="text-sm text-ink-500">{t('gallery.noResults', { query })}</p>
      )}
      {groups.map(({ group, specs }) => (
        <section key={group} aria-label={t('gallery.groupAria', { group: groupName(group) })}>
          <h3 className="field">
            <WithHelp id={`connectors.group_${group}` as 'connectors.group_files'}>{groupName(group)}</WithHelp>
          </h3>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {specs.map((s) => {
              const installed = s.available !== false;
              const active = selected === s.kind;
              return (
                <button
                  key={`${group}:${s.kind}`}
                  type="button"
                  aria-pressed={active}
                  disabled={!installed}
                  title={s.note || undefined}
                  onClick={() => onSelect(s)}
                  className={`flex min-h-[4.5rem] flex-col items-start gap-1 rounded-[9px] border px-3 py-2 text-left text-[13px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
                    active
                      ? 'border-accent-600 bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300'
                      : 'border-ink-200 bg-white text-ink-800 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100 dark:hover:bg-ink-800'
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <span
                      aria-hidden
                      data-i18n-ignore
                      className="inline-flex h-6 min-w-[1.75rem] items-center justify-center rounded-md bg-ink-100 px-1 text-[10px] font-bold tracking-wide text-ink-700 dark:bg-ink-800 dark:text-ink-200"
                    >
                      {s.badge}
                    </span>
                    <span>{labelOf(s)}</span>
                  </span>
                  {installed ? (
                    <MaturityBadge maturity={s.maturity} />
                  ) : (
                    <span className="text-[11px] font-normal text-ink-500">
                      {t('gallery.notInstalled', { package: s.missing_package ?? s.package ?? '' })}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </section>
      ))}
      {gaps.length > 0 && (
        <details className="rounded-lg border border-ink-200 p-3 text-sm dark:border-ink-700">
          <summary className="cursor-pointer font-medium">
            <WithHelp id="connectors.gaps">{t('gallery.gapsTitle')}</WithHelp>
          </summary>
          <ul className="mt-2 space-y-2">
            {gaps.map((g) => (
              <li key={g.kind}>
                <strong>{g.label}</strong>
                <span className="block text-xs text-ink-500">{g.detail}</span>
                <span className="block text-xs text-ink-600 dark:text-ink-300">
                  {t('gallery.gapsAlternative', { text: g.alternative })}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/**
 * The "Prompts" tab of the Models section: the prompt registry. A prompt's
 * detail is `?prompt=<id>` (linkable, e.g. from a trace step). Viewers read;
 * workspace writers create versions and move aliases (the API enforces it).
 */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Plus, ScrollText, Search } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { genaiApi } from '@/api/genai';
import { formatRelativeTime } from '@/i18n/format';
import { PromptDetailView } from './PromptDetailView';
import { PromptEditorDialog } from './PromptEditorDialog';
import { useDebounced } from './useDebounced';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export function PromptsPanel({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState('');
  const q = useDebounced(search.trim());
  const [creating, setCreating] = useState(false);
  const list = useQuery({
    queryKey: ['genai-prompts', wsId, q],
    queryFn: () => genaiApi.prompts(wsId, q),
    enabled: !!wsId,
  });

  const selectedId = params.get('prompt');
  const select = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set('prompt', id);
        else next.delete('prompt');
        return next;
      },
      { replace: true },
    );

  if (selectedId) {
    return <PromptDetailView key={selectedId} wsId={wsId} promptId={selectedId} canWrite={canWrite} onBack={() => select(null)} />;
  }

  const prompts = list.data ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            {t('prompts.title')} <HelpTip id="workspace.genaiPrompt" />
          </h2>
          <p className="hint max-w-3xl">{t('prompts.intro')}</p>
        </div>
        {canWrite && (
          <button type="button" className="btn-primary" onClick={() => setCreating(true)}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden />
            {t('prompts.new')}
          </button>
        )}
      </div>
      {!canWrite && <p className="hint">{t('prompts.readOnly')}</p>}

      <div className="flex items-center gap-1">
        <label className="relative block max-w-sm">
        <span className="sr-only">{t('prompts.search')}</span>
        <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" aria-hidden />
        <input
          type="search"
          className="input w-full pl-8"
          value={search}
          maxLength={80}
          placeholder={t('prompts.search')}
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>
        <HelpTip id="deploy.trcSearch" />
      </div>

      {list.isLoading && <p className="hint">{t('detail.loading')}</p>}
      {list.isError && (
        <div className="card space-y-3" role="alert">
          <p className="error">{errorMessage(list.error)}</p>
          <button type="button" className="btn-secondary" onClick={() => void list.refetch()}>
            {t('actions.retry')}
          </button>
        </div>
      )}
      {list.data && prompts.length === 0 && !q && (
        <EmptyState
          icon={ScrollText}
          title={t('prompts.emptyTitle')}
          description={t('prompts.emptyBody')}
          extra={<EmptyNext wsId={wsId} />}
          action={canWrite ? { label: t('prompts.new'), onClick: () => setCreating(true) } : undefined}
        />
      )}
      {list.data && prompts.length === 0 && q && <p className="hint">{t('prompts.noMatch')}</p>}

      {prompts.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                <tr>
                  <th scope="col" className="px-4 py-2 text-left font-medium">{t('prompts.colName')}</th>
                  <th scope="col" className="px-4 py-2 text-left font-medium">{t('prompts.colLatest')}</th>
                  <th scope="col" className="px-4 py-2 text-left font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('prompts.colAliases')} <HelpTip id="workspace.genaiAlias" />
                    </span>
                  </th>
                  <th scope="col" className="px-4 py-2 text-left font-medium">{t('prompts.colUpdated')}</th>
                </tr>
              </thead>
              <tbody>
                {prompts.map((p) => {
                  const aliases = Object.entries(p.aliases).sort(([a], [b]) => a.localeCompare(b));
                  return (
                    <tr
                      key={p.id}
                      className="border-t border-ink-200 align-top hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40"
                    >
                      <td className="px-4 py-2">
                        <button
                          type="button"
                          className="break-all text-left font-mono font-medium hover:underline"
                          onClick={() => select(p.id)}
                        >
                          <span data-i18n-ignore>{p.name}</span>
                        </button>
                        {p.description && (
                          <p className="text-xs text-ink-500 dark:text-ink-400" data-i18n-ignore>
                            {p.description}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-2 tabular-nums">{t('prompts.version', { version: p.latest_version })}</td>
                      <td className="px-4 py-2">
                        {aliases.length ? (
                          <span className="flex flex-wrap gap-1">
                            {aliases.map(([alias, version]) => (
                              <span key={alias} className="pill-accent font-mono">
                                {t('prompts.aliasChip', { alias, version })}
                              </span>
                            ))}
                          </span>
                        ) : (
                          <span className="text-ink-400">-</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2 text-xs text-ink-500">{formatRelativeTime(p.updated_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {creating && (
        <PromptEditorDialog open onClose={() => setCreating(false)} wsId={wsId} onSaved={(id) => select(id)} />
      )}
    </div>
  );
}

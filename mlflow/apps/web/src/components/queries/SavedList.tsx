import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { History, Trash2 } from 'lucide-react';
import { queriesApi } from '@/api/endpoints';
import type { SavedQuery, SavedQueryVersion } from '@/api/queryTypes';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

interface Props {
  wsId: string;
  activeId: string | null;
  canWrite: boolean;
  onOpen: (q: SavedQuery) => void;
  onLoadVersion: (q: SavedQuery, v: SavedQueryVersion) => void;
  onDelete: (q: SavedQuery) => void;
}

function History_({ wsId, q, onLoadVersion }: { wsId: string; q: SavedQuery; onLoadVersion: Props['onLoadVersion'] }) {
  const { t } = useTranslation('queries');
  const versions = useQuery({
    queryKey: ['query-versions', wsId, q.id, q.version],
    queryFn: () => queriesApi.saved.versions(wsId, q.id),
  });
  return (
    <ul className="ml-3 mt-1 space-y-1 border-l border-ink-200 pl-2 dark:border-ink-700">
      {(versions.data?.items ?? []).map((v) => (
        <li key={v.version} className="flex items-center justify-between gap-2 text-xs text-ink-600 dark:text-ink-300">
          <span className="truncate">
            {t('saved.version', { n: v.version })} · {formatDateTime(v.created_at)} · {v.note ?? t('saved.versionNote')}
          </span>
          <button type="button" className="shrink-0 underline" onClick={() => onLoadVersion(q, v)}>
            {t('saved.loadVersion')}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Saved queries of the workspace: search, open, version history, delete. */
export function SavedList({ wsId, activeId, canWrite, onOpen, onLoadVersion, onDelete }: Props) {
  const { t } = useTranslation('queries');
  const [q, setQ] = useState('');
  const [history, setHistory] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ['saved-queries', wsId, q],
    queryFn: () => queriesApi.saved.list(wsId, q ? { q } : {}),
  });
  const items = list.data?.items ?? [];
  return (
    <section aria-labelledby="query-saved" className="space-y-2">
      <h3 id="query-saved" className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('saved.title')} <HelpTip id="data.querySaved" />
      </h3>
      <p className="flex items-center gap-1 text-xs text-ink-500">
        {t('saved.history')} <HelpTip id="data.queryHistory" />
      </p>
      <input
        aria-label={t('saved.search')}
        placeholder={t('saved.search')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900"
      />
      {list.data && items.length === 0 ? <p className="text-xs text-ink-500">{t('saved.empty')}</p> : null}
      <ul className="max-h-72 space-y-1 overflow-auto">
        {items.map((s) => (
          <li key={s.id}>
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label={t('saved.open', { name: s.name })}
                onClick={() => onOpen(s)}
                className={`min-w-0 flex-1 truncate rounded px-1.5 py-0.5 text-left text-[13px] hover:bg-ink-100 dark:hover:bg-ink-800 ${activeId === s.id ? 'font-semibold text-accent-700 dark:text-accent-300' : 'text-ink-800 dark:text-ink-100'}`}
              >
                {s.name} <span className="text-[10px] text-ink-400">{t('saved.version', { n: s.version })}</span>
              </button>
              <button
                type="button"
                aria-label={t('saved.history')}
                aria-expanded={history === s.id}
                onClick={() => setHistory(history === s.id ? null : s.id)}
                className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
              >
                <History className="h-3.5 w-3.5" />
              </button>
              {canWrite ? (
                confirm === s.id ? (
                  <Button
                    onClick={() => {
                      setConfirm(null);
                      onDelete(s);
                    }}
                  >
                    {t('saved.confirmDelete')}
                  </Button>
                ) : (
                  <button
                    type="button"
                    aria-label={t('saved.delete')}
                    onClick={() => setConfirm(s.id)}
                    className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )
              ) : null}
            </div>
            {history === s.id ? <History_ wsId={wsId} q={s} onLoadVersion={onLoadVersion} /> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

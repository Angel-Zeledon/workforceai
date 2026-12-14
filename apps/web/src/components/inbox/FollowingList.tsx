import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { inboxApi, type Watch, type WatchLevel } from '@/api/inbox';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { dyn } from './inbox.helpers';

/** Everything the person follows in the workspace, with its level and a way to stop. */
export function FollowingList({ workspaceId }: { workspaceId: string }) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const key = ['watches', workspaceId];
  const list = useQuery({ queryKey: key, queryFn: () => inboxApi.watches(workspaceId), enabled: !!workspaceId, retry: false });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['watch-state'] });
  };
  const stop = useMutation({ mutationFn: (w: Watch) => inboxApi.unwatch(w.entity_kind, w.entity_id), onSuccess: refresh });
  const level = useMutation({
    mutationFn: (v: { w: Watch; level: WatchLevel }) =>
      inboxApi.watch({
        workspace_id: v.w.workspace_id,
        entity_kind: v.w.entity_kind,
        entity_id: v.w.entity_id,
        entity_name: v.w.entity_name,
        level: v.level,
      }),
    onSuccess: refresh,
  });
  const rows = list.data ?? [];
  const err = stop.error ?? level.error;

  return (
    <section aria-label={t('following.title')} className="space-y-3">
      <h2 className="inline-flex items-center gap-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
        {t('following.title')}
        <HelpTip id="inbox.watch" />
      </h2>
      {list.isLoading ? null : rows.length === 0 ? (
        <p className="text-[13px] text-ink-500">{t('following.empty')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 dark:divide-ink-800" data-testid="following-list">
          {rows.map((w) => (
            <li key={w.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0">
                <p className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">{w.entity_name ?? w.entity_id}</p>
                <p className="text-[11px] text-ink-500">{t(`kinds.${w.entity_kind}`, { defaultValue: w.entity_kind })}</p>
              </div>
              <div className="flex items-center gap-2">
                <label htmlFor={`follow-level-${w.id}`} className="sr-only">
                  {t('watch.level')}
                </label>
                <Select
                  id={`follow-level-${w.id}`}
                  value={w.level}
                  onChange={(v) => level.mutate({ w, level: v as WatchLevel })}
                  options={(['all', 'failures', 'mute'] as const).map((l) => ({ value: l, label: t(`watch.levels.${l}`) }))}
                />
                <Button disabled={stop.isPending} onClick={() => stop.mutate(w)}>
                  {t('following.stop')}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {err && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(err)}
        </p>
      )}
    </section>
  );
}

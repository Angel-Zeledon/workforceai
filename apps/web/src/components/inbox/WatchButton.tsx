import { Bell, BellOff } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { inboxApi, type WatchLevel } from '@/api/inbox';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { dyn } from './inbox.helpers';

export interface WatchButtonProps {
  workspaceId: string;
  /** ``run``, ``deployment``, ``registered_model``, ``experiment``, ``data_source`` ... */
  entityKind: string;
  entityId: string;
  entityName?: string | null;
}

/** "Follow" on any item: you hear about its events in your inbox. Owners follow by default. */
export function WatchButton({ workspaceId, entityKind, entityId, entityName }: WatchButtonProps) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const key = ['watch-state', entityKind, entityId];
  const state = useQuery({
    queryKey: key,
    queryFn: () => inboxApi.entityActivity(entityKind, entityId, { workspace_id: workspaceId, limit: 1 }).then((r) => r.watch),
    enabled: !!workspaceId && !!entityId,
    retry: false,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['watches'] });
  };
  const follow = useMutation({
    mutationFn: (level: WatchLevel) =>
      inboxApi.watch({ workspace_id: workspaceId, entity_kind: entityKind, entity_id: entityId, entity_name: entityName, level }),
    onSuccess: refresh,
  });
  const stop = useMutation({ mutationFn: () => inboxApi.unwatch(entityKind, entityId), onSuccess: refresh });

  if (state.isLoading || !state.data) return null;
  const w = state.data;
  const busy = follow.isPending || stop.isPending;
  const err = follow.error ?? stop.error;

  return (
    <div className="inline-flex flex-wrap items-center gap-2">
      {w.watching ? (
        <Button icon={Bell} disabled={busy || w.implicit} onClick={() => stop.mutate()}>
          {w.implicit ? t('watch.ownerDefault') : t('watch.following')}
        </Button>
      ) : (
        <Button icon={w.level === 'mute' ? BellOff : Bell} disabled={busy} onClick={() => follow.mutate('all')}>
          {t('watch.follow')}
        </Button>
      )}
      <HelpTip id="inbox.watch" />
      {(w.watching || w.level === 'mute') && (
        <>
          <label htmlFor={`watch-level-${entityId}`} className="sr-only">
            {t('watch.level')}
          </label>
          <Select
            id={`watch-level-${entityId}`}
            value={w.level ?? 'all'}
            disabled={busy}
            onChange={(v) => follow.mutate(v as WatchLevel)}
            options={(['all', 'failures', 'mute'] as const).map((l) => ({ value: l, label: t(`watch.levels.${l}`) }))}
          />
        </>
      )}
      {err && (
        <span role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(err) || t('watch.error')}
        </span>
      )}
    </div>
  );
}

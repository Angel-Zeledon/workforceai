import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { UserCog } from 'lucide-react';
import { ownershipApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';

function fmtDate(iso: string): string {
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

/**
 * In-app prompt for a workspace someone wants to hand to the signed-in user.
 * Shown on every page until they answer (the email links to the same offer).
 */
export function TransferBanner() {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const incoming = useQuery({
    queryKey: ['ownership-incoming'],
    queryFn: ownershipApi.incoming,
    retry: false,
    staleTime: 60_000,
  });
  const done = async () => {
    await qc.invalidateQueries({ queryKey: ['ownership-incoming'] });
    await qc.invalidateQueries({ queryKey: ['workspaces'] });
    await qc.invalidateQueries({ queryKey: ['ownership'] });
  };
  const accept = useMutation({ mutationFn: (id: string) => ownershipApi.accept(id), onSuccess: done });
  const decline = useMutation({ mutationFn: (id: string) => ownershipApi.decline(id), onSuccess: done });

  const first = incoming.data?.[0];
  if (!first) return null;
  const busy = accept.isPending || decline.isPending;
  const error = accept.error ?? decline.error;
  return (
    <div
      role="region"
      aria-label={t('ownership.title')}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-accent-500/30 bg-accent-500/10 px-4 py-2 text-[13px] text-ink-900 dark:text-ink-50"
    >
      <UserCog className="h-4 w-4 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1">
        {t('ownership.banner.text', { from: first.from_name, workspace: first.workspace_name })}{' '}
        <span className="text-ink-600 dark:text-ink-300">
          {t('ownership.banner.expires', { date: fmtDate(first.expires_at) })}
        </span>
        {error ? (
          <span role="alert" className="error ml-2">
            {errorMessage(error)}
          </span>
        ) : null}
      </p>
      <div className="flex items-center gap-2">
        <Link to={`/workspace-transfers/${first.id}`} className="btn-ghost">
          {t('ownership.banner.review')}
        </Link>
        <Button disabled={busy} onClick={() => decline.mutate(first.id)}>
          {decline.isPending ? t('ownership.banner.declining') : t('ownership.banner.decline')}
        </Button>
        <Button variant="primary" disabled={busy} onClick={() => accept.mutate(first.id)}>
          {accept.isPending ? t('ownership.banner.accepting') : t('ownership.banner.accept')}
        </Button>
      </div>
    </div>
  );
}

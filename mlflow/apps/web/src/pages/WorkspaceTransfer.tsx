import { WithHelp } from '@/components/ui/HelpTip';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ownershipApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { PageHeader } from '@/components/ui/PageHeader';

/** /workspace-transfers/:id — where the email link lands: review, then accept or decline. */
export function WorkspaceTransfer() {
  const { t } = useTranslation('workspaces');
  const { id = '' } = useParams();
  const qc = useQueryClient();
  const offer = useQuery({
    queryKey: ['ownership-transfer', id],
    queryFn: () => ownershipApi.read(id),
    retry: false,
  });
  const done = async () => {
    await qc.invalidateQueries({ queryKey: ['ownership-transfer', id] });
    await qc.invalidateQueries({ queryKey: ['ownership-incoming'] });
    await qc.invalidateQueries({ queryKey: ['workspaces'] });
  };
  const accept = useMutation({ mutationFn: () => ownershipApi.accept(id), onSuccess: done });
  const decline = useMutation({ mutationFn: () => ownershipApi.decline(id), onSuccess: done });

  const o = offer.data;
  const error = accept.error ?? decline.error;
  return (
    <div className="mx-auto max-w-xl space-y-5">
      <PageHeader title={<WithHelp id="workspace.owner">{t('ownership.page.title', { workspace: o?.workspace_name ?? '' })}</WithHelp>} />
      {offer.isError || (o && o.status !== 'pending' && !accept.isSuccess && !decline.isSuccess) ? (
        <div className="card space-y-3">
          <p>{t('ownership.page.notAvailable')}</p>
          <Link to="/workspaces" className="btn-ghost">
            {t('ownership.page.back')}
          </Link>
        </div>
      ) : o ? (
        <div className="card space-y-4">
          {o.status === 'accepted' ? (
            <>
              <p role="status">{t('ownership.page.accepted')}</p>
              <Link to={`/workspaces/${o.workspace_id}`} className="btn-primary">
                {t('ownership.page.open')}
              </Link>
            </>
          ) : o.status === 'declined' ? (
            <>
              <p role="status">{t('ownership.page.declined')}</p>
              <Link to="/workspaces" className="btn-ghost">
                {t('ownership.page.back')}
              </Link>
            </>
          ) : (
            <>
              <p>{t('ownership.page.body', { from: o.from_name })}</p>
              <p className="hint">{t('ownership.page.reconnect', { from: o.from_name })}</p>
              {error ? (
                <p role="alert" className="error">
                  {errorMessage(error)}
                </p>
              ) : null}
              <div className="flex items-center justify-end gap-2">
                <Button disabled={accept.isPending || decline.isPending} onClick={() => decline.mutate()}>
                  {decline.isPending ? t('ownership.banner.declining') : t('ownership.banner.decline')}
                </Button>
                <Button
                  variant="primary"
                  disabled={accept.isPending || decline.isPending}
                  onClick={() => accept.mutate()}
                >
                  {accept.isPending ? t('ownership.banner.accepting') : t('ownership.banner.accept')}
                </Button>
              </div>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

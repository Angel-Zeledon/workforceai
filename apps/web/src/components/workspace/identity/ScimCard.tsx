import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { RefreshCw } from 'lucide-react';
import { scimApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ScimToken, ScimTokenCreated } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { formatDate } from '@/i18n/format';
import { CopyField } from './CopyField';

/** SCIM 2.0 provisioning: the base URL and bearer tokens for Okta / Microsoft Entra ID. */
export function ScimCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const list = useQuery({ queryKey: ['scim-tokens', wsId], queryFn: () => scimApi.list(wsId) });
  const [name, setName] = useState('');
  const [created, setCreated] = useState<ScimTokenCreated | null>(null);
  const [revoking, setRevoking] = useState<ScimToken | null>(null);
  const create = useMutation({
    mutationFn: () => scimApi.create(wsId, name.trim()),
    onSuccess: (tok) => {
      setCreated(tok);
      setName('');
      void qc.invalidateQueries({ queryKey: ['scim-tokens', wsId] });
    },
  });
  const revoke = useMutation({
    mutationFn: (tok: ScimToken) => scimApi.revoke(wsId, tok.id),
    onSuccess: () => {
      setRevoking(null);
      void qc.invalidateQueries({ queryKey: ['scim-tokens', wsId] });
    },
  });
  const tokens = list.data?.tokens ?? [];
  return (
    <Card
      header={
        <>
          <RefreshCw className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('identity.scim.title')}</span>
          <HelpTip id="workspace.scim" />
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('identity.scim.intro')}</p>
      {list.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {list.error && (
        <p role="alert" className="error">
          {errorMessage(list.error)}
        </p>
      )}
      {list.data && (
        <div className="space-y-5">
          <CopyField label={t('identity.scim.baseUrl')} value={list.data.base_url} />

          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim() && !create.isPending) create.mutate();
            }}
          >
            <div className="min-w-56 flex-1">
              <label className="field" htmlFor={`${id}-name`}>
                <span className="inline-flex items-center gap-1">
                  {t('identity.scim.tokenName')}
                  <HelpTip id="workspace.scimToken" />
                </span>
              </label>
              <input
                id={`${id}-name`}
                className="input"
                maxLength={128}
                placeholder={t('identity.scim.tokenNamePlaceholder')}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>
              {create.isPending ? t('identity.scim.creating') : t('identity.scim.create')}
            </Button>
          </form>
          {create.error && (
            <p role="alert" className="error">
              {errorMessage(create.error)}
            </p>
          )}
          {created && (
            <div className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-950">
              <p role="status" className="text-sm font-medium text-amber-900 dark:text-amber-100">
                {t('identity.scim.createdOnce', { name: created.name })}
              </p>
              <CopyField label={t('identity.scim.token')} value={created.token} />
              <Button onClick={() => setCreated(null)}>{t('identity.scim.dismiss')}</Button>
            </div>
          )}

          {tokens.length === 0 ? (
            <p className="hint">{t('identity.scim.empty')}</p>
          ) : (
            <div className="overflow-x-auto table-scroll">
              <table className="w-full text-sm">
                <thead className="text-ink-500">
                  <tr>
                    <th className="py-2 pr-3 text-left font-medium">{t('identity.scim.tokenName')}</th>
                    <th className="py-2 pr-3 text-left font-medium">{t('identity.scim.created')}</th>
                    <th className="py-2 pr-3 text-left font-medium">{t('identity.scim.lastUsed')}</th>
                    <th className="py-2 pr-3 text-left font-medium">{t('identity.scim.status')}</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {tokens.map((tok) => (
                    <tr key={tok.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                      <td className="py-2 pr-3">
                        {tok.name}{' '}
                        <code data-i18n-ignore className="text-xs text-ink-500">
                          {tok.prefix}
                        </code>
                      </td>
                      <td className="py-2 pr-3">{formatDate(tok.created_at, 'date')}</td>
                      <td className="py-2 pr-3">
                        {tok.last_used_at ? formatDate(tok.last_used_at) : t('identity.scim.never')}
                      </td>
                      <td className="py-2 pr-3">
                        {tok.revoked_at ? t('identity.scim.revoked') : t('identity.scim.active')}
                      </td>
                      <td className="py-2 text-right">
                        {!tok.revoked_at && (
                          <Button
                            className="!text-red-600 dark:!text-red-400"
                            aria-label={t('identity.scim.revokeAria', { name: tok.name })}
                            onClick={() => {
                              revoke.reset();
                              setRevoking(tok);
                            }}
                          >
                            {t('identity.scim.revoke')}
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      <ConfirmDialog
        open={!!revoking}
        title={t('identity.scim.revokeTitle', { name: revoking?.name ?? '' })}
        body={t('identity.scim.revokeBody')}
        confirmLabel={t('identity.scim.revoke')}
        pending={revoke.isPending}
        error={revoke.error ? errorMessage(revoke.error) : undefined}
        onConfirm={() => revoking && revoke.mutate(revoking)}
        onClose={() => setRevoking(null)}
      />
    </Card>
  );
}

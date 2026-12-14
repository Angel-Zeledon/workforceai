import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Lock } from 'lucide-react';
import { workspaceRolesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import type { SecurityPolicy } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

const ROWS = [
  { key: 'require_mfa', label: 'identity.policy.requireMfa', hint: 'identity.policy.requireMfaHint', help: 'workspace.requireMfa' },
  { key: 'sso_satisfies_mfa', label: 'identity.policy.ssoSatisfies', hint: 'identity.policy.ssoSatisfiesHint', help: 'workspace.ssoSatisfiesMfa' },
  { key: 'group_role_sync', label: 'identity.policy.groupSync', hint: 'identity.policy.groupSyncHint', help: 'workspace.groupRoleSync' },
] as const satisfies readonly { key: keyof SecurityPolicy; label: string; hint: string; help: HelpId }[];

/** Two-step verification requirement and identity-provider role sync for the workspace. */
export function SecurityPolicyCard({ wsId, canManage }: { wsId: string; canManage: boolean }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const policy = useQuery({
    queryKey: ['security-policy', wsId],
    queryFn: () => workspaceRolesApi.securityPolicy(wsId),
  });
  const [draft, setDraft] = useState<SecurityPolicy | null>(null);
  useEffect(() => {
    if (policy.data) setDraft(policy.data);
  }, [policy.data]);
  const save = useMutation({
    mutationFn: (next: SecurityPolicy) => workspaceRolesApi.saveSecurityPolicy(wsId, next),
    onSuccess: (data) => {
      qc.setQueryData(['security-policy', wsId], data);
      void qc.invalidateQueries({ queryKey: ['group-mappings', wsId] });
    },
  });
  const needsOwnMfa = parseApiError(save.error).code === 'mfa_policy_needs_your_mfa';
  const dirty =
    !!draft && !!policy.data && ROWS.some((r) => draft[r.key] !== policy.data![r.key]);

  return (
    <Card
      header={
        <>
          <Lock className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('identity.policy.title')}</span>
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('identity.policy.intro')}</p>
      {policy.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {policy.error && (
        <p role="alert" className="error">
          {errorMessage(policy.error)}
        </p>
      )}
      {draft && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (dirty) save.mutate(draft);
          }}
        >
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {ROWS.map((row) => (
              <li key={row.key} className="flex items-center justify-between gap-4 py-3">
                <div>
                  <p className="inline-flex items-center gap-1 text-sm font-medium text-ink-900 dark:text-ink-50">
                    {t(row.label)}
                    <HelpTip id={row.help} />
                  </p>
                  <p className="text-xs text-ink-500">{t(row.hint)}</p>
                </div>
                <Switch
                  aria-label={t(row.label)}
                  checked={draft[row.key]}
                  disabled={!canManage || save.isPending || (row.key === 'sso_satisfies_mfa' && !draft.require_mfa)}
                  onChange={(v) => setDraft({ ...draft, [row.key]: v })}
                />
              </li>
            ))}
          </ul>
          {needsOwnMfa ? (
            <div
              role="alert"
              className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100"
            >
              <p className="font-medium">{t('identity.policy.needsYourMfaTitle')}</p>
              <p className="mt-1">{errorMessage(save.error)}</p>
              <Link to="/account?tab=security" className="mt-2 inline-block text-accent-700 underline dark:text-accent-400">
                {t('identity.policy.setUpMfa')}
              </Link>
            </div>
          ) : (
            save.error && (
              <p role="alert" className="error mt-3">
                {errorMessage(save.error)}
              </p>
            )
          )}
          {canManage ? (
            <div className="mt-3 flex items-center gap-3">
              <Button type="submit" variant="primary" disabled={!dirty || save.isPending}>
                {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
              </Button>
              {save.isSuccess && !dirty && (
                <span role="status" className="text-sm text-ink-500">
                  {t('states.saved', { ns: 'common' })}
                </span>
              )}
            </div>
          ) : (
            <p className="hint mt-3">{t('identity.adminOnly')}</p>
          )}
        </form>
      )}
    </Card>
  );
}

/**
 * Settings > SSO & provisioning: the workspace's sign-in policy (two-step
 * verification requirement, identity-provider role sync), SAML 2.0 single
 * sign-on, SCIM provisioning tokens and identity-provider group -> role
 * mappings. (OpenID Connect single sign-on stays in Settings > Security.)
 *
 * Members can read the policy (it explains a 403); everything else is for
 * workspace owners and admins, and the API enforces that.
 */
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { workspaceRolesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { SecurityPolicyCard } from '@/components/workspace/identity/SecurityPolicyCard';
import { SamlCard } from '@/components/workspace/identity/SamlCard';
import { ScimCard } from '@/components/workspace/identity/ScimCard';
import { GroupMappingsCard } from '@/components/workspace/identity/GroupMappingsCard';
import { settingsPath } from '@/nav/settingsSections';

export function WorkspaceIdentity() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const mine = useQuery({
    queryKey: ['my-permissions', wsId],
    queryFn: () => workspaceRolesApi.myPermissions(wsId),
    enabled: !!wsId,
  });
  const canManage = !!mine.data?.permissions.includes('settings.manage');
  return (
    <div className="space-y-6">
      <SectionHeader title={t('identity.title')} description={t('identity.subtitle')} />
      {mine.error && (
        <p role="alert" className="error">
          {errorMessage(mine.error)}
        </p>
      )}
      <SecurityPolicyCard wsId={wsId} canManage={canManage} />
      {mine.data && !canManage && <p className="hint">{t('identity.adminOnlyPage')}</p>}
      {canManage && (
        <>
          <SamlCard wsId={wsId} />
          <p className="hint">
            {t('identity.oidcElsewhere')}{' '}
            <Link to={settingsPath(wsId, 'security')} className="text-accent-700 underline dark:text-accent-400">
              {t('identity.oidcLink')}
            </Link>
          </p>
          <ScimCard wsId={wsId} />
          <GroupMappingsCard wsId={wsId} />
        </>
      )}
    </div>
  );
}

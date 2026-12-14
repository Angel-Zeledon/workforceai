/**
 * Display names of workspace roles and permissions. Both lists come from
 * the API's permission catalogue; a value this build has no string for is
 * shown as its id instead of failing.
 */
import { useTranslation } from 'react-i18next';

/** Label of a built-in role (`admin:roles.*`), the raw id for a role this build does not know. */
export function useRoleLabel(): (role: string) => string {
  const { t, i18n } = useTranslation('admin');
  return (role: string) => (i18n.exists(`admin:roles.${role}`) ? t(`roles.${role}` as 'roles.owner') : role);
}

/** Label of a permission key (`settings:roles.perm.<key>`), the key itself when unknown. */
export function usePermissionLabel(): (key: string) => string {
  const { t, i18n } = useTranslation('settings');
  return (key: string) => (i18n.exists(`settings:roles.perm.${key}`) ? t(`roles.perm.${key}` as 'roles.title') : key);
}

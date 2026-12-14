/**
 * Sections of the workspace Settings hub (`pages/WorkspaceSettings.tsx`).
 *
 * URL shape: `/workspaces/:wsId/settings` (General) and
 * `/workspaces/:wsId/settings/:settingsTab` with one of `SETTINGS_SECTIONS`.
 * Sub-areas inside a section are addressed by hash (`#llm`, `#webhooks`).
 *
 * `LEGACY_SETTINGS_REDIRECTS` is the redirect table N2 turns into
 * `<Navigate replace>` routes.
 */

export const SETTINGS_SECTIONS = [
  'general',
  'members',
  'roles',
  'usage',
  'security',
  'identity',
  'connections',
  'integrations',
  'automation',
  'compute',
  'environments',
  'templates',
  'clients',
  'knowledge',
  'metrics',
  'costs',
] as const;

export type SettingsSection = (typeof SETTINGS_SECTIONS)[number];

/** `nav:crumbs.*` key holding each section's label. */
export const SETTINGS_SECTION_LABELS: Record<SettingsSection, string> = {
  general: 'general',
  members: 'members',
  roles: 'roles',
  usage: 'usagePlan',
  security: 'security',
  identity: 'identity',
  connections: 'connections',
  integrations: 'integrations',
  automation: 'automation',
  compute: 'compute',
  environments: 'environments',
  templates: 'templates',
  clients: 'clients',
  knowledge: 'knowledge',
  metrics: 'metrics',
  costs: 'costs',
};

export function isSettingsSection(value: string | undefined): value is SettingsSection {
  return !!value && (SETTINGS_SECTIONS as readonly string[]).includes(value);
}

/** URL of a settings section, optionally a sub-area (`hash`, without `#`). */
export function settingsPath(wsId: string, section: SettingsSection = 'general', hash?: string): string {
  const base = `/workspaces/${wsId}/settings`;
  const path = section === 'general' ? base : `${base}/${section}`;
  return hash ? `${path}#${hash}` : path;
}

/** Old page path suffix (after `/workspaces/:wsId`) -> new section + sub-area. */
export const LEGACY_SETTINGS_REDIRECTS: Record<string, { section: SettingsSection; hash?: string }> = {
  '/admin': { section: 'general' },
  '/members': { section: 'members' },
  '/billing': { section: 'usage' },
  '/connections': { section: 'connections', hash: 'connections' },
  '/secrets': { section: 'connections', hash: 'secrets' },
  '/llm': { section: 'integrations', hash: 'llm' },
  '/admin/integrations': { section: 'integrations' },
  '/webhooks': { section: 'integrations', hash: 'webhooks' },
  '/git': { section: 'integrations', hash: 'git' },
  '/schedules': { section: 'automation' },
  '/scheduled-reports': { section: 'automation', hash: 'scheduled-reports' },
  '/templates': { section: 'templates' },
};

/**
 * Sections of the workspace Settings hub (`pages/WorkspaceSettings.tsx`).
 *
 * URL shape: `/workspaces/:wsId/settings` (General) and
 * `/workspaces/:wsId/settings/:settingsTab` with one of `SETTINGS_SECTIONS`.
 * Sub-areas inside a section are addressed by hash (`#llm`, `#webhooks`).
 *
 * Settings keeps admin configuration only (nav-personas, U§5): the daily-work
 * places that used to live here (Knowledge, Metrics, Costs, Automation,
 * Templates) are workspace pages now; `MOVED_SETTINGS_SECTIONS` sends their
 * old URLs there.
 *
 * `LEGACY_SETTINGS_REDIRECTS` is the redirect table N2 turns into
 * `<Navigate replace>` routes.
 */

export const SETTINGS_SECTIONS = [
  'general',
  'members',
  'roles',
  'security',
  'identity',
  'usage',
  'connections',
  'integrations',
  'compute',
  'environments',
  'clients',
] as const;

export type SettingsSection = (typeof SETTINGS_SECTIONS)[number];

/** Sub-nav headings of the Settings hub: who the section is for. */
export const SETTINGS_GROUPS: readonly { id: 'workspace' | 'platform'; sections: readonly SettingsSection[] }[] = [
  { id: 'workspace', sections: ['general', 'members', 'roles', 'security', 'identity', 'usage'] },
  { id: 'platform', sections: ['connections', 'integrations', 'compute', 'environments', 'clients'] },
];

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
  compute: 'compute',
  environments: 'environments',
  clients: 'clients',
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

/**
 * Former settings sections that are workspace pages now: slug -> path suffix
 * (after `/workspaces/:wsId`). `hashes` sends a sub-area to its own page.
 * In-flight branches that add a settings section for a daily-work place
 * (`semantic`, scheduled reports) are redirected here too.
 */
export const MOVED_SETTINGS_SECTIONS: Record<string, { to: string; hashes?: Record<string, string> }> = {
  knowledge: { to: '/knowledge' },
  metrics: { to: '/metrics', hashes: { 'model-breadth': '/model-extensions' } },
  costs: { to: '/costs' },
  automation: { to: '/schedules', hashes: { 'scheduled-reports': '/subscriptions' } },
  templates: { to: '/templates' },
  semantic: { to: '/semantic-models' },
};

/** Where an old `/settings/<slug>#<hash>` URL lives now, or `undefined` when it is still a settings section. */
export function movedSettingsTarget(wsId: string, slug: string | undefined, hash = ''): string | undefined {
  const moved = slug ? MOVED_SETTINGS_SECTIONS[slug] : undefined;
  if (!moved) return undefined;
  const h = hash.replace(/^#/, '');
  const sub = h ? moved.hashes?.[h] : undefined;
  return `/workspaces/${wsId}${sub ?? moved.to}`;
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
};

/** Old Models-page tabs that are AI pages now: `?tab=` value -> path suffix. */
export const MOVED_MODEL_TABS: Record<string, string> = {
  llms: '/llm-endpoints',
  prompts: '/prompts',
  traces: '/traces',
  finetune: '/finetune',
  agents: '/agents',
};

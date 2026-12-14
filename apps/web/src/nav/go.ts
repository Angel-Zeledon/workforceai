/**
 * `/go/:section` deep links (docs and learning site, "Try it in mymlflow").
 * Resolves a section id to a page in the reader's current context: the last
 * project (nav memory) or, failing that, the last workspace. Sections that
 * live inside a project fall back to that workspace's Projects page.
 */
import { readNavMemory } from '@/nav/lastProject';

/** Every section id the docs and learning content link to. */
export const GO_SECTIONS = [
  'overview',
  'data',
  'pipelines',
  'runs',
  'models',
  'deployments',
  'use-cases',
  'settings',
  'account',
  // nav-personas: Home, Projects and the pages that left Settings / Models.
  'home',
  'projects',
  'inbox',
  'knowledge',
  'metrics',
  'costs',
  'schedules',
  'templates',
  'llm-endpoints',
  'prompts',
  'traces',
  'workflows',
] as const;
export type GoSection = (typeof GO_SECTIONS)[number];

/** Friendly aliases that land on a tab or sub-page of a section. */
const ALIASES: Record<string, string> = {
  'new-pipeline': 'pipelines',
  monitoring: 'deployments?tab=health',
  health: 'deployments?tab=health',
  approvals: 'models?tab=approvals',
  lineage: 'models?tab=lineage',
  'api-keys': 'account?tab=api-keys',
  llms: 'llm-endpoints',
  orchestration: 'workflows',
};

/** Workspace pages addressed by the same slug as their URL. */
const WORKSPACE_PAGES = new Set(['projects', 'inbox', 'knowledge', 'metrics', 'costs', 'schedules', 'templates', 'llm-endpoints', 'prompts', 'traces']);

export function goPath(userId: string | null | undefined, rawSection: string | undefined): string {
  const mem = readNavMemory(userId);
  const alias = ALIASES[rawSection ?? ''];
  const [section, query] = (alias ?? rawSection ?? '').split('?') as [string, string | undefined];
  const suffix = query ? `?${query}` : '';
  if (section === 'account') return `/account${suffix}`;

  const wsId = mem.last?.wsId ?? mem.lastWorkspace;
  if (!wsId) return '/workspaces';
  const ws = `/workspaces/${encodeURIComponent(wsId)}`;
  const projectId = mem.last?.wsId === wsId ? mem.last.projectId : mem.byWorkspace[wsId];
  const project = projectId ? `${ws}/projects/${encodeURIComponent(projectId)}` : undefined;

  if (WORKSPACE_PAGES.has(section)) return `${ws}/${section}${suffix}`;
  switch (section) {
    case 'home':
      return ws;
    case 'workflows':
      return `${ws}/orchestration`;
    case 'data':
      return `${ws}/datasets${suffix}`;
    case 'models':
      return `${ws}/models${suffix}`;
    case 'deployments':
      return `${ws}/deployments${suffix}`;
    case 'use-cases':
      return `${ws}/use-cases`;
    case 'settings':
      return `${ws}/settings`;
    case 'pipelines':
      return project ? `${project}/pipeline-studio` : ws;
    case 'runs':
      return project ? `${project}/runs` : ws;
    default:
      // `overview` and any unknown id: the project overview.
      return project ?? ws;
  }
}

/**
 * Areas whose pages arrived with wave-1 branches (nav-personas seam). INT22b: every one is a real
 * page now and no nav item is `placeholder`; the table stays as a record of where each came from.
 *
 * Each one already has its route, nav item, breadcrumb and page title; the
 * route renders `<AreaPlaceholder area=...>` until the branch merges. To plug
 * a page in, swap the element of its `<Route>` in `App.tsx` (one line) and
 * drop `placeholder: true` from its item in `NAV_GROUPS`.
 *
 * | area          | route id                | arrives with                     |
 * |---------------|-------------------------|----------------------------------|
 * | inbox         | workspace.inbox         | inbox-activity                   |
 * | requests      | workspace.requests      | requests-materialize             |
 * | transforms    | workspace.transforms    | de-transforms                    |
 * | queries       | workspace.queries       | analyst-sql                      |
 * | explore       | workspace.explore       | analyst-pivot                    |
 * | dashboards    | workspace.dashboards    | analyst-dash                     |
 * | semantic      | workspace.semantic      | bi-semantic                      |
 * | subscriptions | workspace.subscriptions | analyst-reports                  |
 * | agents        | workspace.agents        | agentcore + agents-ship          |
 */
import type { Persona } from '@/nav/personas';
import type { NavSection } from '@/nav/routes';

export const PLACEHOLDER_AREAS = [
  'inbox',
  'requests',
  'transforms',
  'queries',
  'explore',
  'dashboards',
  'semantic',
  'subscriptions',
  'agents',
] as const;
export type PlaceholderArea = (typeof PLACEHOLDER_AREAS)[number];

export interface AreaDef {
  /** Nav section (label of the page title). */
  section: NavSection;
  /** Who it is mostly for (chips on the page). */
  personas: readonly Persona[];
  /** What to use meanwhile: path suffixes after `/workspaces/:wsId` with a `nav:sections.*` label. */
  meanwhile: readonly { to: string; label: string }[];
}

export const AREAS: Record<PlaceholderArea, AreaDef> = {
  inbox: { section: 'inbox', personas: ['de', 'ds', 'da', 'mle', 'ae'], meanwhile: [{ to: '/models?tab=approvals', label: 'models' }, { to: '/runs', label: 'runs' }] },
  requests: { section: 'requests', personas: ['da', 'ds'], meanwhile: [{ to: '/start', label: 'start' }, { to: '/projects', label: 'projects' }] },
  transforms: { section: 'transforms', personas: ['de'], meanwhile: [{ to: '/prepare', label: 'prepare' }, { to: '/orchestration', label: 'workflows' }] },
  queries: { section: 'queries', personas: ['da', 'de', 'ds'], meanwhile: [{ to: '/start', label: 'start' }, { to: '/datasets', label: 'data' }] },
  explore: { section: 'explore', personas: ['da'], meanwhile: [{ to: '/start', label: 'start' }, { to: '/customers', label: 'customers' }] },
  dashboards: { section: 'dashboards', personas: ['da', 'mle'], meanwhile: [{ to: '/reports', label: 'reports' }, { to: '/runs/charts', label: 'runs' }] },
  semantic: { section: 'semantic', personas: ['da', 'de'], meanwhile: [{ to: '/metrics', label: 'metrics' }] },
  subscriptions: { section: 'subscriptions', personas: ['da', 'mle'], meanwhile: [{ to: '/schedules', label: 'schedules' }, { to: '/reports', label: 'reports' }] },
  agents: { section: 'agents', personas: ['ae'], meanwhile: [{ to: '/rag', label: 'rag' }, { to: '/llm-endpoints', label: 'llmEndpoints' }, { to: '/traces', label: 'traces' }] },
};

/** Who the Science area is mostly for (the menu group stays Analyze; personas only reorder groups). */
export const SCIENCE_PERSONAS: readonly Persona[] = ['ds', 'da', 'mle'];

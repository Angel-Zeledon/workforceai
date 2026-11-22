/** Pure helpers for the demo components (`Demo.tsx`). */

import type { DemoSession } from '@/api/types';

/** `detail.code` of the 409 a network gets once it has used its demo. */
export const DEMO_ALREADY_USED_CODE = 'demo_already_used';

/** The structured `{code, message}` detail of an API error, if it has one. */
export function errorDetail(err: unknown): { code?: string; message?: string } | null {
  const detail = (err as { response?: { data?: { detail?: unknown } } } | null)?.response?.data
    ?.detail;
  return detail && typeof detail === 'object' ? (detail as { code?: string; message?: string }) : null;
}

/** Where a new demo lands: its seeded pipeline, else the project, else the workspace. */
export function demoLandingPath(s: DemoSession): string {
  const { workspace_id: ws, project_id: project, pipeline_spec_id: spec } = s.demo;
  if (project && spec) return `/workspaces/${ws}/projects/${project}/pipeline-studio/${spec}`;
  if (project) return `/workspaces/${ws}/projects/${project}`;
  return `/workspaces/${ws}`;
}

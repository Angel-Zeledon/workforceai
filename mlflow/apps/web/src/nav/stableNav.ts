/**
 * Stable sidebar targets (revision 2026-11-22): the sidebar lists the same
 * items on every screen; this decides where each one goes for the current
 * context. Pure, so it is unit-tested without the shell.
 */
import { hrefFor } from '@/nav/resolve';
import { routeById, type NavItemDef } from '@/nav/routes';

export interface NavTarget {
  /** Link target. A sidebar click always navigates; it never opens a popover. */
  to: string;
}

export interface NavTargetCtx {
  wsId?: string;
  /** Project of the current page / URL, if any. */
  projectId?: string;
  /** Last project the user opened in this workspace (nav memory). */
  rememberedProjectId?: string;
  /**
   * Ids of the projects of the workspace, once loaded (`undefined` while
   * loading). Used to drop a stale remembered project and to find the only one.
   */
  projectIds?: readonly string[];
}

/**
 * Project-level items resolve a target without asking:
 * 1. the project in the URL; else
 * 2. the last project opened in this workspace (if it still exists); else
 * 3. the workspace's only project; else
 * 4. the item's workspace-wide page (all projects, with a project column).
 * Items with a workspace-level page (data, models, deployments) carry the
 * project as a filter when there is one. Projects: the project list.
 * No workspace at all: the workspace list.
 */
export function resolveNavTarget(item: NavItemDef, ctx: NavTargetCtx): NavTarget {
  if (!ctx.wsId) return { to: '/' };
  const wsId = ctx.wsId;
  if (item.scope === 'workspace') return { to: hrefFor(routeById(item.routeId), { wsId }, 'workspace')! };
  const remembered =
    ctx.rememberedProjectId && (!ctx.projectIds || ctx.projectIds.includes(ctx.rememberedProjectId))
      ? ctx.rememberedProjectId
      : undefined;
  const only = ctx.projectIds?.length === 1 ? ctx.projectIds[0] : undefined;
  const projectId = ctx.projectId ?? remembered ?? only;
  if (projectId) return { to: hrefFor(routeById(item.routeId), { wsId, projectId }, 'project')! };
  const fallback = routeById(item.scope === 'project' ? (item.workspaceRouteId ?? 'workspace.projects') : item.routeId);
  return { to: hrefFor(fallback, { wsId }, 'workspace')! };
}

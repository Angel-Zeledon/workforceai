/**
 * Stable sidebar targets (revision 2026-11-22): the sidebar lists the same
 * items on every screen; this decides where each one goes for the current
 * context. Pure, so it is unit-tested without the shell.
 */
import { hrefFor } from '@/nav/resolve';
import { routeById, type NavItemDef } from '@/nav/routes';

/** Window event the shell fires to open the project picker (context switcher). */
export const OPEN_PROJECT_PICKER_EVENT = 'mlflow:open-project-picker';

export function requestProjectPicker(): void {
  window.dispatchEvent(new CustomEvent(OPEN_PROJECT_PICKER_EVENT));
}

export interface NavTarget {
  /** Link target, when the item can navigate right now. */
  to?: string;
  /** True when there is no project to open: the item opens the picker instead. */
  picker?: boolean;
}

export interface NavTargetCtx {
  wsId?: string;
  /** Project of the current page, if any. */
  projectId?: string;
  /** Last-used project of this workspace (nav memory). */
  rememberedProjectId?: string;
}

/**
 * - Current project wins, then the remembered one.
 * - Project-only sections with no project: picker.
 * - Sections with a workspace-level page (data, models, deployments) with no
 *   project: that page, unfiltered.
 * - Projects: always the workspace's project list.
 * - No workspace at all: the workspace list.
 */
export function resolveNavTarget(item: NavItemDef, ctx: NavTargetCtx): NavTarget {
  if (!ctx.wsId) return { to: '/' };
  const route = routeById(item.routeId);
  if (item.scope === 'workspace') return { to: hrefFor(route, { wsId: ctx.wsId }, 'workspace') };
  const projectId = ctx.projectId ?? ctx.rememberedProjectId;
  if (projectId) return { to: hrefFor(route, { wsId: ctx.wsId, projectId }, 'project') };
  if (item.scope === 'either') return { to: hrefFor(route, { wsId: ctx.wsId }, 'workspace') };
  return { picker: true };
}

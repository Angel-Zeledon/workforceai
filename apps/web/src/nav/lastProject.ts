/**
 * Last-project memory (spec 2.3): after sign-in, and when a workspace or the
 * logo is opened, land on the last project the user visited; fall back to the
 * last workspace's Projects page, then to the workspace list.
 *
 * Stored per user in localStorage. Every access is wrapped in try/catch:
 * private windows and blocked storage simply mean "no memory".
 */
import { useEffect } from 'react';
import { useAuthStore } from '@/state/auth';
import { useNavContext } from '@/nav/useNavContext';

export interface NavMemory {
  /** Last project visited (any workspace). */
  last?: { wsId: string; projectId: string };
  /** Last workspace visited. */
  lastWorkspace?: string;
  /** Last project per workspace. */
  byWorkspace: Record<string, string>;
}

const PREFIX = 'mlflow.nav-memory.v1:';
const keyFor = (userId: string | null | undefined) => `${PREFIX}${userId || 'anonymous'}`;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** The stored memory of a user; empty when missing, corrupt or unreadable. */
export function readNavMemory(userId: string | null | undefined): NavMemory {
  const empty: NavMemory = { byWorkspace: {} };
  try {
    const raw = localStorage.getItem(keyFor(userId));
    if (!raw) return empty;
    const v: unknown = JSON.parse(raw);
    if (!isRecord(v)) return empty;
    const out: NavMemory = { byWorkspace: {} };
    if (isRecord(v.last) && typeof v.last.wsId === 'string' && typeof v.last.projectId === 'string') {
      out.last = { wsId: v.last.wsId, projectId: v.last.projectId };
    }
    if (typeof v.lastWorkspace === 'string') out.lastWorkspace = v.lastWorkspace;
    if (isRecord(v.byWorkspace)) {
      for (const [ws, p] of Object.entries(v.byWorkspace)) if (typeof p === 'string') out.byWorkspace[ws] = p;
    }
    return out;
  } catch {
    return empty;
  }
}

function write(userId: string | null | undefined, mem: NavMemory): void {
  try {
    localStorage.setItem(keyFor(userId), JSON.stringify(mem));
  } catch {
    /* storage full or blocked: memory is best-effort */
  }
}

/** Records a project visit (also makes its workspace the last workspace). */
export function rememberProject(userId: string | null | undefined, wsId: string, projectId: string): void {
  const mem = readNavMemory(userId);
  if (mem.last?.wsId === wsId && mem.last.projectId === projectId && mem.lastWorkspace === wsId) return;
  write(userId, {
    last: { wsId, projectId },
    lastWorkspace: wsId,
    byWorkspace: { ...mem.byWorkspace, [wsId]: projectId },
  });
}

/** Records a workspace-level visit (does not clear the project memory). */
export function rememberWorkspace(userId: string | null | undefined, wsId: string): void {
  const mem = readNavMemory(userId);
  if (mem.lastWorkspace === wsId) return;
  write(userId, { ...mem, lastWorkspace: wsId });
}

/** Drops a project that is gone or no longer accessible (404 / 403 on landing). */
export function forgetProject(userId: string | null | undefined, projectId: string): void {
  const mem = readNavMemory(userId);
  const byWorkspace = Object.fromEntries(
    Object.entries(mem.byWorkspace).filter(([, p]) => p !== projectId),
  );
  write(userId, {
    ...mem,
    last: mem.last?.projectId === projectId ? undefined : mem.last,
    byWorkspace,
  });
}

const projectPath = (wsId: string, projectId: string) => `/workspaces/${wsId}/projects/${projectId}`;

/** Where to go after sign-in: last project, else last workspace's Projects, else `/`. */
export function landingPath(userId: string | null | undefined): string {
  const mem = readNavMemory(userId);
  if (mem.last) return projectPath(mem.last.wsId, mem.last.projectId);
  if (mem.lastWorkspace) return `/workspaces/${mem.lastWorkspace}`;
  return '/';
}

/** Where opening a workspace (switcher, logo) goes: its last project, else its Projects page. */
export function workspaceLandingPath(userId: string | null | undefined, wsId: string): string {
  const projectId = readNavMemory(userId).byWorkspace[wsId];
  return projectId ? projectPath(wsId, projectId) : `/workspaces/${wsId}`;
}

/**
 * Mount once in the shell: records the project (or workspace) of every page
 * visited, once its data has loaded (so a URL the user cannot open is never
 * remembered).
 */
export function useTrackLastProject(): void {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const nav = useNavContext();
  const { level, wsId, projectId } = nav;
  const projectLoaded = !!nav.entities.project && nav.entities.project.id === projectId;
  const workspaceLoaded = !!nav.entities.workspace && nav.entities.workspace.id === wsId;
  useEffect(() => {
    if (!userId || !wsId) return;
    if (level === 'project' && projectId && projectLoaded) rememberProject(userId, wsId, projectId);
    else if (level === 'workspace' && workspaceLoaded) rememberWorkspace(userId, wsId);
  }, [userId, level, wsId, projectId, projectLoaded, workspaceLoaded]);
}

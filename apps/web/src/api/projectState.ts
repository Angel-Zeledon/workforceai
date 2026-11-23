/**
 * The signed-in person's own state in a project (`/projects/:id/my-state`):
 * what they last opened in each step, and unsaved pipeline drafts. Follows
 * them to another device; nobody else can read it.
 */
import { api } from '@/api/client';

export interface ProjectStateItem<T = unknown> {
  key: string;
  /** `null` when nothing is stored. */
  value: T | null;
  updated_at: string | null;
}

const base = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/my-state`;
const one = (projectId: string, key: string) => `${base(projectId)}/${encodeURIComponent(key)}`;

export const projectStateApi = {
  get: (projectId: string, key: string) =>
    api.get<ProjectStateItem>(one(projectId, key)).then((r) => r.data),
  list: (projectId: string, prefix: string) =>
    api
      .get<{ items: ProjectStateItem[] }>(base(projectId), { params: { prefix } })
      .then((r) => r.data.items),
  put: (projectId: string, key: string, value: object) =>
    api.put<ProjectStateItem>(one(projectId, key), { value }).then((r) => r.data),
  remove: (projectId: string, key: string) => api.delete(one(projectId, key)).then(() => undefined),
};

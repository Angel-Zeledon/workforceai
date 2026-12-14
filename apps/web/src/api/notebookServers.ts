/**
 * Wave 13 endpoints: real server-side notebooks, notebook versions / git / jobs
 * and the CLI device sign-in. Kept in their own module (re-exported from
 * `endpoints.ts`) so the notebook pages that only need these do not pull in
 * the whole endpoint catalogue.
 */
import { api } from '@/api/client';
import type {
  DeviceApproveResult,
  NotebookGitResult,
  NotebookLiteKey,
  NotebookParameters,
  NotebookPipelineStep,
  NotebookRun,
  NotebookServer,
  NotebookServerConnect,
  NotebookServerOpen,
  NotebookServerSizes,
  NotebookServerStart,
  NotebookServerUsage,
  NotebookVersion,
  NotebookVersionContent,
  NotebookVersionDiff,
} from '@/api/types';

export const notebookServersApi = {
  sizes: (workspace_id: string, agent_id?: string | null) =>
    api
      .get<NotebookServerSizes>(`/workspaces/${workspace_id}/notebook-servers/sizes`, {
        params: agent_id ? { agent_id } : undefined,
      })
      .then((r) => r.data),
  usage: (workspace_id: string) =>
    api
      .get<NotebookServerUsage>(`/workspaces/${workspace_id}/notebook-servers/usage`)
      .then((r) => r.data),
  list: (workspace_id: string, all = false) =>
    api
      .get<NotebookServer[]>(`/workspaces/${workspace_id}/notebook-servers`, {
        params: all ? { all: true } : undefined,
      })
      .then((r) => r.data),
  start: (workspace_id: string, body: NotebookServerStart) =>
    api
      .post<NotebookServer>(`/workspaces/${workspace_id}/notebook-servers`, body)
      .then((r) => r.data),
  get: (server_id: string) =>
    api.get<NotebookServer>(`/notebook-servers/${server_id}`).then((r) => r.data),
  stop: (server_id: string) =>
    api.delete<NotebookServer>(`/notebook-servers/${server_id}`).then((r) => r.data),
  open: (server_id: string) =>
    api.post<NotebookServerOpen>(`/notebook-servers/${server_id}/open`).then((r) => r.data),
  connect: (server_id: string) =>
    api
      .get<NotebookServerConnect>(`/notebook-servers/${server_id}/connect`)
      .then((r) => r.data),
  liteKey: (workspace_id: string) =>
    api
      .post<NotebookLiteKey>(`/workspaces/${workspace_id}/notebook-lite-key`)
      .then((r) => r.data),
};

export const notebookMgmtApi = {
  versions: (notebook_id: string) =>
    api.get<NotebookVersion[]>(`/notebooks/${notebook_id}/versions`).then((r) => r.data),
  version: (notebook_id: string, version: number) =>
    api
      .get<NotebookVersionContent>(`/notebooks/${notebook_id}/versions/${version}`)
      .then((r) => r.data),
  restore: (notebook_id: string, version: number) =>
    api
      .post<{ restored_from: number; version: number }>(
        `/notebooks/${notebook_id}/versions/${version}/restore`,
      )
      .then((r) => r.data),
  diff: (notebook_id: string, from: number, to: number) =>
    api
      .get<NotebookVersionDiff>(`/notebooks/${notebook_id}/versions/${from}/diff/${to}`)
      .then((r) => r.data),
  gitPush: (notebook_id: string, body: { message?: string; strip_outputs?: boolean } = {}) =>
    api.post<NotebookGitResult>(`/notebooks/${notebook_id}/git/push`, body).then((r) => r.data),
  gitPull: (notebook_id: string) =>
    api.post<NotebookGitResult>(`/notebooks/${notebook_id}/git/pull`).then((r) => r.data),
  parameters: (notebook_id: string) =>
    api.get<NotebookParameters>(`/notebooks/${notebook_id}/parameters`).then((r) => r.data),
  submitRun: (
    notebook_id: string,
    body: { parameters?: Record<string, unknown>; version?: number | null; agent_id?: string | null },
  ) => api.post<NotebookRun>(`/notebooks/${notebook_id}/runs`, body).then((r) => r.data),
  runs: (notebook_id: string) =>
    api.get<NotebookRun[]>(`/notebooks/${notebook_id}/runs`).then((r) => r.data),
  run: (run_id: string) => api.get<NotebookRun>(`/notebook-runs/${run_id}`).then((r) => r.data),
  cancelRun: (run_id: string) =>
    api.post<NotebookRun>(`/notebook-runs/${run_id}/cancel`).then((r) => r.data),
  runOutput: (run_id: string) =>
    api
      .get<Blob>(`/notebook-runs/${run_id}/output`, { responseType: 'blob' })
      .then((r) => r.data),
  pipelineStep: (notebook_id: string) =>
    api
      .get<NotebookPipelineStep>(`/notebooks/${notebook_id}/pipeline-step`)
      .then((r) => r.data),
};

export const deviceAuthApi = {
  approve: (user_code: string, approve: boolean) =>
    api
      .post<DeviceApproveResult>('/auth/device/approve', { user_code, approve })
      .then((r) => r.data),
};

/** Dashboard depth: schema, maps, templates, drill-through rows, export and dashboard comments. */
import { api } from '@/api/client';
import type { CommentRead } from '@/api/types';
import type {
  DashboardComment,
  DashboardDetail,
  DashboardSchema,
  DashboardTemplateList,
  MapGeometry,
  PanelRows,
  RenderFilters,
} from '@/api/dashboardTypes';

export type ExportFormat = 'png' | 'pdf';

/** A failed blob call carries the server's JSON body like any other call (so `errorMessage` can read it). */
async function unwrapBlobError(err: unknown): Promise<never> {
  const res = (err as { response?: { data?: unknown } } | null)?.response;
  if (res?.data instanceof Blob) {
    try {
      res.data = JSON.parse(await res.data.text());
    } catch {
      /* not JSON: the status text stays */
    }
  }
  throw err;
}

export const dashboardsDepthApi = {
  schema: () => api.get<DashboardSchema>('/dashboard-schema').then((r) => r.data),
  map: (region: string) => api.get<MapGeometry>(`/dashboard-maps/${region}`).then((r) => r.data),
  templates: {
    list: (ws: string) =>
      api.get<DashboardTemplateList>(`/workspaces/${ws}/dashboard-templates`).then((r) => r.data),
    save: (ws: string, body: { name: string; description?: string; dashboard_id: string }) =>
      api.post(`/workspaces/${ws}/dashboard-templates`, body).then((r) => r.data),
    remove: (ws: string, id: string) =>
      api.delete<void>(`/workspaces/${ws}/dashboard-templates/${id}`).then((r) => r.data),
    create: (
      ws: string,
      body: { template_id: string; data_source_id: string; mapping: Record<string, string>; title?: string; note?: string },
    ) => api.post<DashboardDetail>(`/workspaces/${ws}/dashboards/from-template`, body).then((r) => r.data),
  },
  /** The source rows behind a panel (drill-through), with the dashboard's filters and the clicked mark applied. */
  rows: (
    id: string,
    panel: string,
    body: { filters?: RenderFilters; select?: Record<string, string[]>; limit?: number },
  ) => api.post<PanelRows>(`/dashboards/${id}/panels/${panel}/rows`, body).then((r) => r.data),
  /** The dashboard drawn as PNG or PDF (current filters). Resolves with the file and its name. */
  export: async (
    id: string,
    body: { format: ExportFormat; filters?: RenderFilters; version?: number; lang: 'en' | 'es' },
  ): Promise<{ blob: Blob; filename: string }> => {
    try {
      const r = await api.post<Blob>(`/dashboards/${id}/export`, body, { responseType: 'blob', timeout: 120_000 });
      const cd = String(r.headers?.['content-disposition'] ?? '');
      const name = /filename="?([^";]+)"?/.exec(cd)?.[1] ?? `dashboard.${body.format}`;
      return { blob: r.data instanceof Blob ? r.data : new Blob([r.data]), filename: name };
    } catch (err) {
      return unwrapBlobError(err);
    }
  },
  comments: {
    list: (id: string, anchor?: string) =>
      api
        .get<{ items: DashboardComment[]; total: number }>(`/dashboards/${id}/comments`, {
          params: { limit: 200, ...(anchor ? { anchor } : {}) },
        })
        .then((r) => r.data),
    create: (id: string, body: string, anchor?: string) =>
      api
        .post<DashboardComment>(`/dashboards/${id}/comments`, { body, ...(anchor ? { anchor } : {}) })
        .then((r) => r.data),
    update: (comment_id: string, body: string) =>
      api.patch<CommentRead>(`/comments/${comment_id}`, { body }).then((r) => r.data),
    remove: (comment_id: string) => api.delete<void>(`/comments/${comment_id}`).then((r) => r.data),
  },
};

/** Saves a blob under a file name through a temporary link. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

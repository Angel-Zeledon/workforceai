import { api } from '@/api/client';
import { fetchFile, saveBlob } from '@/api/downloads';
import type {
  DeploymentReports,
  MonitoringSettings,
  Report,
  ReportConfig,
  TextKey,
  TrialReports,
} from './valreportTypes';

const enc = encodeURIComponent;
const one = (id: string) => `/validation-reports/${enc(id)}`;

export interface ReportPatch {
  title?: string | null;
  texts?: Partial<Record<TextKey, string>>;
  config?: { [K in keyof ReportConfig]?: ReportConfig[K] | null };
}

export const valreportApi = {
  trialReports: (runId: string, trialId: string) =>
    api.get<TrialReports>(`/runs/${enc(runId)}/trials/${enc(trialId)}/validation-reports`).then((r) => r.data),
  createForTrial: (runId: string, trialId: string, body: { title?: string; from_report_id?: string }) =>
    api.post<Report>(`/runs/${enc(runId)}/trials/${enc(trialId)}/validation-reports`, body).then((r) => r.data),
  deploymentReports: (deploymentId: string) =>
    api.get<DeploymentReports>(`/deployments/${enc(deploymentId)}/validation-reports`).then((r) => r.data),
  createForDeployment: (deploymentId: string, body: { title?: string; from_report_id?: string }) =>
    api.post<Report>(`/deployments/${enc(deploymentId)}/validation-reports`, body).then((r) => r.data),
  get: (id: string) => api.get<Report>(one(id)).then((r) => r.data),
  patch: (id: string, body: ReportPatch) => api.patch<Report>(one(id), body).then((r) => r.data),
  remove: (id: string) => api.delete(one(id)).then(() => undefined),
  run: (id: string, lang: string) =>
    // Scoring several samples can take a while on a large model.
    api.post<Report>(`${one(id)}/run`, undefined, { params: { lang }, timeout: 300_000 }).then((r) => r.data),
  finalize: (id: string) => api.post<Report>(`${one(id)}/finalize`).then((r) => r.data),
  exportFile: async (id: string, format: 'pdf' | 'json', lang: string, filename: string) => {
    const { blob } = await fetchFile(`${one(id)}/report.${format}?lang=${enc(lang)}`);
    saveBlob(blob, filename);
  },
  monitoring: (deploymentId: string) =>
    api.get<MonitoringSettings>(`/deployments/${enc(deploymentId)}/validation-monitoring`).then((r) => r.data),
  saveMonitoring: (deploymentId: string, body: Omit<MonitoringSettings, 'last_run_at' | 'last_status' | 'schedule_id'>) =>
    api.put<MonitoringSettings>(`/deployments/${enc(deploymentId)}/validation-monitoring`, body).then((r) => r.data),
  runMonitoring: (deploymentId: string, lang: string) =>
    api
      .post<Report>(`/deployments/${enc(deploymentId)}/validation-monitoring/run`, undefined, {
        params: { lang },
        timeout: 300_000,
      })
      .then((r) => r.data),
};

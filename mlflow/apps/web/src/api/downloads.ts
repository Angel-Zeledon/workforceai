/**
 * File downloads with the bearer token (a plain link would skip it), progress
 * and cancel, plus the paths and file names of everything a model can be
 * downloaded as.
 */
import { api } from '@/api/client';

export interface FetchedFile {
  blob: Blob;
}

/** Fetches a file; a failure carries the server's JSON body like any other call. */
export async function fetchFile(
  path: string,
  opts: {
    signal?: AbortSignal;
    onProgress?: (loaded: number, total: number | null) => void;
  } = {},
): Promise<FetchedFile> {
  try {
    const r = await api.get<Blob>(path, {
      responseType: 'blob',
      // Big models take longer than the default 30 s.
      timeout: 0,
      signal: opts.signal,
      onDownloadProgress: (e) => opts.onProgress?.(e.loaded, e.total ?? null),
    });
    return { blob: r.data instanceof Blob ? r.data : new Blob([r.data]) };
  } catch (err) {
    const res = (err as { response?: { data?: unknown } } | null)?.response;
    if (res?.data instanceof Blob) {
      try {
        res.data = JSON.parse(await res.data.text());
      } catch {
        // Not JSON: the message falls back to the status.
      }
    }
    throw err;
  }
}

/** Hands a blob to the browser as a file. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Not at once: some browsers read the URL after the click returns.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

const enc = encodeURIComponent;
const trialBase = (runId: string, trialId: string) => `/runs/${enc(runId)}/trials/${enc(trialId)}`;

/** Formats of one model. `model` is the stored file itself (no conversion). */
export type ModelFormat = 'model' | 'joblib' | 'pickle' | 'onnx' | 'python_script' | 'bundle';

export function modelPath(runId: string, trialId: string, format: ModelFormat): string {
  return format === 'model'
    ? `${trialBase(runId, trialId)}/download`
    : `${trialBase(runId, trialId)}/export/${format}`;
}

export function kitPath(runId: string, trialId: string, target: string): string {
  return `${trialBase(runId, trialId)}/export/kit?target=${enc(target)}`;
}

/** Zip of many models of a run; all of them without ids. */
export function modelsZipPath(runId: string, trialIds?: readonly string[]): string {
  const query = (trialIds ?? []).map((id) => `trial_id=${enc(id)}`).join('&');
  return `/runs/${enc(runId)}/models/download${query ? `?${query}` : ''}`;
}

const safe = (text: string) => text.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || 'model';

const EXT: Record<ModelFormat, string> = {
  model: '.pkl',
  joblib: '.joblib',
  pickle: '.pickle',
  onnx: '.onnx',
  python_script: '.py',
  bundle: '_bundle.zip',
};

/** File name with the model and its run, so files of two runs never mix. */
export function modelFilename(modelId: string, runId: string, format: ModelFormat): string {
  return `${safe(modelId)}_run-${runId.slice(0, 8)}${EXT[format]}`;
}

export function kitFilename(modelId: string, runId: string, target: string): string {
  return `${safe(modelId)}_run-${runId.slice(0, 8)}_${safe(target)}_kit.zip`;
}

export function modelsZipFilename(name: string | null, runId: string): string {
  return `${safe(name ?? 'models')}_run-${runId.slice(0, 8)}_models.zip`;
}

/** Languages a plain-language model report can be written in. */
export type ReportLang = 'es' | 'en';

export function reportPath(runId: string, trialId: string, lang: ReportLang): string {
  return `${trialBase(runId, trialId)}/report.pdf?lang=${lang}`;
}

export function reportFilename(modelId: string, runId: string, lang: ReportLang): string {
  return `${safe(modelId)}_run-${runId.slice(0, 8)}_report_${lang}.pdf`;
}

import type { ImageFeatures, ImageSource, ImageWarning } from '@/api/imageEndpoints';

export type WizardStep = 'prepare' | 'preparing' | 'train';

/** Where the user is in "upload, prepare, train". */
export function currentStep(source: Pick<ImageSource, 'features'>): WizardStep {
  const s = source.features?.status;
  if (s === 'ready') return 'train';
  if (s === 'queued' || s === 'running') return 'preparing';
  return 'prepare';
}

export function isPreparing(f: ImageFeatures | null | undefined): boolean {
  return f?.status === 'queued' || f?.status === 'running';
}

/** Whole minutes left, only when the job reports a real speed; never invented. */
export function minutesLeft(f: ImageFeatures | null | undefined): number | null {
  if (!f || f.status !== 'running') return null;
  const speed = f.images_per_s;
  if (!speed || speed <= 0 || !Number.isFinite(speed)) return null;
  const left = f.total - f.done;
  if (left <= 0) return null;
  return Math.max(1, Math.ceil(left / speed / 60));
}

export type WarningSeverity = 'attention' | 'info';

const ATTENTION = new Set([
  'unreadable',
  'too_large',
  'too_many_pixels',
  'unlabelled',
  'duplicate_across_classes',
  'too_few_per_class',
  'class_imbalance',
  'csv_unmatched',
]);

export function warningSeverity(w: Pick<ImageWarning, 'code'>): WarningSeverity {
  return ATTENTION.has(w.code) ? 'attention' : 'info';
}

/** Warnings that need attention first. */
export function sortWarnings(ws: readonly ImageWarning[]): ImageWarning[] {
  return [...ws].sort(
    (a, b) => Number(warningSeverity(a) === 'info') - Number(warningSeverity(b) === 'info'),
  );
}

/** Help id of the term a warning is about, when there is one. */
export function warningHelp(code: string): 'data.imageImbalance' | 'data.imageDuplicates' | null {
  if (code === 'class_imbalance') return 'data.imageImbalance';
  if (code.startsWith('duplicate_')) return 'data.imageDuplicates';
  return null;
}

/** Text of the examples of a warning (first three). */
export function exampleList(ws: Pick<ImageWarning, 'examples'>, max = 3): string {
  return (ws.examples ?? []).slice(0, max).join(', ');
}

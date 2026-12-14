/** Which findings still need attention once the pipeline's own settings are considered. */
import type { DoctorFinding, DoctorFix, DoctorReport, DoctorSeverity } from '@/api/doctor';

/** A finding every one of whose fixes is already in the pipeline is handled. */
export function isHandled(f: DoctorFinding, isApplied?: (fix: DoctorFix) => boolean): boolean {
  return !!isApplied && f.fixes.length > 0 && f.fixes.every((x) => isApplied(x));
}

/** Findings per severity that are neither dismissed nor already fixed. */
export function openCounts(
  report: DoctorReport | undefined,
  isApplied?: (fix: DoctorFix) => boolean,
): Record<DoctorSeverity, number> {
  const out: Record<DoctorSeverity, number> = { blocker: 0, warning: 0, info: 0 };
  for (const f of report?.findings ?? []) {
    if (!f.dismissed && !isHandled(f, isApplied)) out[f.severity] += 1;
  }
  return out;
}

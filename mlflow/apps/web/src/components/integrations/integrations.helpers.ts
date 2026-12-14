import type { LicenseClass } from '@/api/integrations';

/** Human size: 1.5 MB. Empty for unknown sizes. */
export function formatBytes(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n) || n < 0) return '';
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v >= 10 ? Math.round(v) : Math.round(v * 10) / 10} ${units[i]}`;
}

/** Breadcrumb steps of a bucket path (`a/b/` -> a, a/b) or a catalog path (`c.s` -> c, c.s). */
export function crumbs(path: string, sep: '/' | '.'): { name: string; path: string }[] {
  const parts = path.split(sep).filter(Boolean);
  return parts.map((name, i) => {
    const joined = parts.slice(0, i + 1).join(sep);
    return { name, path: sep === '/' ? `${joined}/` : joined };
  });
}

/** True for a license that needs the person's confirmation before importing. */
export function needsLicenseConfirmation(cls: LicenseClass | undefined): boolean {
  return cls !== 'permissive';
}

export function isGated(gated: boolean | 'auto' | 'manual' | undefined): boolean {
  return gated === true || gated === 'auto' || gated === 'manual';
}

/** `owner/name` or a bare dataset name, as the server accepts it. */
export function looksLikeRepoId(v: string): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}(\/[A-Za-z0-9][A-Za-z0-9._-]{0,95})?$/.test(v.trim());
}

/** Kinds whose connection can be browsed in the dialog. */
export const BROWSABLE_KINDS = ['s3', 'gcs', 'azure_blob', 'adls_gen2', 'databricks'] as const;
export function isBrowsableKind(kind: string): boolean {
  return (BROWSABLE_KINDS as readonly string[]).includes(kind);
}

/** A version imported from the Hub under a license that does not clearly allow redistribution. */
export function pushBlockedByLicense(params: Record<string, unknown> | undefined | null): boolean {
  return params?.flavor === 'huggingface' && params?.license_class !== 'permissive';
}

/** Hugging Face license id, e.g. apache-2.0 (the server's rule). */
export function looksLikeLicenseId(v: string): boolean {
  return /^[a-z0-9][a-z0-9.+-]{1,63}$/.test(v.trim().toLowerCase());
}

/** `owner/name` (a push needs an owner). */
export function looksLikeOwnerRepo(v: string): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}\/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/.test(v.trim());
}

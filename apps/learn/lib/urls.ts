/** Public origins used by learning.mlflow.es. NEXT_PUBLIC_* are inlined at build time. */
const trim = (s: string) => s.replace(/\/+$/, '');

/** This site (canonical URLs, sitemap, Open Graph). */
export const LEARN_URL = trim(process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mlflow.es');
/** The landing + product docs. */
export const SITE_URL = trim(process.env.NEXT_PUBLIC_SITE_URL ?? 'https://mlflow.es');
/** The app. */
export const APP_URL = trim(process.env.NEXT_PUBLIC_APP_URL ?? 'https://app.mlflow.es');

/**
 * App sections a lesson can send the reader to. `/go/<section>` is resolved
 * by the app (apps/web) to the reader's last project, or the workspace list.
 */
export const APP_SECTIONS = [
  'overview',
  'data',
  'pipelines',
  'runs',
  'models',
  'deployments',
  'use-cases',
  'settings',
  'account',
] as const;
export type AppSection = (typeof APP_SECTIONS)[number];

export function appLink(section: string): string {
  return `${APP_URL}/go/${section}`;
}

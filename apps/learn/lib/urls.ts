/** Public origins used by learning.mymlflow.com. NEXT_PUBLIC_* are inlined at build time. */
const trim = (s: string) => s.replace(/\/+$/, '');

/** This site (canonical URLs, sitemap, Open Graph). */
export const LEARN_URL = trim(process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mymlflow.com');
/** The landing + product docs. */
export const SITE_URL = trim(process.env.NEXT_PUBLIC_SITE_URL ?? 'https://mymlflow.com');
/** mymlflow Labs (the ML and data platform, apps/web). Before the split it lived at app.mymlflow.com. */
export const LABS_URL = trim(process.env.NEXT_PUBLIC_LABS_URL ?? 'https://labs.mymlflow.com');
/** mymlflow Office (AI agents for companies with departments). */
export const OFFICE_URL = trim(process.env.NEXT_PUBLIC_OFFICE_URL ?? 'https://office.mymlflow.com');
/** The portal where people choose an app. */
export const PORTAL_URL = trim(process.env.NEXT_PUBLIC_PORTAL_URL ?? 'https://app.mymlflow.com');
/** The free Labs demo: a throwaway account with a ready-made example (apps/web login page). */
export const DEMO_URL = `${LABS_URL}/login?demo=1`;

export type Product = 'office' | 'labs';
export const PRODUCTS: readonly Product[] = ['office', 'labs'];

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

/** Labs screen for a lesson (`/go/<section>`). */
export function appLink(section: string): string {
  return `${LABS_URL}/go/${section}`;
}

/** Office screen for a course step (`app: { product: office, path: "/asistente" }`). */
export function officeLink(path: string): string {
  return `${OFFICE_URL}${path.startsWith('/') ? path : `/${path}`}`;
}

export function productUrl(product: Product): string {
  return product === 'office' ? OFFICE_URL : LABS_URL;
}

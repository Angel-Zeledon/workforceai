/** Public origins used by app.mymlflow.com (the portal). NEXT_PUBLIC_* are inlined at build time. */
const trim = (s: string) => s.replace(/\/+$/, '');

/** mymlflow Office: AI agents for corporate departments. */
export const OFFICE_URL = trim(process.env.NEXT_PUBLIC_OFFICE_URL ?? 'https://office.mymlflow.com');
/** mymlflow Labs: the ML and data platform. */
export const LABS_URL = trim(process.env.NEXT_PUBLIC_LABS_URL ?? 'https://labs.mymlflow.com');
/** Lessons. */
export const LEARN_URL = trim(process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mymlflow.com');
/** Landing + product docs. */
export const SITE_URL = trim(process.env.NEXT_PUBLIC_SITE_URL ?? 'https://mymlflow.com');
/** This portal (canonical URLs, Open Graph). */
export const PORTAL_URL = trim(process.env.NEXT_PUBLIC_PORTAL_URL ?? 'https://app.mymlflow.com');

/** Sales contact; same values as apps/site/lib/app-url.ts (copied on purpose, no cross-app imports). */
export const SALES_EMAIL = 'sales@mlflow.es';
export const SALES_URL = `mailto:${SALES_EMAIL}?subject=${encodeURIComponent('mymlflow license inquiry')}`;

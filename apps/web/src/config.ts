/**
 * Build-time configuration. The only module that reads `import.meta.env`:
 * everything else imports these constants.
 *
 * - `VITE_APP_NAME`: product name in the shell and in `document.title`.
 * - `VITE_SITE_URL`: the public marketing site the app links back to.
 */

function envString(value: string | undefined, fallback: string): string {
  const v = value?.trim();
  return v ? v : fallback;
}

/** Product / brand name. Not translated. */
export const APP_NAME = envString(import.meta.env.VITE_APP_NAME, 'mymlflow');

/** Learning site URL (no trailing slash). */
export const LEARN_URL = envString(import.meta.env.VITE_LEARN_URL, 'https://learning.mymlflow.com').replace(
  /\/+$/,
  '',
);

/** Marketing site URL (no trailing slash). */
export const SITE_URL = envString(import.meta.env.VITE_SITE_URL, 'https://mymlflow.com').replace(
  /\/+$/,
  '',
);

/** Separator between the page name and the brand in `document.title`. */
export const TITLE_SEPARATOR = ' · ';

/** Brand as shown in browser tab titles: always starts with a capital letter ("Mymlflow"). */
export const TITLE_BRAND = APP_NAME.charAt(0).toUpperCase() + APP_NAME.slice(1);

/** `document.title` for a page: "Runs · Mymlflow", or the brand alone. */
export function documentTitle(page?: string | null): string {
  const name = page ? page.charAt(0).toUpperCase() + page.slice(1) : '';
  return name ? `${name}${TITLE_SEPARATOR}${TITLE_BRAND}` : TITLE_BRAND;
}

/** The site's host ("mymlflow.com"), for "Back to mymlflow.com" links. */
export const SITE_HOST = (() => {
  try {
    return new URL(SITE_URL).host;
  } catch {
    return SITE_URL;
  }
})();

/** Sales contact for demo accounts ("Contact sales to keep your work"). */
export const SALES_EMAIL = envString(import.meta.env.VITE_SALES_EMAIL, 'sales@mlflow.es');

/** `mailto:` link to {@link SALES_EMAIL}. */
export const SALES_MAILTO = `mailto:${SALES_EMAIL}`;

/** Where the license (self-hosted, no evaluation limits) is explained. */
export const LICENSE_URL = `${SITE_URL.replace(/\/$/, '')}/license`;

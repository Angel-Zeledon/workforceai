/** Base URL of the mymlflow web app (login, legal pages). */
export const APP_URL = (process.env.NEXT_PUBLIC_APP_URL ?? 'https://app.mymlflow.com').replace(/\/+$/, '');

/** Learning site (ML theory lessons), linked from the docs and the header. */
export const LEARN_URL = (process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mymlflow.com').replace(/\/+$/, '');

/** Existing customers sign in here. There is no self-serve sign-up. */
export const LOGIN_URL = `${APP_URL}/login`;

/** Temporary demo: the app's sign-in page offers it (started only on a click). */
export const DEMO_URL = `${APP_URL}/login?demo=1`;

/** Sales contact: the platform is sold by license, not self-serve. */
export const SALES_EMAIL = 'contacto@mymlflow.com';
export const SALES_URL = `mailto:${SALES_EMAIL}?subject=${encodeURIComponent('mymlflow license inquiry')}`;

/** Public sales contact form endpoint (build-time constant). */
export const CONTACT_ENDPOINT = `${APP_URL}/api/v1/public/contact`;

/** Platform license price in USD. */
export const LICENSE_PRICE = '$20,000';

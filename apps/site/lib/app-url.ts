/** Base URL of the mymlflow web app (login, legal pages). */
export const APP_URL = (process.env.NEXT_PUBLIC_APP_URL ?? 'https://app.mymlflow.com').replace(/\/+$/, '');

/** Learning site (ML theory lessons), linked from the docs and the header. */
export const LEARN_URL = (process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mymlflow.com').replace(/\/+$/, '');

/** Evaluators and customers sign in here. */
export const LOGIN_URL = `${APP_URL}/login`;

/** Free hosted evaluation: sign up with a verified email (every feature, volume limits). */
export const EVAL_URL = `${APP_URL}/signup`;

/** Temporary demo: the app's sign-in page offers it (started only on a click). */
export const DEMO_URL = `${APP_URL}/login?demo=1`;

/** Sales and support contact: the platform is sold by license; evaluators write here too. */
export const SALES_EMAIL = 'sales@mlflow.es';
export const SALES_URL = `mailto:${SALES_EMAIL}?subject=${encodeURIComponent('mymlflow license inquiry')}`;

/** Public sales contact form endpoint (build-time constant). */
export const CONTACT_ENDPOINT = `${APP_URL}/api/v1/public/contact`;

/** Platform license price in USD. */
export const LICENSE_PRICE = '$20,000';

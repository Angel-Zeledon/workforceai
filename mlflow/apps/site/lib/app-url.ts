/**
 * One brand (mymlflow), two independent products, each with its own accounts
 * and installation:
 *   - mymlflow Office (es: Oficinas)    -> OFFICE_URL (office.mymlflow.com)
 *   - mymlflow Labs   (es: Laboratorio) -> LABS_URL   (labs.mymlflow.com)
 * app.mymlflow.com (PORTAL_URL) is only a portal that sends people to one of them.
 */
const clean = (v: string) => v.replace(/\/+$/, '');

/** Portal to pick an app (the "Sign in" button of the site). */
export const PORTAL_URL = clean(process.env.NEXT_PUBLIC_PORTAL_URL ?? 'https://app.mymlflow.com');

/** mymlflow Office: AI agents for large companies with departments. */
export const OFFICE_URL = clean(process.env.NEXT_PUBLIC_OFFICE_URL ?? 'https://office.mymlflow.com');

/** mymlflow Labs: the ML and data platform (before: app.mymlflow.com). */
export const LABS_URL = clean(process.env.NEXT_PUBLIC_LABS_URL ?? 'https://labs.mymlflow.com');

/** Learning site, split into /office and /labs. */
export const LEARN_URL = clean(process.env.NEXT_PUBLIC_LEARN_URL ?? 'https://learning.mymlflow.com');

export type Product = 'office' | 'labs';

/** Learning-site URL for a product (`localePrefix` is '' or '/es'). `path` has no leading slash. */
export function learnHref(product: Product, localePrefix: string, path = ''): string {
  // With a path it is a lesson or course: learning.mymlflow.com keeps those at their own routes (/<module>/<lesson>/,
  // /courses/<id>/...). Without one it is the product area (/office/, /labs/).
  const rest = path.replace(/^\/+|\/+$/g, '');
  return rest ? `${LEARN_URL}${localePrefix}/${rest}/` : `${LEARN_URL}${localePrefix}/${product}/`;
}

/** Labs: customers and evaluators sign in here. */
export const LOGIN_URL = `${LABS_URL}/login`;

/** Labs: free hosted evaluation, sign up with a verified email (every feature, volume limits). */
export const EVAL_URL = `${LABS_URL}/signup`;

/** Labs: temporary demo, offered on the app's sign-in page (started only on a click). */
export const DEMO_URL = `${LABS_URL}/login?demo=1`;

/** Office: throwaway demo account created inside the app (stops working after 24 hours). */
export const OFFICE_TRIAL_URL = `${OFFICE_URL}/prueba`;

/** Office: sign-in and demo-account registration of the hosted demo. */
export const OFFICE_LOGIN_URL = `${OFFICE_URL}/login`;
export const OFFICE_SIGNUP_URL = `${OFFICE_URL}/register`;

/** Sales and support contact: both products are sold by license; evaluators write here too. */
export const SALES_EMAIL = 'sales@mlflow.es';
export const SALES_URL = `mailto:${SALES_EMAIL}?subject=${encodeURIComponent('mymlflow license inquiry')}`;

/** Public sales contact form endpoint (build-time constant; served by the Labs app). */
export const CONTACT_ENDPOINT = `${LABS_URL}/api/v1/public/contact`;

/** Labs platform license price in USD. Office has no published price: contact sales. */
export const LICENSE_PRICE = '$20,000';

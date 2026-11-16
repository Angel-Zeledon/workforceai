/** Base URL of the PyCaret Studio web app (login, legal pages). */
export const APP_URL = (process.env.NEXT_PUBLIC_APP_URL ?? 'https://app.mlflow.es').replace(/\/+$/, '');

/** Sign-up is disabled for now: every "Get started" and "Sign in" CTA lands on login. */
export const LOGIN_URL = `${APP_URL}/login`;

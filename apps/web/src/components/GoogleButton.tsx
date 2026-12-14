import { Trans, useTranslation } from 'react-i18next';
import { legalUrl } from '@/legal/legalUrl';

/**
 * Google's multi-colour "G" mark, unmodified (brand guidelines: never
 * recolour or stretch it).
 */
function GoogleG() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden focusable="false">
      <path
        fill="#EA4335"
        d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"
      />
      <path
        fill="#4285F4"
        d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"
      />
      <path
        fill="#FBBC05"
        d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"
      />
      <path
        fill="#34A853"
        d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"
      />
    </svg>
  );
}

/**
 * "Continue with Google", following Google's branding guidelines: the
 * standard button (white fill + #747775 outline, text #1F1F1F in light;
 * #131314 fill + #8E918F outline, text #E3E3E3 in dark), 40px high, 12px
 * padding, 10px gap between the logo and the Roboto Medium 14px label. It is
 * a plain link: the sign-in is a full-page navigation to the API, which
 * redirects to Google.
 */
export function GoogleButton({ intent }: { intent: 'login' | 'signup' }) {
  const { t } = useTranslation('auth');
  const href = `/api/v1/auth/google/start?intent=${intent}&terms=true`;
  return (
    <div className="space-y-2">
      <a
        href={href}
        className="flex h-10 w-full items-center justify-center gap-2.5 rounded-full border border-[#747775] bg-white px-3 text-sm font-medium text-[#1f1f1f] transition-colors hover:bg-[#f0f1f1] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-600 dark:border-[#8e918f] dark:bg-[#131314] dark:text-[#e3e3e3] dark:hover:bg-[#26272a]"
        style={{ fontFamily: "Roboto, 'Helvetica Neue', Arial, sans-serif" }}
      >
        <GoogleG />
        <span>{t('google.continue')}</span>
      </a>
      <p className="text-center text-xs muted">
        <Trans
          t={t}
          i18nKey="google.terms"
          components={{
            terms: (
              <a
                href={legalUrl('terms')}
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent-700 underline hover:no-underline dark:text-accent-400"
              />
            ),
            privacy: (
              <a
                href={legalUrl('privacy')}
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent-700 underline hover:no-underline dark:text-accent-400"
              />
            ),
          }}
        />
      </p>
    </div>
  );
}

/** Localized message for a `?google_error=<code>` the API redirected back with. */
export function GoogleError({ code }: { code: string }) {
  const { t } = useTranslation('auth');
  const known = t(`google.errors.${code}`, { defaultValue: '' });
  return (
    <div
      role="alert"
      className="mb-5 rounded-lg border border-danger-200 bg-danger-50 px-3 py-2.5 text-sm text-danger-800 dark:border-danger-800 dark:bg-danger-950 dark:text-danger-200"
    >
      <p className="font-medium">{t('google.errors.title')}</p>
      <p className="mt-1">{known || t('google.errors.unknown')}</p>
    </div>
  );
}

/**
 * Connection-test failures in the reader's language.
 *
 * The API classifies a failed test as a stable `error_code` and sends English
 * text of its own. Known codes map to `settings:connections.testError.*`;
 * anything else falls back to the server text.
 */

import { useTranslation } from 'react-i18next';

export const CONNECTION_TEST_ERROR_CODES = [
  'auth_failed',
  'host_unreachable',
  'timeout',
  'database_not_found',
  'permission_denied',
  'invalid_config',
  'ssl_failed',
  'host_blocked',
  'driver_unavailable',
  'unknown',
] as const;

type KnownCode = (typeof CONNECTION_TEST_ERROR_CODES)[number];

function isKnown(code: string | null | undefined): code is KnownCode {
  return !!code && (CONNECTION_TEST_ERROR_CODES as readonly string[]).includes(code);
}

/** Returns `(code, fallbackText) => localised message`. */
export function useConnectionTestError(): (
  code: string | null | undefined,
  fallback?: string | null,
) => string {
  const { t } = useTranslation('settings');
  return (code, fallback) =>
    isKnown(code)
      ? t(`connections.testError.${code}` as 'connections.testError.unknown')
      : (fallback ?? '');
}

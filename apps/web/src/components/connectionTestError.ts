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
  'bucket_not_found',
  'object_not_found',
  'credentials_missing',
  'ambient_credentials_disabled',
  'warehouse_unavailable',
  'shopify_not_authorized',
  'shopify_shop_not_permitted',
  'shopify_orders_limited_60d',
  'shopify_missing_scopes',
  'collection_not_found',
  'invalid_filter',
  'iam_auth_failed',
  'api_not_enabled',
  'quota_exceeded',
  'sheet_not_shared',
  'odbc_driver_missing',
  'token_expired',
  'file_format_unreadable',
  'row_limit_reached',
] as const;

/** Codes of a test that passed but warns: the connection cannot see everything. */
export const CONNECTION_TEST_WARNING_CODES = [
  'shopify_orders_limited_60d',
  'shopify_missing_scopes',
] as const;

export function isTestWarning(code: string | null | undefined): boolean {
  return !!code && (CONNECTION_TEST_WARNING_CODES as readonly string[]).includes(code);
}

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

import { ErrorBanner } from '@/components/ui/ErrorBanner';

/**
 * Inline "this failed to load" card: the localised error, how to fix it when
 * the sentence does not say, and a Retry button. Use it where a list/detail
 * query has no data and `isError` is true, so the page never renders blank.
 */
export function RetryErrorCard({
  error,
  onRetry,
  title,
}: {
  error: unknown;
  onRetry: () => void;
  /** Heading; defaults to the generic "Something went wrong." */
  title?: string;
}) {
  return <ErrorBanner variant="card" error={error} onRetry={onRetry} title={title} />;
}

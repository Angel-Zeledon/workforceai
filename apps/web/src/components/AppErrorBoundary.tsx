import { Component, type ErrorInfo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { RotateCw, TriangleAlert } from 'lucide-react';
import { FullPageMessage } from '@/components/FullPageState';

/** True for a failed lazy-chunk fetch (typically after a redeploy). */
function isChunkLoadError(error: unknown): boolean {
  const msg = error instanceof Error ? `${error.name} ${error.message}` : String(error);
  return /ChunkLoadError|Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed/i.test(
    msg,
  );
}

/** The friendly crash screen: reload, or start over from the app home. */
export function CrashScreen({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const detail = error instanceof Error ? error.message : String(error);
  return (
    <FullPageMessage
      role="alert"
      icon={<TriangleAlert size={20} aria-hidden />}
      title={t('app.crash.title')}
      body={
        <>
          <p>{t(isChunkLoadError(error) ? 'app.crash.chunkBody' : 'app.crash.body')}</p>
          {detail && (
            <details className="mt-4 text-left">
              <summary className="cursor-pointer text-xs text-ink-500">{t('app.crash.details')}</summary>
              <pre
                data-i18n-ignore
                className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-ink-50 p-3 font-mono text-xs text-ink-700 dark:bg-ink-950 dark:text-ink-300"
              >
                {detail}
              </pre>
            </details>
          )}
        </>
      }
    >
      {/* Full navigations on purpose: the React tree is in an unknown state. */}
      <a href="/" className="btn-secondary">
        {t('app.crash.home')}
      </a>
      <button type="button" className="btn-accent" onClick={() => window.location.reload()}>
        <RotateCw size={14} aria-hidden />
        {t('app.crash.reload')}
      </button>
    </FullPageMessage>
  );
}

type Props = {
  children: ReactNode;
  /** Changing it (e.g. the pathname) clears a caught error. */
  resetKey?: string;
};
type State = { error: unknown; key: string | undefined; failed: boolean };

/**
 * App-level error boundary: a render error anywhere shows `<CrashScreen>`
 * instead of a blank page. Navigating elsewhere (new `resetKey`) retries.
 */
export class AppErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey, failed: false };

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { error, failed: true };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (props.resetKey !== state.key) return { key: props.resetKey, error: null, failed: false };
    return null;
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    console.error('Unhandled UI error', error, info.componentStack);
  }

  render() {
    if (this.state.failed) return <CrashScreen error={this.state.error} />;
    return this.props.children;
  }
}

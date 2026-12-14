/**
 * Floating AI Advisor widget — surfaces recent LLM consultations and the
 * configure/connect path when no provider is set.
 *
 * Mounts on the Layout so every authenticated route gets the same affordance.
 *
 * Behaviour:
 *   - Shows a floating button at bottom-right.
 *   - Click → side panel slides in.
 *   - Panel content depends on workspace context (read from the URL via
 *     ``useParams``); falls back to "configure provider" prompt if none.
 *   - Lists the 5 most recent consultations across the workspace; each row
 *     deep-links to the screen that triggered it.
 */

import { useEffect, useRef, useState } from 'react';
import { ArrowRight, X } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { Link, useLocation, useParams } from 'react-router-dom';
import { llmApi } from '@/api/endpoints';
import { llmUsable, useLlmSettings, useProviderLabel } from '@/hooks/useLlmSettings';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { settingsPath } from '@/nav/settingsSections';
import { EMPTY_VALUE, formatDateTime, formatInteger } from '@/i18n/format';

const TYPE_LABELS = {
  'analyze-dataset': 'aiAdvisor.types.analyzeDataset',
  'design-experiment': 'aiAdvisor.types.designExperiment',
  'explain-run': 'aiAdvisor.types.explainRun',
  'debug-run': 'aiAdvisor.types.debugRun',
  'review-deployment': 'aiAdvisor.types.reviewDeployment',
  'analyze-drift': 'aiAdvisor.types.analyzeDrift',
} as const;

function typeLabelKey(type: string) {
  return Object.hasOwn(TYPE_LABELS, type) ? TYPE_LABELS[type as keyof typeof TYPE_LABELS] : null;
}

function _wsIdFromPath(pathname: string): string | null {
  const m = pathname.match(/^\/workspaces\/([^/]+)/);
  return m?.[1] ?? null;
}

export function AIAdvisorWidget() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const location = useLocation();
  const params = useParams<{ wsId?: string; id?: string }>();
  const workspaceId =
    params.wsId ?? params.id ?? _wsIdFromPath(location.pathname);

  return (
    <>
      <button
        ref={toggleRef}
        aria-expanded={open}
        className={`group fixed bottom-[84px] right-4 md:bottom-5 md:right-5 z-40 inline-flex items-center gap-2 md:gap-0 md:hover:gap-2 md:focus-visible:gap-2 rounded-full border px-3.5 py-2 md:px-2.5 md:hover:px-3.5 md:focus-visible:px-3.5 text-sm font-medium shadow-soft-2 transition-colors
          ${
            open
              ? 'bg-ink-900 text-white border-ink-900 dark:bg-white dark:text-ink-900 dark:border-white'
              : 'bg-white text-ink-800 border-ink-200 hover:bg-ink-50 dark:bg-ink-900 dark:text-ink-100 dark:border-ink-800 dark:hover:bg-ink-800'
          }`}
        onClick={() => setOpen((v) => !v)}
        aria-label={t('aiAdvisor.toggleAria')}
      >
        <SparkIcon />
        {/* Desktop: icon only; the word shows on hover or focus. The accessible name stays. */}
        <span className="md:max-w-0 md:overflow-hidden md:whitespace-nowrap md:opacity-0 md:transition-all md:group-hover:max-w-[4rem] md:group-hover:opacity-100 md:group-focus-visible:max-w-[4rem] md:group-focus-visible:opacity-100 motion-reduce:transition-none">
          {t('aiAdvisor.button')}
        </span>
      </button>
      {open && (
        <AdvisorPanel
          workspaceId={workspaceId}
          onClose={() => {
            setOpen(false);
            toggleRef.current?.focus();
          }}
        />
      )}
    </>
  );
}

const SparkIcon = () => (
  <svg
    width="14"
    height="14"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.75"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden
  >
    <path d="M12 3v3" />
    <path d="M12 18v3" />
    <path d="M3 12h3" />
    <path d="M18 12h3" />
    <path d="M5.6 5.6l2.1 2.1" />
    <path d="M16.3 16.3l2.1 2.1" />
    <path d="M5.6 18.4l2.1-2.1" />
    <path d="M16.3 7.7l2.1-2.1" />
  </svg>
);

function AdvisorPanel({
  workspaceId,
  onClose,
}: {
  workspaceId: string | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const panelRef = useRef<HTMLDivElement>(null);
  const {
    data: settings,
    isPending: loadingSettings,
    isError: settingsFailed,
    refetch: refetchSettings,
  } = useLlmSettings(workspaceId);
  const { isAdmin } = useWorkspaceAccess(workspaceId);
  const providerLabel = useProviderLabel();

  // Move focus into the panel on open; Escape closes it.
  useEffect(() => {
    panelRef.current?.focus();
  }, []);
  const { data: consultations, isPending: loadingC } = useQuery({
    queryKey: ['workspaces', workspaceId, 'llm', 'consultations', 'recent'],
    queryFn: () => llmApi.listConsultations(workspaceId ?? '', 5),
    enabled: !!workspaceId && !!settings,
  });

  return (
    <div
      ref={panelRef}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation();
          onClose();
        }
      }}
      className="fixed inset-y-0 right-0 z-50 w-full sm:w-[380px] outline-none bg-white dark:bg-ink-900 shadow-soft-3 border-l border-ink-200 dark:border-ink-800 flex flex-col"
      role="complementary"
      aria-label={t('aiAdvisor.panelAria')}
    >
      <header className="flex items-center justify-between px-5 py-4 border-b border-ink-200 dark:border-ink-800">
        <h2 className="h-section">{t('aiAdvisor.title')}</h2>
        <button
          type="button"
          className="rounded-md p-1 text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50 transition-colors"
          onClick={onClose}
          aria-label={t('actions.close')}
        >
          <X size={18} aria-hidden />
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
        {!workspaceId ? (
          <p className="hint">{t('aiAdvisor.noWorkspace')}</p>
        ) : loadingSettings && !settingsFailed ? (
          <p className="hint">{t('aiAdvisor.checkingProvider')}</p>
        ) : settingsFailed ? (
          <div className="space-y-2">
            <p className="error" role="alert">
              {t('aiAdvisor.loadError')}
            </p>
            <button type="button" className="btn-secondary" onClick={() => void refetchSettings()}>
              {t('aiAdvisor.retry')}
            </button>
          </div>
        ) : !settings ? (
          <ConnectPrompt workspaceId={workspaceId} canConfigure={isAdmin} />
        ) : (
          <>
            <section>
              <p className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                {t('aiAdvisor.provider')}
              </p>
              <p className="text-sm font-mono text-ink-900 dark:text-ink-50">
                {providerLabel(settings.provider)} · {settings.model_name}
              </p>
              <p className="hint mt-1">
                {!settings.has_api_key
                  ? t('aiAdvisor.noKey')
                  : llmUsable(settings)
                    ? t('aiAdvisor.keyEncrypted')
                    : t('aiAdvisor.disabledProvider')}
              </p>
            </section>

            <section>
              <p className="text-xs uppercase tracking-wider text-ink-500 mb-2">
                {t('aiAdvisor.recent')}
              </p>
              {loadingC ? (
                <p className="hint">{t('states.loading')}</p>
              ) : !consultations || consultations.length === 0 ? (
                <p className="hint">
                  <Trans
                    t={t}
                    i18nKey="aiAdvisor.recentEmpty"
                    components={{
                      newExperiment: (
                        <Link
                          to={`/workspaces/${workspaceId}/projects`}
                          onClick={onClose}
                          className="text-accent-700 underline dark:text-accent-400"
                        />
                      ),
                    }}
                  />
                </p>
              ) : (
                <ul className="space-y-2">
                  {consultations.map((c) => {
                    const typeKey = typeLabelKey(c.type);
                    return (
                      <li
                        key={c.id}
                        className="card text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-ink-900 dark:text-ink-50">
                            {typeKey ? t(typeKey) : c.type}
                          </span>
                          <span className="text-ink-500">
                            {c.latency_ms
                              ? t('aiAdvisor.latencyMs', { ms: formatInteger(c.latency_ms) })
                              : EMPTY_VALUE}
                          </span>
                        </div>
                        <p className="text-ink-600 mt-1 line-clamp-2">
                          {c.response_json?.reasoning_summary ?? c.error ?? ''}
                        </p>
                        <p className="text-ink-500 dark:text-ink-400 font-mono mt-1">
                          {formatDateTime(c.created_at)}
                        </p>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <section>
              <p className="text-xs uppercase tracking-wider text-ink-500 mb-2">
                {t('aiAdvisor.quickJump')}
              </p>
              <ul className="space-y-1 text-sm">
                <li>
                  <Link
                    to={`/workspaces/${workspaceId}/projects`}
                    onClick={onClose}
                    className="inline-flex items-center gap-1.5 text-accent-700 hover:underline dark:text-accent-400"
                  >
                    <ArrowRight size={14} aria-hidden className="shrink-0" />
                    {t('aiAdvisor.jumpHome')}
                  </Link>
                </li>
                {isAdmin && (
                  <li>
                    <Link
                      to={settingsPath(workspaceId, 'integrations', 'llm')}
                      onClick={onClose}
                      className="inline-flex items-center gap-1.5 text-accent-700 hover:underline dark:text-accent-400"
                    >
                      <ArrowRight size={14} aria-hidden className="shrink-0" />
                      {t('aiAdvisor.jumpProvider')}
                    </Link>
                  </li>
                )}
                <li>
                  <Link
                    to={`/workspaces/${workspaceId}/audit-logs`}
                    onClick={onClose}
                    className="inline-flex items-center gap-1.5 text-accent-700 hover:underline dark:text-accent-400"
                  >
                    <ArrowRight size={14} aria-hidden className="shrink-0" />
                    {t('aiAdvisor.jumpHistory')}
                  </Link>
                </li>
              </ul>
            </section>
          </>
        )}
      </div>
    </div>
  );
}

function ConnectPrompt({
  workspaceId,
  canConfigure,
}: {
  workspaceId: string;
  canConfigure: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-700 dark:text-ink-200">{t('aiAdvisor.connectTitle')}</p>
      <p className="hint">{t('aiAdvisor.connectBody')}</p>
      {canConfigure ? (
        <Link
          to={settingsPath(workspaceId, 'integrations', 'llm')}
          className="btn-primary inline-block"
        >
          {t('aiAdvisor.connectButton')}
        </Link>
      ) : (
        <p className="hint">{t('aiAdvisor.adminConnect')}</p>
      )}
    </div>
  );
}

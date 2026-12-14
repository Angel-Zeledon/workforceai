/**
 * /workspaces/:wsId/admin/integrations — third-party integrations hub.
 *
 * Hub page that routes to each integration's own management screen:
 *   - LLM provider (Anthropic / OpenAI) → /llm
 *   - Webhooks → /webhooks (HMAC-signed event delivery)
 *   - Object storage → /data sources (per-DS S3 / Postgres / HTTP)
 *   - SSO / SAML / OAuth — V2 (non-clickable, honestly labelled)
 */

import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { llmUsable, useLlmSettings, useProviderLabel } from '@/hooks/useLlmSettings';
import { settingsPath } from '@/nav/settingsSections';
import { SectionHeader } from '@/components/ui/SectionHeader';

export function AdminIntegrations() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const { t } = useTranslation('admin');

  const { data: llm } = useLlmSettings(workspaceId);
  const llmReady = llmUsable(llm);
  const providerLabel = useProviderLabel();

  // Webhooks aren't part of integrations grid yet — the count is loaded only
  // to update the wire copy on the Notifications card. Cheap and useful.

  return (
    <div className="space-y-8">
      <SectionHeader title={t('adminIntegrations.title')} description={t('adminIntegrations.subtitle')} />

      <section className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <IntegrationCard
          title={t('adminIntegrations.llmTitle')}
          help="workspace.llmProvider"
          status={llm ? `${providerLabel(llm.provider)} · ${llm.model_name}` : t('adminIntegrations.llmNotConfigured')}
          state={llmReady ? 'connected' : llm && llm.has_api_key ? 'disabled' : 'not_set'}
          href={settingsPath(workspaceId, 'integrations', 'llm')}
          desc={t('adminIntegrations.llmDesc')}
          actionLabel={llm && llm.has_api_key ? t('adminIntegrations.manage') : t('adminIntegrations.connect')}
        />
        <IntegrationCard
          title={t('adminIntegrations.webhooksTitle')}
          help="deploy.webhook"
          status={t('adminIntegrations.webhooksStatus')}
          state="ready"
          href={settingsPath(workspaceId, 'integrations', 'webhooks')}
          desc={t('adminIntegrations.webhooksDesc')}
          actionLabel={t('adminIntegrations.configure')}
        />
        <IntegrationCard
          title={t('adminIntegrations.storageTitle')}
          help="data.objectProvider"
          status={t('adminIntegrations.storageStatus')}
          state="ready"
          href={`/workspaces/${workspaceId}/datasets`}
          desc={t('adminIntegrations.storageDesc')}
          actionLabel={t('adminIntegrations.viewDataSources')}
        />
        <IntegrationCard
          title={t('adminIntegrations.ssoTitle')}
          help="account.sso"
          status={t('adminIntegrations.ssoStatus')}
          state="ready"
          href={settingsPath(workspaceId, 'identity')}
          desc={t('adminIntegrations.ssoDesc')}
          actionLabel={t('adminIntegrations.configure')}
        />
      </section>
    </div>
  );
}

function IntegrationCard({
  title,
  help,
  status,
  state,
  href,
  desc,
  actionLabel,
}: {
  title: string;
  help: HelpId;
  status: string;
  state: 'connected' | 'disabled' | 'ready' | 'not_set' | 'planned';
  href: string | null;
  desc: string;
  actionLabel: string;
}) {
  const { t } = useTranslation('admin');
  const stateBadge = {
    connected: <span className="pill-success">{t('adminIntegrations.state.connected')}</span>,
    disabled: <span className="pill-neutral">{t('adminIntegrations.state.disabled')}</span>,
    ready: <span className="pill-neutral">{t('adminIntegrations.state.ready')}</span>,
    not_set: <span className="pill-warn">{t('adminIntegrations.state.notSet')}</span>,
    planned: <span className="pill-neutral">{t('adminIntegrations.state.planned')}</span>,
  }[state];

  const action = (
    <span className="text-xs text-accent-600 dark:text-accent-400 mt-3 inline-flex items-center gap-1">
      {actionLabel}
      <ArrowRightIcon />
    </span>
  );
  const inner = (
    <div className="card-tight relative h-full flex flex-col transition-colors hover:border-ink-300 dark:hover:border-ink-700">
      <div className="flex items-center justify-between mb-2">
        <h2 className="h-section inline-flex items-center gap-1">
          {title}
          <HelpTip id={help} />
        </h2>
        {stateBadge}
      </div>
      <p className="text-sm text-ink-800 dark:text-ink-200 font-mono">{status}</p>
      <p className="text-xs text-ink-500 mt-2 flex-1">{desc}</p>
      {href ? (
        <Link to={href} className="mt-3 inline-flex items-center gap-1 text-xs text-accent-600 after:absolute after:inset-0 after:content-[''] dark:text-accent-400">
          {actionLabel}
          <ArrowRightIcon />
        </Link>
      ) : (
        action
      )}
    </div>
  );
  return href ? inner : <div className="opacity-60">{inner}</div>;
}

const ArrowRightIcon = () => (
  <svg
    width="12"
    height="12"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden
  >
    <path d="M5 12h14" />
    <path d="m12 5 7 7-7 7" />
  </svg>
);

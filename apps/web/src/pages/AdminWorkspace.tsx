/**
 * /workspaces/:wsId/admin — workspace admin hub.
 *
 * Centralises the per-workspace admin surfaces:
 *   - members        → /workspaces/:wsId/members
 *   - LLM provider   → /workspaces/:wsId/llm
 *   - audit log      → /workspaces/:wsId/audit-logs (mounted via existing route)
 *   - model library  → renders ModelLibrarySection inline
 *
 * Hub-style page; deeper editing happens on the dedicated screens.
 */

import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { membersApi } from '@/api/endpoints';
import { useLlmSettings, useProviderLabel } from '@/hooks/useLlmSettings';
import { ModelLibrarySection } from '@/components/ModelLibrarySection';
import { settingsPath } from '@/nav/settingsSections';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { EMPTY_VALUE, formatInteger } from '@/i18n/format';

export function AdminWorkspace() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const { t } = useTranslation('admin');

  const { data: members } = useQuery({
    queryKey: ['workspaces', workspaceId, 'members'],
    queryFn: () => membersApi.list(workspaceId),
    enabled: !!workspaceId,
  });
  const { data: llm } = useLlmSettings(workspaceId);
  const providerLabel = useProviderLabel();

  return (
    <div className="space-y-5">
      <SectionHeader title={t('adminWorkspace.title')} description={t('adminWorkspace.subtitle')} />

      <section className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <AdminTile
          title={t('adminWorkspace.membersTitle')}
          help="workspace.memberRole"
          stat={members ? formatInteger(members.length) : EMPTY_VALUE}
          desc={t('adminWorkspace.membersDesc')}
          href={settingsPath(workspaceId, 'members')}
          icon={<UsersIcon />}
        />
        <AdminTile
          title={t('adminWorkspace.llmTitle')}
          help="workspace.llmProvider"
          stat={llm ? providerLabel(llm.provider) : t('adminWorkspace.llmNotSet')}
          desc={
            llm
              ? !llm.has_api_key
                ? t('adminWorkspace.llmNoKey')
                : llm.enabled
                  ? t('adminWorkspace.llmKeyEncrypted')
                  : t('adminWorkspace.llmDisabled')
              : t('adminWorkspace.llmConfigure')
          }
          href={settingsPath(workspaceId, 'integrations', 'llm')}
          icon={<SparkIcon />}
        />
        <AdminTile
          title={t('adminWorkspace.auditTitle')}
          help="workspace.auditLog"
          stat={t('adminWorkspace.auditStat')}
          desc={t('adminWorkspace.auditDesc')}
          href={`/workspaces/${workspaceId}/audit-logs`}
          icon={<ShieldIcon />}
        />
      </section>

      <details className="group rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
        <summary className="h-section cursor-pointer select-none px-4 py-3">{t('adminWorkspace.modelLibrary')}</summary>
        <div className="border-t border-[#ececef] p-4 dark:border-ink-800">
          <ModelLibrarySection workspaceId={workspaceId} />
        </div>
      </details>
    </div>
  );
}

function AdminTile({
  title,
  help,
  stat,
  desc,
  href,
  icon,
}: {
  title: string;
  help: HelpId;
  stat: string;
  desc: string;
  href: string;
  icon: React.ReactNode;
}) {
  return (
    <div className="card-tight group relative block transition-colors hover:border-ink-300 dark:hover:border-ink-700">
      <Link to={href} aria-label={`${title}: ${stat}`} className="absolute inset-0 rounded-[inherit]" />
      <div className="flex items-start gap-3">
        <span className="shrink-0 h-8 w-8 rounded-lg bg-ink-100 dark:bg-ink-800 text-ink-500 dark:text-ink-400 group-hover:text-ink-900 dark:group-hover:text-ink-50 flex items-center justify-center transition-colors">
          {icon}
        </span>
        <div className="flex-1 min-w-0">
          <p className="inline-flex items-center gap-1 text-[11px] uppercase tracking-wider text-ink-500 font-medium">
            {title}
            <HelpTip id={help} />
          </p>
          <p className="mt-0.5 text-base font-semibold text-ink-900 dark:text-ink-50 truncate">
            {stat}
          </p>
          <p className="mt-1 text-xs text-ink-500 truncate">{desc}</p>
        </div>
      </div>
    </div>
  );
}

const stroke = {
  width: '16',
  height: '16',
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '1.75',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};
const UsersIcon = () => (
  <svg {...stroke}>
    <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
    <circle cx="9" cy="7" r="4" />
    <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
    <path d="M16 3.13a4 4 0 0 1 0 7.75" />
  </svg>
);
const SparkIcon = () => (
  <svg {...stroke}>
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
const ShieldIcon = () => (
  <svg {...stroke}>
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
  </svg>
);

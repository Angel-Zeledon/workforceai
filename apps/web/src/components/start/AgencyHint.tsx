/**
 * "Setting this up for a client?" — shown only when the workspace has agency
 * mode. The chosen client goes on the project the flow creates.
 */
import { Link } from 'react-router-dom';
import { Building2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { AgencyClient } from '@/api/types';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { settingsPath } from '@/nav/settingsSections';

export function AgencyHint({
  wsId,
  clients,
  value,
  onChange,
  canManage,
}: {
  wsId: string;
  clients: AgencyClient[];
  value: string;
  onChange: (clientId: string) => void;
  /** Workspace admins can add clients. */
  canManage: boolean;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <section
      aria-labelledby="start-agency"
      className="flex flex-wrap items-start gap-3 rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900"
    >
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300">
        <Building2 className="h-4 w-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <h2 id="start-agency" className="flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('start.agency.title')}
          <HelpTip id="workspace.client" />
        </h2>
        <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{t('start.agency.body')}</p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          {clients.length > 0 ? (
            <Select
              aria-label={t('start.agency.pick')}
              className="w-full max-w-[16rem]"
              value={value}
              onChange={onChange}
              options={[
                { value: '', label: t('start.agency.none') },
                ...clients.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
          ) : (
            <span className="text-[13px] text-ink-500 dark:text-ink-400">{t('start.agency.noClients')}</span>
          )}
          {canManage ? (
            <Link
              to={settingsPath(wsId, 'clients')}
              className="text-[13px] font-medium text-accent-700 hover:underline dark:text-accent-400"
            >
              {t('start.agency.add')}
            </Link>
          ) : null}
        </div>
      </div>
    </section>
  );
}

/**
 * Workspace settings: require approval before a model goes live, and who
 * may approve (workspace admins always can).
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { X } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { approvalsApi, membersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

const READ_ONLY = new Set(['viewer', 'service_account', 'annotator']);

export function ApprovalSettingsCard() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const access = useWorkspaceAccess(wsId);
  const key = ['approvals', 'settings', wsId];
  const settings = useQuery({
    queryKey: key,
    queryFn: () => approvalsApi.settings(wsId),
    retry: false,
  });
  const members = useQuery({
    queryKey: ['members', wsId],
    queryFn: () => membersApi.list(wsId),
    enabled: access.isAdmin,
    retry: false,
  });
  const [pick, setPick] = useState('');
  const save = useMutation({
    mutationFn: (body: { required?: boolean; approver_ids?: string[] }) =>
      approvalsApi.saveSettings(wsId, body),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setPick('');
    },
  });
  const data = settings.data;
  const designated = (data?.approvers ?? []).filter((a) => a.kind === 'designated');
  const taken = new Set((data?.approvers ?? []).map((a) => a.id));
  const options = (members.data ?? [])
    .filter((m) => m.is_active && !READ_ONLY.has(m.role) && !taken.has(m.user_id))
    .map((m) => ({ value: m.user_id, label: m.display_name || m.email }));
  const enabled = save.isPending && save.variables?.required != null ? !!save.variables.required : !!data?.required;
  const locked = !!data && !data.plan_allows && !data.required;

  return (
    <section className="space-y-4" aria-labelledby="approvals-title">
      <SectionHeader
        id="approvals-title"
        title={t('approvals.title')}
        description={t('approvals.subtitle')}
        help={<HelpTip id="deploy.approval" />}
      />
      {settings.isError ? (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {t('approvals.loadFailed')}
        </p>
      ) : !data ? null : (
        <>
          <div className="flex items-start justify-between gap-3 rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <div className="min-w-0">
              <p className="text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{t('approvals.switch')}</p>
              <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('approvals.switchNote')}</p>
              {locked && (
                <p className="mt-1 text-[12.5px] text-warn-700 dark:text-warn-500">
                  {t('approvals.planNote')}{' '}
                  <Link to={`/workspaces/${wsId}/settings/usage`} className="text-accent-600 hover:underline dark:text-accent-400">
                    {t('approvals.upgrade')}
                  </Link>
                </p>
              )}
            </div>
            <Switch
              checked={enabled}
              disabled={!access.isAdmin || save.isPending || locked}
              aria-label={t('approvals.switch')}
              onChange={(v) => save.mutate({ required: v })}
            />
          </div>
          {!access.isAdmin && !access.isLoading && (
            <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('approvals.adminOnly')}</p>
          )}
          <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <h3 className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
              {t('approvals.approversTitle')}
              <HelpTip id="deploy.approver" />
            </h3>
            <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('approvals.approversNote')}</p>
            <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
              {data.approvers.map((a) => (
                <li key={a.id} className="flex items-center gap-2 py-1.5 text-[13px]">
                  <span className="min-w-0 truncate text-ink-900 dark:text-ink-50">{a.name}</span>
                  <span className="truncate text-ink-500">{a.email}</span>
                  <span className="pill-neutral ml-auto">{t(`approvals.${a.kind}`)}</span>
                  {a.kind === 'designated' && access.isAdmin && (
                    <button
                      type="button"
                      aria-label={t('approvals.remove', { name: a.name })}
                      className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                      disabled={save.isPending}
                      onClick={() =>
                        save.mutate({ approver_ids: designated.filter((d) => d.id !== a.id).map((d) => d.id) })
                      }
                    >
                      <X className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  )}
                </li>
              ))}
            </ul>
            {access.isAdmin && options.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <div className="w-64 max-w-full">
                  <Select
                    aria-label={t('approvals.add')}
                    value={pick}
                    onChange={setPick}
                    options={[{ value: '', label: t('approvals.pick') }, ...options]}
                  />
                </div>
                <Button
                  disabled={!pick || save.isPending}
                  onClick={() => save.mutate({ approver_ids: [...designated.map((d) => d.id), pick] })}
                >
                  {t('approvals.add')}
                </Button>
              </div>
            )}
          </div>
          {save.error && (
            <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
              {errorMessage(save.error)}
            </p>
          )}
        </>
      )}
    </section>
  );
}

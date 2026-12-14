/**
 * Workspace settings: require independent validation before a model goes live,
 * optionally only for some projects, and who holds the validator capability.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';
import { X } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { membersApi, projectsApi, validationApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ValidationOverridesCard } from '@/components/restgaps/ValidationOverridesCard';

export function ValidationSettingsCard() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const access = useWorkspaceAccess(wsId);
  const key = ['validation', 'settings', wsId];
  const settings = useQuery({
    queryKey: key,
    queryFn: () => validationApi.settings(wsId),
    retry: false,
  });
  const members = useQuery({
    queryKey: ['members', wsId],
    queryFn: () => membersApi.list(wsId),
    enabled: access.isAdmin,
    retry: false,
  });
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: access.isAdmin,
    retry: false,
  });
  const [pick, setPick] = useState('');
  const [pickProject, setPickProject] = useState('');
  const save = useMutation({
    mutationFn: (body: { required?: boolean; project_ids?: string[]; validator_ids?: string[] }) =>
      validationApi.saveSettings(wsId, body),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setPick('');
      setPickProject('');
    },
  });
  const data = settings.data;
  const taken = new Set((data?.validators ?? []).map((v) => v.id));
  const options = (members.data ?? [])
    .filter((m) => m.is_active && m.role !== 'service_account' && !taken.has(m.user_id))
    .map((m) => ({ value: m.user_id, label: m.display_name || m.email }));
  const allProjects = projects.data ?? [];
  const scoped = new Set(data?.project_ids ?? []);
  const projectOptions = allProjects.filter((p) => !scoped.has(p.id)).map((p) => ({ value: p.id, label: p.name }));
  const enabled =
    save.isPending && save.variables?.required != null ? !!save.variables.required : !!data?.required;

  return (
    <section className="space-y-4" aria-labelledby="validation-title">
      <SectionHeader
        id="validation-title"
        title={t('validation.title')}
        description={t('validation.subtitle')}
        help={<HelpTip id="deploy.effectiveChallenge" />}
      />
      {settings.isError ? (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {t('validation.loadFailed')}
        </p>
      ) : !data ? null : (
        <>
          <div className="flex items-start justify-between gap-3 rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <div className="min-w-0">
              <p className="text-[13.5px] font-medium text-ink-900 dark:text-ink-50">{t('validation.switch')}</p>
              <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('validation.switchNote')}</p>
            </div>
            <Switch
              checked={enabled}
              disabled={!access.isAdmin || save.isPending}
              aria-label={t('validation.switch')}
              onChange={(v) => save.mutate({ required: v })}
            />
          </div>
          {!access.isAdmin && !access.isLoading && (
            <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('validation.adminOnly')}</p>
          )}
          <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <h3 className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
              {t('validation.validatorsTitle')}
              <HelpTip id="deploy.validator" />
            </h3>
            <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('validation.validatorsNote')}</p>
            {data.validators.length === 0 ? (
              <p className="text-[13px] text-ink-500">{t('validation.noValidators')}</p>
            ) : (
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {data.validators.map((v) => (
                  <li key={v.id} className="flex items-center gap-2 py-1.5 text-[13px]">
                    <span className="min-w-0 truncate text-ink-900 dark:text-ink-50">{v.name}</span>
                    <span className="truncate text-ink-500">{v.email}</span>
                    {access.isAdmin && (
                      <button
                        type="button"
                        aria-label={t('validation.remove', { name: v.name })}
                        className="ml-auto rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                        disabled={save.isPending}
                        onClick={() =>
                          save.mutate({ validator_ids: data.validators.filter((x) => x.id !== v.id).map((x) => x.id) })
                        }
                      >
                        <X className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {access.isAdmin && options.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <div className="w-64 max-w-full">
                  <Select
                    aria-label={t('validation.add')}
                    value={pick}
                    onChange={setPick}
                    options={[{ value: '', label: t('validation.pick') }, ...options]}
                  />
                </div>
                <Button
                  disabled={!pick || save.isPending}
                  onClick={() => save.mutate({ validator_ids: [...data.validators.map((v) => v.id), pick] })}
                >
                  {t('validation.add')}
                </Button>
              </div>
            )}
          </div>
          <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
            <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('validation.scopeTitle')}</h3>
            <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">
              {data.project_ids.length === 0 ? t('validation.scopeAll') : t('validation.scopeSome')}
            </p>
            {data.project_ids.length > 0 && (
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {data.project_ids.map((id) => (
                  <li key={id} className="flex items-center gap-2 py-1.5 text-[13px]">
                    <span className="min-w-0 truncate text-ink-900 dark:text-ink-50">
                      {allProjects.find((p) => p.id === id)?.name ?? id}
                    </span>
                    {access.isAdmin && (
                      <button
                        type="button"
                        aria-label={t('validation.removeProject')}
                        className="ml-auto rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                        disabled={save.isPending}
                        onClick={() => save.mutate({ project_ids: data.project_ids.filter((x) => x !== id) })}
                      >
                        <X className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {access.isAdmin && projectOptions.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <div className="w-64 max-w-full">
                  <Select
                    aria-label={t('validation.addProject')}
                    value={pickProject}
                    onChange={setPickProject}
                    options={[{ value: '', label: t('validation.pickProject') }, ...projectOptions]}
                  />
                </div>
                <Button
                  disabled={!pickProject || save.isPending}
                  onClick={() => save.mutate({ project_ids: [...data.project_ids, pickProject] })}
                >
                  {t('validation.addProject')}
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
      <ValidationOverridesCard wsId={wsId} />
    </section>
  );
}

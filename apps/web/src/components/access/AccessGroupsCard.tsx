/** Settings > Roles & permissions: access groups that resource grants can name. Needs `member.manage` to change. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { accessApi } from '@/api/access';
import { errorMessage } from '@/api/client';
import { membersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

export function AccessGroupsCard() {
  const { t } = useTranslation('access');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const { isAdmin } = useWorkspaceAccess(wsId);
  const settings = useQuery({ queryKey: ['access-settings', wsId], queryFn: () => accessApi.settings(wsId), enabled: !!wsId });
  const saveSettings = useMutation({
    mutationFn: (v: 'workspace' | 'restricted') => accessApi.saveSettings(wsId, { default_visibility: v }),
    onSuccess: (d) => qc.setQueryData(['access-settings', wsId], d),
    onError: (e) => setError(errorMessage(e)),
  });
  const list = useQuery({ queryKey: ['access-groups', wsId], queryFn: () => accessApi.groups(wsId), enabled: !!wsId });
  const members = useQuery({ queryKey: ['members', wsId], queryFn: () => membersApi.list(wsId), enabled: !!wsId });
  const [name, setName] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const [pick, setPick] = useState('');
  const [error, setError] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: ['access-group', wsId, open],
    queryFn: () => accessApi.group(wsId, open as string),
    enabled: !!open,
  });
  const refresh = () => {
    setError(null);
    void qc.invalidateQueries({ queryKey: ['access-groups', wsId] });
    void qc.invalidateQueries({ queryKey: ['access-group', wsId] });
  };
  const create = useMutation({
    mutationFn: () => accessApi.createGroup(wsId, { name: name.trim() }),
    onSuccess: () => {
      setName('');
      refresh();
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => accessApi.deleteGroup(wsId, id),
    onSuccess: () => {
      setOpen(null);
      refresh();
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const add = useMutation({
    mutationFn: (uid: string) => accessApi.addMember(wsId, open as string, uid),
    onSuccess: () => {
      setPick('');
      refresh();
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const drop = useMutation({
    mutationFn: (uid: string) => accessApi.removeMember(wsId, open as string, uid),
    onSuccess: refresh,
    onError: (e) => setError(errorMessage(e)),
  });
  const inGroup = new Set((detail.data?.members ?? []).map((m) => m.user_id));

  return (
    <Card
      header={
        <>
          <span>{t('groups.title')}</span>
          <HelpTip id="workspace.accessGroups" />
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('groups.intro')}</p>
      <div className="mb-4">
        <div className="flex items-center gap-1">
          <label className="field" htmlFor="acc-default">
            {t('settings.defaultVisibility')}
          </label>
          <HelpTip id="workspace.accessDefaultVisibility" />
        </div>
        <select
          id="acc-default"
          className="input max-w-xs"
          value={settings.data?.default_visibility ?? 'workspace'}
          disabled={!isAdmin || saveSettings.isPending}
          onChange={(e) => saveSettings.mutate(e.target.value as 'workspace' | 'restricted')}
        >
          <option value="workspace">{t('settings.workspace')}</option>
          <option value="restricted">{t('settings.restricted')}</option>
        </select>
        {!isAdmin ? <p className="text-xs text-ink-500">{t('settings.adminOnly')}</p> : null}
      </div>
      <form
        className="mb-3 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate();
        }}
      >
        <div>
          <label className="field" htmlFor="grp-name">
            {t('groups.name')}
          </label>
          <input id="grp-name" className="input" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>
          {t('groups.create')}
        </Button>
      </form>
      {error ? (
        <p role="alert" className="mb-2 text-sm text-danger-600">
          {error}
        </p>
      ) : null}
      {list.data && list.data.items.length === 0 ? <p className="text-sm text-ink-500">{t('groups.none')}</p> : null}
      <ul className="divide-y divide-[#f1f1f3] text-sm dark:divide-ink-800">
        {(list.data?.items ?? []).map((g) => (
          <li key={g.id} className="py-2">
            <div className="flex items-center justify-between gap-2">
              <button type="button" className="text-left font-medium hover:underline" onClick={() => setOpen(open === g.id ? null : g.id)}>
                {g.name} <span className="text-xs font-normal text-ink-500">{t('members', { count: g.member_count })}</span>
              </button>
              <Button onClick={() => remove.mutate(g.id)} disabled={remove.isPending}>
                {t('groups.delete')}
              </Button>
            </div>
            {open === g.id && detail.data ? (
              <div className="mt-2 space-y-2 pl-3">
                <ul className="text-xs">
                  {(detail.data.members ?? []).map((m) => (
                    <li key={m.user_id} className="flex items-center justify-between py-0.5">
                      <span>
                        {m.name} <span className="text-ink-500">{m.email}</span>
                      </span>
                      <button type="button" className="text-accent-700 hover:underline" onClick={() => drop.mutate(m.user_id)}>
                        {t('remove')}
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="flex items-end gap-2">
                  <div>
                    <label className="field" htmlFor="grp-add">
                      {t('groups.addMember')}
                    </label>
                    <select id="grp-add" className="input" value={pick} onChange={(e) => setPick(e.target.value)}>
                      <option value="">{t('add.choose')}</option>
                      {(members.data ?? [])
                        .filter((m) => !inGroup.has(m.user_id))
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.display_name || m.email}
                          </option>
                        ))}
                    </select>
                  </div>
                  <Button disabled={!pick || add.isPending} onClick={() => add.mutate(pick)}>
                    {t('groups.add')}
                  </Button>
                </div>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {list.data && list.data.idp_groups.length > 0 ? (
        <div className="mt-4">
          <h4 className="text-sm font-semibold">{t('groups.idpTitle')}</h4>
          <p className="text-xs text-ink-500">{t('groups.idpHint')}</p>
          <ul className="mt-1 text-sm">
            {list.data.idp_groups.map((g) => (
              <li key={g.id}>
                {g.name} <span className="text-xs text-ink-500">{t('members', { count: g.member_count })}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}

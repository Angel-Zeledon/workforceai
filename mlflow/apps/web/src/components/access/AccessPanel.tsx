/**
 * "Who has access" for one dashboard, query, pivot, semantic model, agent, workflow, notebook or dataset:
 * visibility (whole workspace or restricted), the owner, grants to people and groups, and every member's
 * effective access with the reason. Owners (and workspace admins) change it; editors only read it; viewers
 * see their own level.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Lock, Users } from 'lucide-react';
import { accessApi } from '@/api/access';
import type { AccessKind, AccessReport, AccessRole, PrincipalType } from '@/api/access';
import { errorMessage } from '@/api/client';
import { membersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Dialog } from '@/components/Dialog';

const ROLES: AccessRole[] = ['viewer', 'editor', 'owner'];

type LooseT = (k: string, o?: Record<string, unknown>) => string;

function sourceLabel(t: LooseT, source: string): string {
  if (source.startsWith('group:')) return t('via.group', { name: source.slice(6) });
  if (source.startsWith('idp_group:')) return t('via.idpGroup', { name: source.slice(10) });
  return t(`via.${source}`, { defaultValue: source });
}

export interface AccessPanelProps {
  wsId: string;
  kind: AccessKind;
  resourceId: string;
  open: boolean;
  onClose: () => void;
}

export function AccessPanel({ wsId, kind, resourceId, open, onClose }: AccessPanelProps) {
  const { t } = useTranslation('access');
  // Built keys (`via.<source>`): a loose signature, and passing the typed `t` straight in crashes tsc 5.x.
  const tLoose = t as unknown as LooseT;
  const qc = useQueryClient();
  const key = ['access', wsId, kind, resourceId];
  const report = useQuery({ queryKey: key, queryFn: () => accessApi.get(wsId, kind, resourceId), enabled: open });
  const groups = useQuery({ queryKey: ['access-groups', wsId], queryFn: () => accessApi.groups(wsId), enabled: open });
  const members = useQuery({ queryKey: ['members', wsId], queryFn: () => membersApi.list(wsId), enabled: open });
  const [ptype, setPtype] = useState<PrincipalType>('user');
  const [pid, setPid] = useState('');
  const [role, setRole] = useState<AccessRole>('viewer');
  const [error, setError] = useState<string | null>(null);

  const done = (data: AccessReport) => {
    setError(null);
    qc.setQueryData(key, data);
  };
  const fail = (e: unknown) => setError(errorMessage(e));
  const visibility = useMutation({
    mutationFn: (v: 'workspace' | 'restricted') => accessApi.setVisibility(wsId, kind, resourceId, v),
    onSuccess: done,
    onError: fail,
  });
  const grant = useMutation({
    mutationFn: () => accessApi.grant(wsId, kind, resourceId, { principal_type: ptype, principal_id: pid, role }),
    onSuccess: (d) => {
      done(d);
      setPid('');
    },
    onError: fail,
  });
  const revoke = useMutation({
    mutationFn: (id: string) => accessApi.revoke(wsId, kind, resourceId, id),
    onSuccess: done,
    onError: fail,
  });
  const transfer = useMutation({
    mutationFn: (uid: string) => accessApi.transfer(wsId, kind, resourceId, uid),
    onSuccess: done,
    onError: fail,
  });

  const r = report.data;
  const manage = r?.can_manage === true;
  const options =
    ptype === 'user'
      ? (members.data ?? []).map((m) => ({ id: m.user_id, label: m.display_name || m.email }))
      : ptype === 'group'
        ? (groups.data?.items ?? []).map((g) => ({ id: g.id, label: g.name }))
        : (groups.data?.idp_groups ?? []).map((g) => ({ id: g.id, label: g.name }));

  return (
    <Dialog open={open} onClose={onClose} title={t('title')} description={t('intro')} size="lg">
      {report.isLoading ? <p className="text-sm text-ink-500">{t('loading')}</p> : null}
      {report.isError ? (
        <p role="alert" className="text-sm text-danger-600">
          {errorMessage(report.error)}
        </p>
      ) : null}
      {r ? (
        <div className="space-y-5">
          <section aria-labelledby="acc-vis" className="space-y-2">
            <div className="flex items-center gap-1">
              <h3 id="acc-vis" className="text-sm font-semibold">
                {t('visibility.title')}
              </h3>
              <HelpTip id="workspace.accessVisibility" />
            </div>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              {(['workspace', 'restricted'] as const).map((v) => (
                <label key={v} className="inline-flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="acc-visibility"
                    checked={r.visibility === v}
                    disabled={!manage || visibility.isPending}
                    onChange={() => visibility.mutate(v)}
                  />
                  {v === 'restricted' ? <Lock className="h-3.5 w-3.5" aria-hidden /> : <Users className="h-3.5 w-3.5" aria-hidden />}
                  {t(`visibility.${v}`)}
                </label>
              ))}
            </div>
            <p className="text-xs text-ink-500">{t(`visibility.${r.visibility}Hint`)}</p>
            {r.public_links.share_links + r.public_links.embed_tokens > 0 ? (
              <p className="text-xs text-warning-700">
                {t('publicLinks', { links: r.public_links.share_links, embeds: r.public_links.embed_tokens })}
              </p>
            ) : null}
          </section>

          <section aria-labelledby="acc-owner" className="space-y-1">
            <h3 id="acc-owner" className="text-sm font-semibold">
              {t('owner')}
            </h3>
            <p className="text-sm">{r.owner ? `${r.owner.name} (${r.owner.email})` : t('noOwner')}</p>
            {r.my_level ? <p className="text-xs text-ink-500">{t('myLevel', { level: t(`roles.${r.my_level}`) })}</p> : null}
          </section>

          {r.limited ? (
            <p className="text-sm text-ink-500">{t('limited')}</p>
          ) : (
            <>
              <section aria-labelledby="acc-grants" className="space-y-2">
                <div className="flex items-center gap-1">
                  <h3 id="acc-grants" className="text-sm font-semibold">
                    {t('grants.title')}
                  </h3>
                  <HelpTip id="workspace.accessRoles" />
                  <HelpTip id="workspace.accessSharedResults" />
                </div>
                {r.grants.length === 0 ? <p className="text-sm text-ink-500">{t('grants.none')}</p> : null}
                <ul className="divide-y divide-[#f1f1f3] text-sm dark:divide-ink-800">
                  {r.grants.map((g) => (
                    <li key={g.id} className="flex items-center justify-between gap-2 py-1.5">
                      <span>
                        {g.principal ?? g.principal_id}{' '}
                        <span className="text-xs text-ink-500">
                          ({t(`principal.${g.principal_type}`)}
                          {g.members != null ? `, ${t('members', { count: g.members })}` : ''})
                        </span>
                      </span>
                      <span className="flex items-center gap-2">
                        <span className="rounded bg-ink-100 px-1.5 py-0.5 text-xs dark:bg-ink-800">{t(`roles.${g.role}`)}</span>
                        {manage ? (
                          <Button onClick={() => revoke.mutate(g.id)} disabled={revoke.isPending}>
                            {t('remove')}
                          </Button>
                        ) : null}
                      </span>
                    </li>
                  ))}
                </ul>
                {manage ? (
                  <form
                    className="flex flex-wrap items-end gap-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (pid) grant.mutate();
                    }}
                  >
                    <div>
                      <label className="field" htmlFor="acc-ptype">
                        {t('add.type')}
                      </label>
                      <select
                        id="acc-ptype"
                        className="input"
                        value={ptype}
                        onChange={(e) => {
                          setPtype(e.target.value as PrincipalType);
                          setPid('');
                        }}
                      >
                        {(['user', 'group', 'idp_group'] as const).map((p) => (
                          <option key={p} value={p}>
                            {t(`principal.${p}`)}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="field" htmlFor="acc-who">
                        {t('add.who')}
                      </label>
                      <select id="acc-who" className="input" value={pid} onChange={(e) => setPid(e.target.value)}>
                        <option value="">{t('add.choose')}</option>
                        {options.map((o) => (
                          <option key={o.id} value={o.id}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="field" htmlFor="acc-role">
                        {t('add.role')}
                      </label>
                      <select id="acc-role" className="input" value={role} onChange={(e) => setRole(e.target.value as AccessRole)}>
                        {ROLES.map((x) => (
                          <option key={x} value={x}>
                            {t(`roles.${x}`)}
                          </option>
                        ))}
                      </select>
                    </div>
                    <Button type="submit" variant="primary" disabled={!pid || grant.isPending}>
                      {t('add.submit')}
                    </Button>
                  </form>
                ) : null}
              </section>

              <section aria-labelledby="acc-who-has" className="space-y-2">
                <div className="flex items-center gap-1">
                  <h3 id="acc-who-has" className="text-sm font-semibold">
                    {t('people.title')}
                  </h3>
                  <HelpTip id="workspace.accessWhoHas" />
                </div>
                <div className="max-h-64 overflow-auto table-scroll">
                  <table className="w-full text-xs">
                    <thead className="text-left text-ink-500">
                      <tr>
                        <th scope="col" className="py-1 pr-2 font-medium">{t('people.person')}</th>
                        <th scope="col" className="py-1 pr-2 font-medium">{t('people.level')}</th>
                        <th scope="col" className="py-1 pr-2 font-medium">{t('people.reason')}</th>
                        {manage ? <th scope="col" className="py-1 font-medium"><span className="sr-only">{t('people.actions')}</span></th> : null}
                      </tr>
                    </thead>
                    <tbody>
                      {r.people.map((p) => (
                        <tr key={p.user_id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                          <td className="py-1 pr-2">
                            {p.name} <span className="text-ink-500">{p.email}</span>
                          </td>
                          <td className="py-1 pr-2">{t(`roles.${p.level}`)}</td>
                          <td className="py-1 pr-2 text-ink-500">{p.via.map((v) => sourceLabel(tLoose, v.source)).join(', ')}</td>
                          {manage ? (
                            <td className="py-1 text-right">
                              {r.owner?.user_id !== p.user_id && p.level !== 'viewer' ? (
                                <button type="button" className="text-accent-700 hover:underline" onClick={() => transfer.mutate(p.user_id)}>
                                  {t('makeOwner')}
                                </button>
                              ) : null}
                            </td>
                          ) : null}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {r.truncated ? <p className="text-xs text-ink-500">{t('people.truncated')}</p> : null}
              </section>
            </>
          )}
          {error ? (
            <p role="alert" className="text-sm text-danger-600">
              {error}
            </p>
          ) : null}
        </div>
      ) : null}
    </Dialog>
  );
}

/** A button that opens the panel for one resource. */
export function AccessButton({ wsId, kind, resourceId }: { wsId: string; kind: AccessKind; resourceId: string }) {
  const { t } = useTranslation('access');
  const [open, setOpen] = useState(false);
  return (
    <>
      <span className="inline-flex items-center gap-1">
        <button type="button" className="btn-secondary" onClick={() => setOpen(true)}>
          {t('button')}
        </button>
        <HelpTip id="workspace.accessWhoHas" />
      </span>
      {open ? <AccessPanel wsId={wsId} kind={kind} resourceId={resourceId} open onClose={() => setOpen(false)} /> : null}
    </>
  );
}

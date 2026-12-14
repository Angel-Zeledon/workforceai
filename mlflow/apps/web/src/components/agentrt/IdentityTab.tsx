/** The agent's own identity: optional; without it tools run as the person (or trigger owner) who starts the run. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { agentShipApi, type IdentityRole, type IdentityScope } from '@/api/agentrt';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { ErrorLine, Field } from './shipCommon';
import { errorCode, inputCls, useShipT } from './shipHelpers';
import { useConfirmAction } from '@/components/useConfirmAction';

const ROLES: IdentityRole[] = ['service_account', 'viewer', 'member'];
const SCOPES: IdentityScope[] = ['read', 'predict', 'write'];

export function IdentityTab({ wsId, agentId, isAdmin, runsAsAgent }: { wsId: string; agentId: string; isAdmin: boolean; runsAsAgent: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const ident = useQuery({ queryKey: ['agent-identity', wsId, agentId], queryFn: () => agentShipApi.identity(wsId, agentId) });
  const [role, setRole] = useState<IdentityRole | null>(null);
  const [scopes, setScopes] = useState<IdentityScope[] | null>(null);
  const cur = ident.data ?? null;
  const shownRole = role ?? cur?.role ?? 'service_account';
  const shownScopes = scopes ?? cur?.scopes ?? ['read'];
  const refresh = () => qc.invalidateQueries({ queryKey: ['agent-identity', wsId, agentId] });
  const put = useMutation({
    mutationFn: () => agentShipApi.putIdentity(wsId, agentId, { role: shownRole, scopes: shownScopes }),
    onSuccess: () => {
      setRole(null);
      setScopes(null);
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: () => agentShipApi.deleteIdentity(wsId, agentId), onSuccess: refresh });
  const adminOnly = [put.error, remove.error].some((e) => errorCode(e) === 'agent_identity_admin_only');
  return (
    <>
      {dialog}
    <div className="max-w-2xl space-y-4">
      <div className="flex items-start gap-1">
        <p className="hint">{tt('identity.intro')}</p>
        <HelpTip id="workspace.agentShipIdentity" />
      </div>
      {runsAsAgent && !cur && !ident.isLoading ? <p className="pill-warn">{tt('identity.needed')}</p> : null}
      <ErrorLine error={ident.error} />
      <div className="rounded-md border border-ink-200 p-3 text-[13px] dark:border-ink-700">
        {cur ? (
          <dl className="grid grid-cols-2 gap-y-1">
            <dt className="hint">{tt('identity.role')}</dt>
            <dd>{tt(`identity.roles.${cur.role}`)}</dd>
            <dt className="hint">{tt('identity.scopes')}</dt>
            <dd>{cur.scopes.map((s) => tt(`identity.scope.${s}`)).join(', ')}</dd>
            <dt className="hint">{tt('identity.created')}</dt>
            <dd>{formatDateTime(cur.created_at)}</dd>
          </dl>
        ) : (
          <p>{tt('identity.none')}</p>
        )}
        <p className="hint mt-2">{tt('identity.keyHidden')}</p>
      </div>
      {isAdmin ? (
        <div className="space-y-3 rounded-md border border-ink-200 p-3 dark:border-ink-700">
          <Field label={tt('identity.role')} htmlFor="id-role" help="workspace.agentShipIdentityRole">
            <select id="id-role" className={inputCls} value={shownRole} onChange={(e) => setRole(e.target.value as IdentityRole)}>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {tt(`identity.roles.${r}`)}
                </option>
              ))}
            </select>
          </Field>
          <fieldset>
            <legend className="flex items-center gap-1 text-[12.5px] font-medium">
              {tt('identity.scopes')} <HelpTip id="workspace.agentShipIdentityScopes" />
            </legend>
            <div className="mt-1 flex gap-4 text-[13px]">
              {SCOPES.map((s) => (
                <label key={s} className="flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={shownScopes.includes(s)}
                    onChange={() => {
                      const next = shownScopes.includes(s) ? shownScopes.filter((x) => x !== s) : [...shownScopes, s];
                      if (next.length) setScopes(next);
                    }}
                  />
                  {tt(`identity.scope.${s}`)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex gap-2">
            <button type="button" className="btn-primary" disabled={put.isPending} onClick={() => put.mutate()}>
              {cur ? tt('identity.update') : tt('identity.create')}
            </button>
            {cur ? (
              <button
                type="button"
                className="btn-ghost text-red-600 dark:text-red-400"
                onClick={() => {
                  ask({ kind: 'remove', body: tt('identity.confirmRemove'), onConfirm: () => remove.mutate() });
                }}
              >
                {tt('identity.remove')}
              </button>
            ) : null}
          </div>
        </div>
      ) : (
        <p className="hint">{tt('identity.adminsOnly')}</p>
      )}
      {adminOnly ? (
        <p role="alert" className="pill-warn">
          {tt('identity.adminsOnly')}
        </p>
      ) : (
        <ErrorLine error={put.error ?? remove.error} />
      )}
    </div>
    </>
  );
}

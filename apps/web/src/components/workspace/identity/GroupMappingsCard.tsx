import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2, Users } from 'lucide-react';
import { workspaceRolesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { GroupMapping } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { useRoleLabel } from '@/components/workspace/roleLabels';

interface Row {
  key: number;
  group: string;
  /** `role:<id>` or `custom:<id>`. */
  target: string;
}

function targetOf(m: GroupMapping): string {
  return m.custom_role_id ? `custom:${m.custom_role_id}` : `role:${m.role ?? 'member'}`;
}

function mappingOf(group: string, target: string): GroupMapping {
  return target.startsWith('custom:')
    ? { group: group.trim(), custom_role_id: target.slice('custom:'.length) }
    : { group: group.trim(), role: target.slice('role:'.length) };
}

let nextKey = 1;

/** Identity-provider group -> role. Applied at every SSO sign-in and SCIM change when role sync is on. */
export function GroupMappingsCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const roleLabel = useRoleLabel();
  const mappings = useQuery({
    queryKey: ['group-mappings', wsId],
    queryFn: () => workspaceRolesApi.groupMappings(wsId),
  });
  const catalogue = useQuery({
    queryKey: ['permissions', wsId],
    queryFn: () => workspaceRolesApi.catalogue(wsId),
  });
  const [rows, setRows] = useState<Row[]>([]);
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    if (!mappings.data) return;
    setRows(mappings.data.mappings.map((m) => ({ key: nextKey++, group: m.group, target: targetOf(m) })));
    setDirty(false);
  }, [mappings.data]);

  const save = useMutation({
    mutationFn: () =>
      workspaceRolesApi.saveGroupMappings(
        wsId,
        rows.filter((r) => r.group.trim()).map((r) => mappingOf(r.group, r.target)),
      ),
    onSuccess: (data) => qc.setQueryData(['group-mappings', wsId], data),
  });

  const builtins = (catalogue.data?.roles ?? []).filter((r) => r.assignable);
  const customs = catalogue.data?.custom_roles ?? [];
  const update = (key: number, patch: Partial<Row>) => {
    setDirty(true);
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };
  const lower = rows.map((r) => r.group.trim().toLowerCase()).filter(Boolean);
  const duplicate = lower.find((g, i) => lower.indexOf(g) !== i);

  return (
    <Card
      header={
        <>
          <Users className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('identity.groups.title')}</span>
          <HelpTip id="workspace.groupMapping" />
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('identity.groups.intro')}</p>
      {mappings.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {mappings.error && (
        <p role="alert" className="error">
          {errorMessage(mappings.error)}
        </p>
      )}
      {mappings.data && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!duplicate) save.mutate();
          }}
          className="space-y-3"
        >
          {!mappings.data.group_role_sync && (
            <p className="rounded-md bg-ink-100 px-3 py-2 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-300">
              {t('identity.groups.syncOff')}
            </p>
          )}
          {rows.length === 0 ? (
            <p className="hint">{t('identity.groups.empty')}</p>
          ) : (
            <ul className="space-y-2">
              {rows.map((r, i) => (
                <li key={r.key} className="flex flex-wrap items-end gap-2">
                  <div className="min-w-48 flex-1">
                    <label className={i === 0 ? 'field' : 'sr-only'} htmlFor={`${id}-g${r.key}`}>
                      {t('identity.groups.group')}
                    </label>
                    <input
                      id={`${id}-g${r.key}`}
                      className="input"
                      maxLength={256}
                      placeholder={t('identity.groups.groupPlaceholder')}
                      value={r.group}
                      onChange={(e) => update(r.key, { group: e.target.value })}
                    />
                  </div>
                  <div className="min-w-44">
                    <label className={i === 0 ? 'field' : 'sr-only'} htmlFor={`${id}-r${r.key}`}>
                      {t('identity.groups.role')}
                    </label>
                    <select
                      id={`${id}-r${r.key}`}
                      className="input"
                      value={r.target}
                      onChange={(e) => update(r.key, { target: e.target.value })}
                    >
                      <optgroup label={t('identity.groups.builtin')}>
                        {builtins.map((b) => (
                          <option key={b.role} value={`role:${b.role}`}>
                            {roleLabel(b.role)}
                          </option>
                        ))}
                        {/* Keep a stored value selectable while the catalogue loads. */}
                        {r.target.startsWith('role:') && !builtins.some((b) => `role:${b.role}` === r.target) && (
                          <option value={r.target}>{roleLabel(r.target.slice(5))}</option>
                        )}
                      </optgroup>
                      {customs.length > 0 && (
                        <optgroup label={t('identity.groups.custom')}>
                          {customs.map((c) => (
                            <option key={c.id} value={`custom:${c.id}`}>
                              {c.name}
                            </option>
                          ))}
                        </optgroup>
                      )}
                    </select>
                  </div>
                  <Button
                    icon={Trash2}
                    aria-label={t('identity.groups.removeAria', { group: r.group || t('identity.groups.group') })}
                    onClick={() => {
                      setDirty(true);
                      setRows((prev) => prev.filter((x) => x.key !== r.key));
                    }}
                  />
                </li>
              ))}
            </ul>
          )}
          {duplicate && (
            <p role="alert" className="error">
              {t('identity.groups.duplicate', { group: duplicate })}
            </p>
          )}
          {save.error && (
            <p role="alert" className="error">
              {errorMessage(save.error)}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              icon={Plus}
              disabled={rows.length >= 200}
              onClick={() => {
                setDirty(true);
                setRows((prev) => [...prev, { key: nextKey++, group: '', target: 'role:member' }]);
              }}
            >
              {t('identity.groups.add')}
            </Button>
            <Button type="submit" variant="primary" disabled={!dirty || !!duplicate || save.isPending}>
              {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </Button>
            {save.isSuccess && !dirty && (
              <span role="status" className="text-sm text-ink-500">
                {t('states.saved', { ns: 'common' })}
              </span>
            )}
          </div>
        </form>
      )}
    </Card>
  );
}

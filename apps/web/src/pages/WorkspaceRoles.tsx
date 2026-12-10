/**
 * Settings > Roles & permissions: what each built-in role may do (read from
 * the API's catalogue, never hardcoded) and the workspace's custom roles,
 * each a named subset of one built-in role's permissions.
 *
 * Anyone in the workspace can read the matrix; creating, editing and
 * deleting custom roles needs `member.manage` (the API enforces it, the
 * buttons are hidden without it).
 */
import { useEffect, useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Check, Minus, Pencil, Plus, Trash2, UserCog } from 'lucide-react';
import { workspaceRolesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { CustomRole, PermissionCatalogue } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { HelpTip } from '@/components/ui/HelpTip';
import { Dialog } from '@/components/Dialog';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { usePermissionLabel, useRoleLabel } from '@/components/workspace/roleLabels';

const TIERS = ['read', 'write', 'operate', 'admin', 'owner'] as const;

function MatrixCard({ catalogue }: { catalogue: PermissionCatalogue }) {
  const { t } = useTranslation('settings');
  const roleLabel = useRoleLabel();
  const permLabel = usePermissionLabel();
  const byTier = TIERS.map((tier) => ({
    tier,
    perms: catalogue.permissions.filter((p) => p.tier === tier),
  })).filter((g) => g.perms.length > 0);
  const sets = new Map(catalogue.roles.map((r) => [r.role, new Set(r.permissions)]));
  return (
    <Card
      header={
        <>
          <span>{t('roles.matrix.title')}</span>
          <HelpTip id="workspace.permissionTiers" />
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('roles.matrix.intro')}</p>
      <div className="overflow-x-auto table-scroll">
        <table className="w-full text-xs">
          <thead className="text-ink-500">
            <tr>
              <th scope="col" className="sticky left-0 bg-white py-2 pr-3 text-left font-medium dark:bg-ink-900">
                {t('roles.matrix.permission')}
              </th>
              {catalogue.roles.map((r) => (
                <th key={r.role} scope="col" className="px-2 py-2 text-center font-medium">
                  {roleLabel(r.role)}
                </th>
              ))}
            </tr>
          </thead>
          {byTier.map((g) => (
            <tbody key={g.tier}>
              <tr>
                <th
                  scope="rowgroup"
                  colSpan={catalogue.roles.length + 1}
                  className="pt-3 pb-1 text-left text-[11px] font-semibold uppercase tracking-wide text-ink-500"
                >
                  {t(`roles.tiers.${g.tier}`)}
                </th>
              </tr>
              {g.perms.map((p) => (
                <tr key={p.key} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <th scope="row" className="sticky left-0 bg-white py-1.5 pr-3 text-left font-normal dark:bg-ink-900">
                    {permLabel(p.key)}
                  </th>
                  {catalogue.roles.map((r) => {
                    const has = sets.get(r.role)?.has(p.key) ?? false;
                    return (
                      <td key={r.role} className="px-2 py-1.5 text-center">
                        {has ? (
                          <Check className="mx-auto h-3.5 w-3.5 text-success-600" aria-hidden />
                        ) : (
                          <Minus className="mx-auto h-3.5 w-3.5 text-ink-300 dark:text-ink-600" aria-hidden />
                        )}
                        <span className="sr-only">{has ? t('roles.matrix.yes') : t('roles.matrix.no')}</span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </Card>
  );
}

interface EditorProps {
  wsId: string;
  catalogue: PermissionCatalogue;
  /** null = create. */
  role: CustomRole | null;
  onClose: () => void;
}

function RoleEditor({ wsId, catalogue, role, onClose }: EditorProps) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const roleLabel = useRoleLabel();
  const permLabel = usePermissionLabel();
  const bases = catalogue.roles.filter((r) => r.assignable);
  const [name, setName] = useState(role?.name ?? '');
  const [description, setDescription] = useState(role?.description ?? '');
  const [base, setBase] = useState(role?.base_role ?? bases.find((r) => r.role === 'member')?.role ?? bases[0]?.role ?? '');
  const [perms, setPerms] = useState<Set<string>>(() => new Set(role?.permissions ?? ['workspace.read']));
  const allowed = useMemo(() => new Set(catalogue.roles.find((r) => r.role === base)?.permissions ?? []), [catalogue, base]);

  // A narrower base role drops the permissions it does not include.
  useEffect(() => {
    setPerms((prev) => new Set([...prev].filter((p) => allowed.has(p))));
  }, [allowed]);

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        description: description.trim() || null,
        base_role: base,
        permissions: [...perms].filter((p) => allowed.has(p)),
      };
      return role ? workspaceRolesApi.update(wsId, role.id, body) : workspaceRolesApi.create(wsId, body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['permissions', wsId] });
      void qc.invalidateQueries({ queryKey: ['custom-roles', wsId] });
      onClose();
    },
  });

  const toggle = (key: string, on: boolean) =>
    setPerms((prev) => {
      const next = new Set(prev);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });

  const visible = catalogue.permissions.filter((p) => allowed.has(p.key));
  return (
    <Dialog
      open
      onClose={onClose}
      title={role ? t('roles.custom.editTitle', { name: role.name }) : t('roles.custom.createTitle')}
      size="lg"
      footer={
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button
            type="submit"
            form={`${id}-form`}
            variant="primary"
            disabled={!name.trim() || !base || save.isPending}
          >
            {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
          </Button>
        </div>
      }
    >
      <form
        id={`${id}-form`}
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && base && !save.isPending) save.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="field" htmlFor={`${id}-name`}>
              {t('roles.custom.name')}
            </label>
            <input
              id={`${id}-name`}
              className="input"
              maxLength={64}
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <label className="field" htmlFor={`${id}-base`}>
              <span className="inline-flex items-center gap-1">
                {t('roles.custom.base')}
                <HelpTip id="workspace.customRoleBase" />
              </span>
            </label>
            <select id={`${id}-base`} className="input" value={base} onChange={(e) => setBase(e.target.value)}>
              {bases.map((r) => (
                <option key={r.role} value={r.role}>
                  {roleLabel(r.role)}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div>
          <label className="field" htmlFor={`${id}-desc`}>
            {t('roles.custom.description')}
          </label>
          <input
            id={`${id}-desc`}
            className="input"
            maxLength={512}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <fieldset>
          <legend className="field">{t('roles.custom.permissions')}</legend>
          <p className="hint mb-2">{t('roles.custom.permissionsHint', { role: roleLabel(base) })}</p>
          <div className="grid gap-x-6 gap-y-1.5 sm:grid-cols-2">
            {visible.map((p) => {
              const locked = p.key === 'workspace.read';
              return (
                <label key={p.key} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={locked || perms.has(p.key)}
                    disabled={locked}
                    onChange={(e) => toggle(p.key, e.target.checked)}
                  />
                  <span>{permLabel(p.key)}</span>
                  <span className="text-xs text-ink-500">{t(`roles.tiers.${p.tier as (typeof TIERS)[number]}`)}</span>
                </label>
              );
            })}
          </div>
        </fieldset>
        {save.error && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}
      </form>
    </Dialog>
  );
}

function CustomRolesCard({
  wsId,
  catalogue,
  canManage,
}: {
  wsId: string;
  catalogue: PermissionCatalogue;
  canManage: boolean;
}) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const roleLabel = useRoleLabel();
  const [editing, setEditing] = useState<CustomRole | 'new' | null>(null);
  const [deleting, setDeleting] = useState<CustomRole | null>(null);
  const remove = useMutation({
    mutationFn: (r: CustomRole) => workspaceRolesApi.remove(wsId, r.id),
    onSuccess: () => {
      setDeleting(null);
      void qc.invalidateQueries({ queryKey: ['permissions', wsId] });
      void qc.invalidateQueries({ queryKey: ['custom-roles', wsId] });
    },
  });
  const roles = catalogue.custom_roles;
  return (
    <Card
      header={
        <>
          <UserCog className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('roles.custom.title')}</span>
          <HelpTip id="workspace.customRole" />
          {canManage && (
            <Button className="ml-auto" icon={Plus} onClick={() => setEditing('new')}>
              {t('roles.custom.create')}
            </Button>
          )}
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('roles.custom.intro')}</p>
      {roles.length === 0 ? (
        <p className="hint">{canManage ? t('roles.custom.emptyAdmin') : t('roles.custom.empty')}</p>
      ) : (
        <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="text-ink-500">
              <tr>
                <th className="py-2 pr-3 text-left font-medium">{t('roles.custom.name')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('roles.custom.base')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('roles.custom.permissions')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('roles.custom.members')}</th>
                {canManage && <th className="py-2" />}
              </tr>
            </thead>
            <tbody>
              {roles.map((r) => (
                <tr key={r.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <td className="py-2 pr-3">
                    <div className="font-medium text-ink-900 dark:text-ink-50">{r.name}</div>
                    {r.description && <div className="text-xs text-ink-500">{r.description}</div>}
                  </td>
                  <td className="py-2 pr-3">{roleLabel(r.base_role)}</td>
                  <td className="py-2 pr-3">{t('roles.custom.permissionCount', { count: r.permissions.length })}</td>
                  <td className="py-2 pr-3">{r.member_count}</td>
                  {canManage && (
                    <td className="py-2 text-right whitespace-nowrap">
                      <Button
                        icon={Pencil}
                        aria-label={t('roles.custom.editAria', { name: r.name })}
                        onClick={() => setEditing(r)}
                      />{' '}
                      <Button
                        icon={Trash2}
                        className="!text-red-600 dark:!text-red-400"
                        aria-label={t('roles.custom.deleteAria', { name: r.name })}
                        onClick={() => {
                          remove.reset();
                          setDeleting(r);
                        }}
                      />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <RoleEditor
          wsId={wsId}
          catalogue={catalogue}
          role={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        title={t('roles.custom.deleteTitle', { name: deleting?.name ?? '' })}
        body={t('roles.custom.deleteBody')}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => deleting && remove.mutate(deleting)}
        onClose={() => setDeleting(null)}
      />
    </Card>
  );
}

export function WorkspaceRoles() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const catalogue = useQuery({
    queryKey: ['permissions', wsId],
    queryFn: () => workspaceRolesApi.catalogue(wsId),
    enabled: !!wsId,
  });
  const mine = useQuery({
    queryKey: ['my-permissions', wsId],
    queryFn: () => workspaceRolesApi.myPermissions(wsId),
    enabled: !!wsId,
  });
  const canManage = !!mine.data?.permissions.includes('member.manage');
  return (
    <div className="space-y-6">
      <SectionHeader title={t('roles.title')} description={t('roles.subtitle')} />
      {catalogue.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {catalogue.error && (
        <div className="card space-y-2">
          <p role="alert" className="error">
            {errorMessage(catalogue.error)}
          </p>
          <Button onClick={() => void catalogue.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
        </div>
      )}
      {catalogue.data && (
        <>
          <CustomRolesCard wsId={wsId} catalogue={catalogue.data} canManage={canManage} />
          <MatrixCard catalogue={catalogue.data} />
        </>
      )}
    </div>
  );
}

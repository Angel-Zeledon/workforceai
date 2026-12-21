/** Settings > Security > Row security: rules, member attributes and the "view as" preview. */
import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Eye } from 'lucide-react';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import {
  FILTERED_ROLES,
  formatAttributes,
  parseAttributes,
  rowSecurityApi,
  splitList,
  type RlsOp,
  type RlsPolicy,
  type RlsPolicyWrite,
  type RlsPreview,
  type RlsSubjectType,
  type RlsValueSource,
} from '@/api/rowSecurity';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type SourceKind = 'attr' | 'role' | 'user' | 'literal';

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function describeValue(v: RlsValueSource): string {
  if ('attr' in v) return `attr:${v.attr}`;
  if ('role' in v) return 'role';
  if ('user' in v) return 'user';
  return v.literal.join(', ');
}

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function buildPolicy(input: {
  name: string;
  dataSource: string;
  column: string;
  op: RlsOp;
  kind: SourceKind;
  attr: string;
  literal: string;
  subjectType: RlsSubjectType;
  subjectIds: string;
}): RlsPolicyWrite | null {
  const ids = splitList(input.subjectIds);
  let value_source: RlsValueSource;
  if (input.kind === 'attr') value_source = { attr: input.attr.trim().toLowerCase() };
  else if (input.kind === 'role') value_source = { role: true };
  else if (input.kind === 'user') value_source = { user: true };
  else value_source = { literal: splitList(input.literal) };
  const valueOk =
    input.kind === 'attr'
      ? !!input.attr.trim()
      : input.kind === 'literal'
        ? value_source && 'literal' in value_source && value_source.literal.length > 0
        : true;
  if (!input.name.trim() || !input.dataSource || !input.column.trim() || !ids.length || !valueOk)
    return null;
  return {
    name: input.name.trim(),
    target_kind: 'data_source',
    target_id: input.dataSource,
    column: input.column.trim(),
    op: input.op,
    value_source,
    subjects: ids.map((id) => ({ type: input.subjectType, id })),
    enabled: true,
  };
}

export function RowSecurityCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const policies = useQuery({ queryKey: ['rls-policies', wsId], queryFn: () => rowSecurityApi.policies(wsId) });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const members = useQuery({ queryKey: ['rls-attributes', wsId], queryFn: () => rowSecurityApi.attributes(wsId) });

  const [name, setName] = useState('');
  const [dataSource, setDataSource] = useState('');
  const [column, setColumn] = useState('');
  const [op, setOp] = useState<RlsOp>('in');
  const [kind, setKind] = useState<SourceKind>('attr');
  const [attr, setAttr] = useState('');
  const [literal, setLiteral] = useState('');
  const [subjectType, setSubjectType] = useState<RlsSubjectType>('role');
  const [subjectIds, setSubjectIds] = useState('viewer');
  const [target, setTarget] = useState<RlsPolicy | null>(null);

  const [member, setMember] = useState('');
  const [attrText, setAttrText] = useState('');
  const [attrNote, setAttrNote] = useState<string | null>(null);
  const [viewMember, setViewMember] = useState('');
  const [viewSource, setViewSource] = useState('');
  const [preview, setPreview] = useState<RlsPreview | null>(null);

  const sourceName = (sid: string) => sources.data?.find((s) => s.id === sid)?.name ?? sid;
  const draft = buildPolicy({ name, dataSource, column, op, kind, attr, literal, subjectType, subjectIds });

  const neverFiltered = subjectType === 'role' ? splitList(subjectIds).filter((r) => !FILTERED_ROLES.has(r)) : [];
  const filtersNobody = (p: RlsPolicy) => p.subjects.every((s) => s.type === 'role' && !FILTERED_ROLES.has(s.id));

  const refresh = () => qc.invalidateQueries({ queryKey: ['rls-policies', wsId] });
  const create = useMutation({
    mutationFn: (body: RlsPolicyWrite) => rowSecurityApi.createPolicy(wsId, body),
    onSuccess: () => {
      setName('');
      setColumn('');
      setLiteral('');
      void refresh();
      void qc.invalidateQueries({ queryKey: ['billing', wsId] });
    },
  });
  const toggle = useMutation({
    mutationFn: (p: RlsPolicy) => rowSecurityApi.patchPolicy(p.id, { enabled: !p.enabled }),
    onSuccess: () => void refresh(),
  });
  const remove = useMutation({
    mutationFn: (p: RlsPolicy) => rowSecurityApi.deletePolicy(p.id),
    onSuccess: () => {
      setTarget(null);
      void refresh();
    },
  });
  const saveAttrs = useMutation({
    mutationFn: () => rowSecurityApi.setAttributes(wsId, member, parseAttributes(attrText)),
    onSuccess: () => {
      setAttrNote(t('security.rls.saved'));
      void qc.invalidateQueries({ queryKey: ['rls-attributes', wsId] });
    },
  });
  const view = useMutation({
    mutationFn: () => rowSecurityApi.preview(wsId, { data_source_id: viewSource, user_id: viewMember }),
    onSuccess: setPreview,
  });

  const pickMember = (uid: string) => {
    setMember(uid);
    setAttrNote(null);
    const m = members.data?.find((x) => x.user_id === uid);
    setAttrText(m ? formatAttributes(m.attributes) : '');
  };

  return (
    <Card
      header={
        <>
          <Eye className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('security.rls.title')}</span>
          <HelpTip id="workspace.rlsPolicy" />
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('security.rls.intro')}</p>
      {policies.error && <ErrorBanner error={policies.error} className="mb-3" />}
      {policies.data && policies.data.length === 0 && <p className="hint mb-3">{t('security.rls.none')}</p>}
      {policies.data && policies.data.length > 0 && (
        <div className="table-scroll mb-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-ink-500">
              <tr>
                <th className="py-2 pr-3 text-left font-medium">{t('security.rls.name')}</th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">
                    {t('security.rls.dataSource')}
                    <HelpTip id="workspace.rlsDataSource" />
                  </span>
                </th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">
                    {t('security.rls.filter')}
                    <HelpTip id="workspace.rlsColumn" />
                  </span>
                </th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">
                    {t('security.rls.appliesTo')}
                    <HelpTip id="workspace.rlsSubjects" />
                  </span>
                </th>
                <th className="py-2 pr-3 text-left font-medium">
                  <span className="inline-flex items-center gap-1">
                    {t('security.rls.enabled')}
                    <HelpTip id="workspace.rlsEnabled" />
                  </span>
                </th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {policies.data.map((p) => (
                <tr key={p.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <td className="py-2 pr-3">{p.name}</td>
                  <td className="py-2 pr-3">{sourceName(p.target_id)}</td>
                  <td className="py-2 pr-3">
                    <code className="text-xs">
                      {p.column} {p.op === 'eq' ? '=' : 'in'} {describeValue(p.value_source)}
                    </code>
                  </td>
                  <td className="py-2 pr-3">{p.subjects.map((s) => `${s.type}:${s.id}`).join(', ')}</td>
                  <td className="py-2 pr-3">
                    <Switch
                      checked={p.enabled}
                      onChange={() => toggle.mutate(p)}
                      aria-label={`${t('security.rls.enabled')} ${p.name}`}
                    />
                    {filtersNobody(p) && (
                      <span className="mt-1 block text-xs text-amber-700 dark:text-amber-400">{t('security.rls.filtersNobody')}</span>
                    )}
                  </td>
                  <td className="py-2 text-right">
                    <Button className="!text-red-600 dark:!text-red-400" onClick={() => setTarget(p)}>
                      {t('security.rls.delete')}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form
        className="grid gap-4 md:grid-cols-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft) create.mutate(draft);
        }}
      >
        <div>
          <label className="field" htmlFor={`${id}-name`}>{t('security.rls.name')}</label>
          <input id={`${id}-name`} className="input" value={name} placeholder={t('security.rls.namePlaceholder')} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-ds`} help="workspace.rlsDataSource">{t('security.rls.dataSource')}</HelpLabel>
          <select id={`${id}-ds`} className="input" value={dataSource} onChange={(e) => setDataSource(e.target.value)}>
            <option value="">{t('security.rls.pickSource')}</option>
            {sources.data?.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-col`} help="workspace.rlsColumn">{t('security.rls.column')}</HelpLabel>
          <input id={`${id}-col`} className="input" value={column} placeholder={t('security.rls.columnPlaceholder')} onChange={(e) => setColumn(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-op`} help="workspace.rlsOperator">{t('security.rls.op')}</HelpLabel>
          <select id={`${id}-op`} className="input" value={op} onChange={(e) => setOp(e.target.value as RlsOp)}>
            <option value="in">{t('security.rls.ops.in')}</option>
            <option value="eq">{t('security.rls.ops.eq')}</option>
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-vs`} help="workspace.rlsValueSource">{t('security.rls.valueSource')}</HelpLabel>
          <select id={`${id}-vs`} className="input" value={kind} onChange={(e) => setKind(e.target.value as SourceKind)}>
            {(['attr', 'role', 'user', 'literal'] as SourceKind[]).map((k) => (
              <option key={k} value={k}>{t(`security.rls.vs.${k}`)}</option>
            ))}
          </select>
        </div>
        {kind === 'attr' && (
          <div>
            <label className="field" htmlFor={`${id}-attr`}>{t('security.rls.attrName')}</label>
            <input id={`${id}-attr`} className="input" value={attr} placeholder={t('security.rls.attrPlaceholder')} onChange={(e) => setAttr(e.target.value)} />
          </div>
        )}
        {kind === 'literal' && (
          <div>
            <label className="field" htmlFor={`${id}-lit`}>{t('security.rls.literal')}</label>
            <input id={`${id}-lit`} className="input" value={literal} placeholder={t('security.rls.literalPlaceholder')} onChange={(e) => setLiteral(e.target.value)} />
          </div>
        )}
        <div>
          <HelpLabel htmlFor={`${id}-st`} help="workspace.rlsSubjects">{t('security.rls.subjectType')}</HelpLabel>
          <select id={`${id}-st`} className="input" value={subjectType} onChange={(e) => setSubjectType(e.target.value as RlsSubjectType)}>
            {(['role', 'user', 'group', 'embed'] as RlsSubjectType[]).map((k) => (
              <option key={k} value={k}>{t(`security.rls.subjects.${k}`)}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="field" htmlFor={`${id}-si`}>{t('security.rls.subjectIds')}</label>
          <input id={`${id}-si`} className="input" value={subjectIds} placeholder={t('security.rls.subjectPlaceholder')} onChange={(e) => setSubjectIds(e.target.value)} />
          {neverFiltered.length > 0 && (
            <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-400">
              {t('security.rls.neverFiltered', { roles: neverFiltered.join(', ') })}
            </p>
          )}
        </div>
        <div className="flex items-end gap-2 md:col-span-3">
          <Button type="submit" variant="primary" disabled={!draft || create.isPending}>
            {create.isPending ? t('security.rls.adding') : t('security.rls.add')}
          </Button>
          <span className="hint">{t('security.rls.limitHint')}</span>
        </div>
        {create.error && <ErrorBanner error={create.error} />}
      </form>

      <div className="mt-6 border-t border-[#f1f1f3] pt-4 dark:border-ink-800">
        <h3 className="mb-1 inline-flex items-center gap-1 text-sm font-semibold">
          {t('security.rls.attributes')}
          <HelpTip id="workspace.rlsAttributes" />
        </h3>
        <p className="hint mb-3">{t('security.rls.attributesIntro')}</p>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label className="field" htmlFor={`${id}-mem`}>{t('security.rls.member')}</label>
            <select id={`${id}-mem`} className="input" value={member} onChange={(e) => pickMember(e.target.value)}>
              <option value="">{t('security.rls.pickMember')}</option>
              {members.data?.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.email} ({m.role})</option>
              ))}
            </select>
          </div>
          <div>
            <HelpLabel htmlFor={`${id}-attrs`} help="workspace.rlsAttributes">{t('security.rls.attributesText')}</HelpLabel>
            <textarea id={`${id}-attrs`} className="input" rows={3} value={attrText} placeholder={t('security.rls.attributesPlaceholder')} onChange={(e) => setAttrText(e.target.value)} />
          </div>
        </div>
        <div className="mt-3 flex items-center gap-3">
          <Button disabled={!member || saveAttrs.isPending} onClick={() => saveAttrs.mutate()}>
            {t('security.rls.saveAttributes')}
          </Button>
          {attrNote && <span role="status" className="text-sm text-ink-600 dark:text-ink-300">{attrNote}</span>}
        </div>
        {saveAttrs.error && <ErrorBanner error={saveAttrs.error} className="mt-2" />}
      </div>

      <div className="mt-6 border-t border-[#f1f1f3] pt-4 dark:border-ink-800">
        <h3 className="mb-1 inline-flex items-center gap-1 text-sm font-semibold">
          {t('security.rls.viewAs')}
          <HelpTip id="workspace.rlsViewAs" />
        </h3>
        <p className="hint mb-3">{t('security.rls.viewAsIntro')}</p>
        <div className="grid gap-4 md:grid-cols-3">
          <div>
            <label className="field" htmlFor={`${id}-vm`}>{t('security.rls.member')}</label>
            <select id={`${id}-vm`} className="input" value={viewMember} onChange={(e) => setViewMember(e.target.value)}>
              <option value="">{t('security.rls.pickMember')}</option>
              {members.data?.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.email}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="field" htmlFor={`${id}-vd`}>{t('security.rls.dataSource')}</label>
            <select id={`${id}-vd`} className="input" value={viewSource} onChange={(e) => setViewSource(e.target.value)}>
              <option value="">{t('security.rls.pickSource')}</option>
              {sources.data?.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>
          <div className="flex items-end">
            <Button disabled={!viewMember || !viewSource || view.isPending} onClick={() => view.mutate()}>
              {view.isPending ? t('security.rls.previewing') : t('security.rls.preview')}
            </Button>
          </div>
        </div>
        {view.error && <ErrorBanner error={view.error} className="mt-2" />}
        {preview && (
          <p role="status" className="mt-3 text-sm">
            {!preview.protected
              ? t('security.rls.notProtected')
              : !preview.enforced
                ? t('security.rls.notEnforced', { visible: preview.visible_rows ?? 0 })
                : preview.allowed
                ? t('security.rls.visible', { visible: preview.visible_rows ?? 0 })
                : `${t('security.rls.refused')}: ${t(`security.rls.refusal.${preview.code}`, { defaultValue: preview.code ?? '' })}`}
          </p>
        )}
      </div>

      <ConfirmDialog
        open={!!target}
        title={t('security.rls.deleteTitle')}
        body={t('security.rls.deleteBody')}
        confirmLabel={t('security.rls.deleteConfirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => target && remove.mutate(target)}
        onClose={() => setTarget(null)}
      />
    </Card>
  );
}

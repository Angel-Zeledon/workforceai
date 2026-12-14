/** Column roles of one entity: dimension / measure / date / key, a label and a hidden flag per column. */
import { useTranslation } from 'react-i18next';
import type { SemanticEntity, SemanticRole } from '@/api/semantic';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { addColumn, misfits, removeColumn, rolesFor, seedColumns, unlistedColumns, updateColumn, type SchemaColumn } from './semanticEditor';

const ROLES: SemanticRole[] = ['dimension', 'measure', 'date', 'key'];

export function ColumnRolesEditor({
  entity,
  schema,
  roles = ROLES,
  onChange,
}: {
  entity: SemanticEntity;
  /** Columns of the entity's data source (name + kind); empty while it loads. */
  schema: SchemaColumn[];
  roles?: SemanticRole[];
  onChange: (next: SemanticEntity) => void;
}) {
  const { t } = useTranslation('settings');
  const tt = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const cols = entity.columns ?? [];
  const kind = new Map(schema.map((c) => [c.name, c.kind]));
  const bad = misfits(entity, schema);
  const rest = unlistedColumns(entity, schema);
  return (
    <details className="w-full rounded-lg border border-ink-100 p-2 dark:border-ink-800">
      <summary className="flex cursor-pointer items-center gap-1 text-[13px] font-medium">
        {t('semantic.columns.title', { entity: entity.label || entity.key })}
        <span className="font-normal text-ink-500 dark:text-ink-400">{cols.length ? t('semantic.columns.count', { count: cols.length }) : t('semantic.columns.auto')}</span>
        <HelpTip id="bisem.colRole" />
      </summary>
      {schema.length === 0 ? (
        <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('semantic.columns.pickSource')}</p>
      ) : cols.length === 0 ? (
        <div className="mt-2 space-y-1">
          <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('semantic.columns.autoHint')}</p>
          <Button onClick={() => onChange({ ...entity, columns: seedColumns(schema) })}>{t('semantic.columns.customize')}</Button>
        </div>
      ) : (
        <div className="mt-2 space-y-2">
          {bad.length ? (
            <p role="alert" className="text-[12px] text-amber-700 dark:text-amber-300">
              {t('semantic.columns.misfit', { list: bad.join(', ') })}
            </p>
          ) : null}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr>
                  <th className="px-2 py-1 font-medium">{t('semantic.column')}</th>
                  <th className="px-2 py-1 font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('semantic.columns.role')} <HelpTip id="bisem.colRole" />
                    </span>
                  </th>
                  <th className="px-2 py-1 font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('semantic.label')} <HelpTip id="bisem.colLabel" />
                    </span>
                  </th>
                  <th className="px-2 py-1 font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('semantic.columns.hidden')} <HelpTip id="bisem.colHidden" />
                    </span>
                  </th>
                  <th className="px-2 py-1" />
                </tr>
              </thead>
              <tbody>
                {cols.map((c) => {
                  const k = kind.get(c.name) ?? 'categorical';
                  return (
                    <tr key={c.name} className="border-t border-ink-100 dark:border-ink-800">
                      <td className="px-2 py-1">
                        {c.name} <span className="text-[11px] text-ink-500 dark:text-ink-400">({tt(`semantic.columns.kinds.${k}`)})</span>
                      </td>
                      <td className="px-2 py-1">
                        <Select
                          className="w-32"
                          aria-label={t('semantic.columns.roleOf', { name: c.name })}
                          value={c.role}
                          onChange={(v) => onChange(updateColumn(entity, c.name, { role: v as SemanticRole }))}
                          options={[...new Set([...rolesFor(k, roles), c.role])].map((r) => ({ value: r, label: tt(`semantic.columns.roles.${r}`) }))}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <input
                          className="input w-full min-w-[8rem]"
                          aria-label={t('semantic.columns.labelOf', { name: c.name })}
                          value={c.label ?? ''}
                          onChange={(e) => onChange(updateColumn(entity, c.name, { label: e.target.value || null }))}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <input
                          type="checkbox"
                          aria-label={t('semantic.columns.hiddenOf', { name: c.name })}
                          checked={!!c.hidden}
                          onChange={(e) => onChange(updateColumn(entity, c.name, { hidden: e.target.checked }))}
                        />
                      </td>
                      <td className="px-2 py-1">
                        <Button variant="ghost" aria-label={t('semantic.columns.removeOf', { name: c.name })} onClick={() => onChange(removeColumn(entity, c.name))}>
                          {t('semantic.removeRow')}
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {rest.length ? (
            <div className="flex flex-wrap items-center gap-2">
              <Select
                className="w-48"
                aria-label={t('semantic.columns.add')}
                value=""
                onChange={(v) => {
                  const col = rest.find((x) => x.name === v);
                  if (col) onChange(addColumn(entity, col));
                }}
                options={[{ value: '', label: t('semantic.columns.add') }, ...rest.map((c) => ({ value: c.name, label: c.name }))]}
              />
            </div>
          ) : null}
        </div>
      )}
    </details>
  );
}

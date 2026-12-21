import { useTranslation } from 'react-i18next';
import { QUERY_PARAM_TYPES, type QueryParamDef, type QueryParamType } from '@/api/queryTypes';
import { ListInput } from '@/components/ui/DraftInputs';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { defaultText, isListType } from './queryUtils';

interface Props {
  defs: QueryParamDef[];
  values: Record<string, string>;
  onDefs: (defs: QueryParamDef[]) => void;
  onValues: (values: Record<string, string>) => void;
}

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

/** One row per `:name` of the query: its type, its default and the value to run with. */
export function ParamsPanel({ defs, values, onDefs, onValues }: Props) {
  const { t } = useTranslation('queries');
  const options = QUERY_PARAM_TYPES.map((p) => ({ value: p, label: t(`params.types.${p}`) }));
  const patch = (name: string, change: Partial<QueryParamDef>) =>
    onDefs(defs.map((d) => (d.name === name ? { ...d, ...change } : d)));
  return (
    <section aria-labelledby="query-params" className="space-y-2">
      <h3 id="query-params" className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('params.title')} <HelpTip id="data.queryParams" />
      </h3>
      {defs.length > 0 ? (
        <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-medium text-ink-500">
          <span className="inline-flex items-center gap-1">
            {t('params.typeHeader')} <HelpTip id="data.queryParamType" />
          </span>
          <span className="inline-flex items-center gap-1">
            {t('params.default')} <HelpTip id="data.queryParamDefault" />
          </span>
        </p>
      ) : null}
      {defs.length === 0 ? (
        <p className="text-xs text-ink-500">{t('params.none')}</p>
      ) : (
        <ul className="space-y-2">
          {defs.map((d) => (
            <li key={d.name} className="grid grid-cols-1 gap-2 sm:grid-cols-[8rem_11rem_1fr_1fr]">
              <code className="self-center truncate text-[13px] text-ink-700 dark:text-ink-200">:{d.name}</code>
              <Select
                aria-label={t('params.typeFor', { name: d.name })}
                options={options}
                value={d.type}
                onChange={(v) => patch(d.name, { type: v as QueryParamType, default: undefined })}
              />
              <input
                aria-label={t('params.valueFor', { name: d.name })}
                className={INPUT}
                value={values[d.name] ?? ''}
                placeholder={defaultText(d) ? `${t('params.default')}: ${defaultText(d)}` : ''}
                onChange={(e) => onValues({ ...values, [d.name]: e.target.value })}
              />
              {isListType(d.type) ? (
                <ListInput
                  aria-label={t('params.defaultFor', { name: d.name })}
                  className={INPUT}
                  value={Array.isArray(d.default) ? d.default.map(String) : []}
                  placeholder={t('params.default')}
                  onChange={(list) => patch(d.name, { default: list.length ? list : undefined })}
                />
              ) : (
                <input
                  aria-label={t('params.defaultFor', { name: d.name })}
                  className={INPUT}
                  value={defaultText(d)}
                  placeholder={t('params.default')}
                  onChange={(e) => patch(d.name, { default: e.target.value === '' ? undefined : e.target.value })}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {defs.some((d) => isListType(d.type)) ? <p className="text-xs text-ink-500">{t('params.listHint')}</p> : null}
    </section>
  );
}

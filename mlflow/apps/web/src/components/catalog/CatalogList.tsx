/** The catalog's dataset list: words search over names, columns, tags and terms, facets, one row per dataset. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { catalogApi, CERTIFICATIONS, SENSITIVITY_CLASSES } from '@/api/catalog';
import type { Certification, CatalogFilters, FreshnessStatus, Matched, SearchItem, SensitivityClass, SortKey } from '@/api/catalog';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatNumber } from '@/i18n/format';
import { CertBadge, ErrorLine, FreshnessBadge, ScoreBadge, SensitivityBadge, inputCls } from './common';
import { useC, useDebounced } from './helpers';

const PAGE = 25;
const FRESHNESS: FreshnessStatus[] = ['fresh', 'stale', 'no_sla', 'unknown'];

function MatchLine({ items }: { items: Matched[] | undefined }) {
  const c = useC();
  if (!items?.length) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[12px] text-ink-600 dark:text-ink-300">
      {items.slice(0, 4).map((m, i) => (
        <li key={i}>
          <span className="text-ink-400">{c(`matched.${m.type}`)}: </span>
          <span className="font-medium">
            {m.type === 'column' ? m.name : m.type === 'tag' || m.type === 'term' ? m.name : m.label}
          </span>
          {m.type === 'column' && m.description ? <span className="text-ink-500"> — {m.description}</span> : null}
          {m.type === 'term' && m.column ? <span className="text-ink-500"> ({m.column})</span> : null}
        </li>
      ))}
    </ul>
  );
}

export function CatalogRow({ item, selected, onSelect }: { item: SearchItem; selected: boolean; onSelect: (id: string) => void }) {
  const c = useC();
  return (
    <li>
      <button
        type="button"
        onClick={() => onSelect(item.id)}
        aria-current={selected ? 'true' : undefined}
        className={`w-full rounded-lg border px-3 py-2.5 text-left transition-colors hover:bg-ink-50 dark:hover:bg-ink-800 ${
          selected ? 'border-accent-500 bg-accent-50/40 dark:bg-ink-800' : 'border-ink-200 dark:border-ink-700'
        }`}
      >
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{item.name}</span>
          <CertBadge value={item.certification} />
          <SensitivityBadge value={item.sensitivity} />
          <FreshnessBadge value={item.freshness} />
          <ScoreBadge score={item.quality_score} />
        </div>
        {item.description ? <p className="mt-0.5 line-clamp-2 text-[12.5px] text-ink-600 dark:text-ink-300">{item.description}</p> : null}
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-ink-500 dark:text-ink-400">
          <span>{item.owner ? c('list.owner', { name: item.owner.name }) : c('list.noOwner')}</span>
          <span>{c('list.columns', { documented: item.columns_documented, total: item.columns })}</span>
          <span>{c('list.views', { count: item.usage.views })}</span>
          {item.tags.map((t) => (
            <span key={t} className="rounded bg-ink-100 px-1.5 py-0.5 text-[11.5px] text-ink-700 dark:bg-ink-800 dark:text-ink-200">
              {t}
            </span>
          ))}
        </div>
        <MatchLine items={item.matched} />
      </button>
    </li>
  );
}

export function CatalogList({ wsId, selected, onSelect }: { wsId: string; selected: string | null; onSelect: (id: string) => void }) {
  const c = useC();
  const [q, setQ] = useState('');
  const [f, setF] = useState<Omit<CatalogFilters, 'q' | 'limit' | 'offset'>>({});
  const [sort, setSort] = useState<SortKey | 'relevance'>('relevance');
  const [page, setPage] = useState(0);
  const dq = useDebounced(q.trim());
  const searching = dq.length >= 2;
  const filters: CatalogFilters = {
    ...f,
    sort: searching ? sort : sort === 'relevance' ? 'name' : sort,
    q: dq,
    limit: PAGE,
    offset: page * PAGE,
  };
  const res = useQuery({
    queryKey: ['catalog', wsId, 'list', searching, filters],
    queryFn: () => (searching ? catalogApi.search(wsId, filters) : catalogApi.list(wsId, { ...filters, q: undefined })),
  });
  const data = res.data;
  const facets = data?.facets;
  const set = <K extends keyof typeof f>(key: K, value: (typeof f)[K] | '') => {
    setPage(0);
    setF((cur) => ({ ...cur, [key]: value === '' ? undefined : value }));
  };
  const any = (label: string) => ({ value: '', label });
  const count = (n: number | undefined) => (n ? ` (${formatNumber(n)})` : '');
  const filtered = Object.values(f).some(Boolean);

  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <div className="flex items-center gap-1.5">
          <label htmlFor="catalog-search" className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
            {c('list.searchLabel')}
          </label>
          <HelpTip id="catalog.search" />
        </div>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" aria-hidden />
          <input
            id="catalog-search"
            className={`${inputCls} pl-8`}
            value={q}
            placeholder={c('list.searchPlaceholder')}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(0);
            }}
          />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
        <FacetSelect
          label={c('filters.certification')}
          help="catalog.certification"
          value={f.certification ?? ''}
          onChange={(v) => set('certification', v as Certification | '')}
          options={[any(c('filters.any')), ...CERTIFICATIONS.map((x) => ({ value: x, label: `${c(`cert.${x}`)}${count(facets?.certification[x])}` }))]}
        />
        <FacetSelect
          label={c('filters.sensitivity')}
          help="catalog.sensitivity"
          value={f.sensitivity ?? ''}
          onChange={(v) => set('sensitivity', v as SensitivityClass | '')}
          options={[any(c('filters.any')), ...SENSITIVITY_CLASSES.map((x) => ({ value: x, label: `${c(`sens.${x}`)}${count(facets?.sensitivity[x])}` }))]}
        />
        <FacetSelect
          label={c('filters.freshness')}
          help="catalog.freshness"
          value={f.freshness ?? ''}
          onChange={(v) => set('freshness', v as FreshnessStatus | '')}
          options={[any(c('filters.any')), ...FRESHNESS.map((x) => ({ value: x, label: `${c(`fresh.${x}`)}${count(facets?.freshness[x])}` }))]}
        />
        <FacetSelect
          label={c('filters.tag')}
          help="catalog.tags"
          value={f.tag ?? ''}
          onChange={(v) => set('tag', v)}
          options={[any(c('filters.any')), ...Object.entries(facets?.tags ?? {}).map(([t, n]) => ({ value: t, label: `${t}${count(n)}` }))]}
        />
        <FacetSelect
          label={c('filters.owner')}
          help="catalog.owner"
          value={f.owner ?? ''}
          onChange={(v) => set('owner', v)}
          options={[any(c('filters.any')), ...(facets?.owners ?? []).map((o) => ({ value: o.id, label: `${o.name}${count(o.count)}` }))]}
        />
        <FacetSelect
          label={c('list.sort')}
          help="catalog.sort"
          value={sort}
          onChange={(v) => setSort(v as SortKey | 'relevance')}
          options={[
            ...(searching ? [{ value: 'relevance', label: c('sortOptions.relevance') }] : []),
            ...(['name', 'quality', 'views', 'updated'] as const).map((x) => ({ value: x, label: c(`sortOptions.${x}`) })),
          ]}
        />
      </div>
      {filtered ? (
        <Button
          variant="ghost"
          onClick={() => {
            setF({});
            setPage(0);
          }}
        >
          {c('filters.clear')}
        </Button>
      ) : null}

      <ErrorLine error={res.error} />
      {data?.terms?.length ? (
        <div className="rounded-lg border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-700">
          <span className="font-medium text-ink-800 dark:text-ink-100">{c('list.termsFound')}</span>{' '}
          {data.terms.map((t) => (
            <button
              key={t.id}
              type="button"
              title={t.definition}
              className="mr-2 text-accent-600 underline-offset-2 hover:underline dark:text-accent-400"
              onClick={() => set('term', f.term === t.id ? '' : t.id)}
            >
              {t.name}
            </button>
          ))}
        </div>
      ) : null}

      {res.isLoading ? <p className="text-[13px] text-ink-500">{c('list.loading')}</p> : null}
      {data && data.items.length === 0 ? (
        <EmptyState icon={Search} title={c(dq || filtered ? 'list.noMatchTitle' : 'list.emptyTitle')} description={c(dq || filtered ? 'list.noMatch' : 'list.empty')} />
      ) : null}
      {data && data.items.length > 0 ? (
        <>
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400" aria-live="polite">
            {c('list.total', { count: data.total })}
          </p>
          <ul className="space-y-2">
            {data.items.map((it) => (
              <CatalogRow key={it.id} item={it} selected={it.id === selected} onSelect={onSelect} />
            ))}
          </ul>
          {data.total > PAGE ? (
            <div className="flex items-center gap-2">
              <Button disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
                {c('list.prev')}
              </Button>
              <span className="text-[12.5px] text-ink-500">{c('list.page', { page: page + 1, pages: Math.ceil(data.total / PAGE) })}</span>
              <Button disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage((p) => p + 1)}>
                {c('list.next')}
              </Button>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function FacetSelect({
  label,
  help,
  value,
  onChange,
  options,
}: {
  label: string;
  help: HelpId;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  const id = `facet-${help.split('.')[1]}`;
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5">
        <label htmlFor={id} className="text-[12px] font-medium text-ink-700 dark:text-ink-200">
          {label}
        </label>
        <HelpTip id={help} />
      </div>
      <Select id={id} value={value} onChange={onChange} options={options} />
    </div>
  );
}

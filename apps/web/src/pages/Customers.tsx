/**
 * /workspaces/:wsId/customers — "My customers": RFM segments, ABC, cohorts and an
 * overdue list from an orders table, plus one click to build churn / value pipelines.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Loader2, Sparkles, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  customersApi,
  dataSourcesApi,
  type CustomerAnalysis,
  type CustomerBuildResult,
  type CustomerChurnMode,
  type CustomerMapping,
  type CustomerRole,
} from '@/api/endpoints';
import { saveBlob } from '@/api/downloads';
import { Abc, Cohorts, Overview, Segments, ValueWarnings, Watch } from '@/components/CustomerResults';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Select } from '@/components/ui/Select';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatInteger } from '@/i18n/format';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type TabId = 'overview' | 'segments' | 'abc' | 'cohorts' | 'watch';
const ROLES: CustomerRole[] = ['customer', 'date', 'amount', 'order_id', 'product', 'channel'];
/** Columns that make revenue net and identity robust (guest e-mail, cancelled, refunds ...). */
const NET_ROLES: CustomerRole[] = ['email', 'status', 'test', 'refund', 'tax', 'shipping', 'cost', 'currency'];
const REQUIRED: CustomerRole[] = ['customer', 'date', 'amount'];
/** Spreadsheet and Parquet uploads are not read as orders (import them as CSV). */
const NOT_ORDERS = new Set(['excel_upload', 'parquet_upload']);
type ExportKind = 'segments' | 'watch_list';
/** Control group suggested for retention lists (same as the server's RETENTION_CONTROL_PCT). */
const RETENTION_CONTROL_PCT = 10;
const TABS: TabId[] = ['overview', 'segments', 'abc', 'cohorts', 'watch'];

/**
 * A link can open the page on a table (`?source=`), with some columns already
 * named (`?customer=&date=&amount=&product=`) and a tab (`?tab=watch`); the
 * table is then analysed once, as if "Analyse" had been pressed.
 */
function linkedStart(params: URLSearchParams) {
  const mapping: CustomerMapping = {};
  for (const role of ['customer', 'date', 'amount', 'product'] as const) {
    const col = params.get(role);
    if (col) mapping[role] = col;
  }
  const tab = params.get('tab') as TabId | null;
  return {
    source: params.get('source') ?? '',
    mapping: Object.keys(mapping).length > 0 ? mapping : undefined,
    tab: tab && TABS.includes(tab) ? tab : null,
  };
}

export function Customers() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t, i18n } = useTranslation('data');
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const lang: 'en' | 'es' = i18n.language?.startsWith('es') ? 'es' : 'en';
  const [params] = useSearchParams();
  const [linked] = useState(() => linkedStart(params));
  const autoRan = useRef(false);
  const openTab = useRef<TabId | null>(null);

  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const files = useMemo(
    () => (sources.data ?? []).filter((d) => !NOT_ORDERS.has(d.kind)),
    [sources.data],
  );

  const [sourceId, setSourceId] = useState(linked.source);
  const [mapping, setMapping] = useState<CustomerMapping>({});
  const [result, setResult] = useState<CustomerAnalysis | null>(null);
  const [tab, setTab] = useState<TabId>('overview');
  // Empty: the window is derived from the orders (how long returning customers take).
  const [churnDays, setChurnDays] = useState('');
  const [churnMode, setChurnMode] = useState<CustomerChurnMode>('rhythm');
  const [valueDays, setValueDays] = useState('365');
  // One control group per list kind. The overdue list is a retention list, so it starts at
  // the same suggested share as churn models' lists (10 %); 0 is allowed.
  const [control, setControl] = useState<Record<ExportKind, string>>({
    segments: '0',
    watch_list: String(RETENTION_CONTROL_PCT),
  });
  const [built, setBuilt] = useState<CustomerBuildResult | null>(null);
  // Uploaded files of shops whose prices include VAT (store connections give net sales).
  const [taxIncluded, setTaxIncluded] = useState(false);
  const [vatRate, setVatRate] = useState('');
  const isUpload = files.find((d) => d.id === sourceId)?.kind === 'csv_upload';

  const days = () => ({
    churn_days: churnDays.trim() ? Number(churnDays) || null : null,
    churn_mode: churnMode,
    value_days: Number(valueDays) || 365,
    ...(isUpload && taxIncluded
      ? { prices_include_tax: true, vat_rate: Number(vatRate.replace(',', '.')) || null }
      : {}),
  });

  const analyse = useMutation({
    mutationFn: (m: CustomerMapping | undefined) =>
      customersApi.analyze(sourceId, { mapping: m, ...days() }),
    onSuccess: (r) => {
      setResult(r);
      setMapping(r.mapping);
      setBuilt(null);
      setTab(openTab.current ?? 'overview');
      openTab.current = null;
    },
  });

  // Opened from a link on a table of this workspace: analyse it once.
  const linkedReady = !!linked.source && files.some((d) => d.id === linked.source);
  const { mutate: analyseNow } = analyse;
  useEffect(() => {
    if (autoRan.current || !linkedReady) return;
    autoRan.current = true;
    openTab.current = linked.tab;
    analyseNow(linked.mapping);
  }, [linkedReady, linked, analyseNow]);

  const example = useMutation({
    mutationFn: () => customersApi.example(wsId),
    onSuccess: (ds) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      setSourceId(ds.id);
      setResult(null);
    },
  });

  const build = useMutation({
    mutationFn: () => customersApi.build(sourceId, { mapping, lang, ...days() }),
    onSuccess: (r) => {
      setBuilt(r);
      void qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
    },
  });

  const download = useMutation({
    mutationFn: async (kind: ExportKind) => {
      const blob = await customersApi.exportCsv(sourceId, {
        mapping,
        ...days(),
        kind,
        control_percent: Number(control[kind]) || 0,
      });
      saveBlob(blob, kind === 'segments' ? 'customers-segments.csv' : 'customers-watch-list.csv');
    },
  });

  const blocked = result?.findings.some((f) => f.severity === 'blocker') ?? false;
  const columnOptions = useMemo(
    () => (result?.columns ?? []).map((c) => ({ value: c, label: c })),
    [result],
  );
  const studio = (projectId: string, specId: string) =>
    `/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${specId}`;

  const err = analyse.error ?? example.error ?? build.error ?? download.error;
  const roleSelect = (role: CustomerRole) => (
    <HelpLabel key={role} help="data.cusColumnRole" label={<span className="mb-1 block">{t(`customers.map.${role}`)}</span>} className="block text-[13px] text-ink-700 dark:text-ink-200">
      <Select
        aria-label={t(`customers.map.${role}`)}
        value={mapping[role] ?? ''}
        onChange={(v) => setMapping({ ...mapping, [role]: v || null })}
        options={[
          ...(REQUIRED.includes(role) ? [] : [{ value: '', label: t('customers.map.unused') }]),
          ...columnOptions,
        ]}
      />
    </HelpLabel>
  );
  const controlPicker = (kind: ExportKind) => (
    <HelpLabel help="data.customersControlGroup" label={t('customers.control.label')} className="flex items-center gap-2 text-[12px] text-ink-600 dark:text-ink-300">
      
      <Select
        aria-label={t('customers.control.label')}
        value={control[kind]}
        onChange={(v) => setControl((c) => ({ ...c, [kind]: v }))}
        options={['0', '10', '20'].map((v) => ({
          value: v,
          label: v === '0' ? t('customers.control.none') : t('customers.control.share', { pct: v }),
        }))}
      />
    </HelpLabel>
  );
  const churnWin = result?.churn_window;

  return (
    <div className="space-y-4">
      <PageHeader title={t('customers.title')} meta={<span>{t('customers.subtitle')}</span>} />

      <Card header={t('customers.pick.title')}>
        <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.pick.hint')}</p>
        {files.length === 0 && sources.data ? (
          <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.pick.none')}</p>
        ) : null}
        <div className="flex flex-wrap items-end gap-3">
          <HelpLabel help="data.dataSource" label={<span className="mb-1 block">{t('customers.pick.label')}</span>} className="block min-w-[220px] flex-1 text-[13px] text-ink-700 dark:text-ink-200">
            <Select
              aria-label={t('customers.pick.label')}
              value={sourceId}
              onChange={(v) => {
                setSourceId(v);
                setResult(null);
                setBuilt(null);
              }}
              options={[
                { value: '', label: t('customers.pick.placeholder') },
                ...files.map((d) => ({ value: d.id, label: d.name })),
              ]}
            />
          </HelpLabel>
          <Button
            variant="primary"
            icon={analyse.isPending ? Loader2 : Users}
            disabled={!sourceId || analyse.isPending}
            onClick={() => analyse.mutate(undefined)}
          >
            {analyse.isPending ? t('customers.pick.busy') : t('customers.pick.analyse')}
          </Button>
          {canWrite ? (
            <Button
              icon={example.isPending ? Loader2 : Sparkles}
              disabled={example.isPending}
              onClick={() => example.mutate()}
            >
              {example.isPending ? t('customers.pick.exampleBusy') : t('customers.pick.example')}
            </Button>
          ) : null}
        </div>
        {err ? <ErrorBanner error={err} className="mt-3" /> : null}
      </Card>

      {result ? (
        <>
          <Card header={t('customers.map.title')}>
            <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.map.hint')}</p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{ROLES.map(roleSelect)}</div>
            <AdvancedSection formId="customers-net" title={t('customers.map.more')}>
              <p className="mb-3 text-[12px] text-ink-500 dark:text-ink-400">
                <WithHelp id="data.customersNetRevenue">{t('customers.map.moreHint')}</WithHelp>
              </p>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{NET_ROLES.map(roleSelect)}</div>
              {isUpload ? (
                <div className="mt-3 flex flex-wrap items-end gap-3">
                  <div className="flex items-center gap-2 text-[13px] text-ink-700 dark:text-ink-200">
                    <Checkbox
                      checked={taxIncluded}
                      onChange={setTaxIncluded}
                      aria-label={t('customers.map.taxIncluded')}
                    />
                    <WithHelp id="data.customersPricesIncludeTax">{t('customers.map.taxIncluded')}</WithHelp>
                  </div>
                  {taxIncluded ? (
                    <HelpLabel help="data.cusVatRate" label={t('customers.map.vatRate')} className="block text-[13px] text-ink-700 dark:text-ink-200">
                      
                      <input
                        className="input mt-1 w-28"
                        inputMode="decimal"
                        placeholder="21"
                        value={vatRate}
                        onChange={(e) => setVatRate(e.target.value)}
                      />
                    </HelpLabel>
                  ) : null}
                  {taxIncluded ? (
                    <span className="block w-full text-[12px] text-ink-500 dark:text-ink-400">
                      {t('customers.map.taxIncludedHint')}
                    </span>
                  ) : null}
                </div>
              ) : null}
            </AdvancedSection>
            <div className="mt-3">
              <Button disabled={analyse.isPending} onClick={() => analyse.mutate(mapping)}>
                {t('customers.pick.analyse')}
              </Button>
            </div>
          </Card>

          <Tabs
            aria-label={t('customers.tabs.label')}
            value={tab}
            onChange={setTab}
            tabs={[
              { value: 'overview', label: t('customers.tabs.overview') },
              { value: 'segments', label: t('customers.tabs.segments') },
              { value: 'abc', label: t('customers.tabs.abc') },
              { value: 'cohorts', label: t('customers.tabs.cohorts') },
              { value: 'watch', label: t('customers.tabs.watch'), badge: formatInteger(result.watch_total) },
            ]}
          >
            {tab === 'overview' ? <Overview data={result} /> : null}
            {tab === 'segments' ? (
              <Segments data={result} onDownload={() => download.mutate('segments')} control={controlPicker('segments')} />
            ) : null}
            {tab === 'abc' ? <Abc data={result} /> : null}
            {tab === 'cohorts' ? <Cohorts data={result} /> : null}
            {tab === 'watch' ? (
              <Watch data={result} onDownload={() => download.mutate('watch_list')} control={controlPicker('watch_list')} />
            ) : null}
          </Tabs>

          <Card header={t('customers.build.title')}>
            <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.build.intro')}</p>
            <AdvancedSection formId="customers-build" title={t('customers.build.advanced')}>
              <div className="grid gap-3 sm:grid-cols-2">
                <HelpLabel help="data.customersRhythm" label={t('customers.build.churnMode')} className="block text-[13px] text-ink-700 dark:text-ink-200">
                  
                  <Select
                    aria-label={t('customers.build.churnMode')}
                    value={churnMode}
                    onChange={(v) => setChurnMode(v as CustomerChurnMode)}
                    options={[
                      { value: 'rhythm', label: t('customers.build.modeRhythm') },
                      { value: 'fixed', label: t('customers.build.modeFixed') },
                    ]}
                  />
                </HelpLabel>
                <HelpLabel help="data.customersChurnWindow" label={t('customers.build.churnDays')} className="block text-[13px] text-ink-700 dark:text-ink-200">
                  
                  <input
                    className="input mt-1 w-full"
                    inputMode="numeric"
                    placeholder={churnWin ? String(churnWin.suggested ?? churnWin.days) : t('customers.build.auto')}
                    value={churnDays}
                    onChange={(e) => setChurnDays(e.target.value)}
                  />
                  {churnWin ? (
                    <span className="mt-1 block text-[12px] text-ink-500 dark:text-ink-400">
                      {churnWin.suggested
                        ? t('customers.build.windowDerived', { days: churnWin.suggested })
                        : t('customers.build.windowDefault', { days: 90 })}
                    </span>
                  ) : null}
                </HelpLabel>
                <HelpLabel help="data.customersValueWindow" label={t('customers.build.valueDays')} className="block text-[13px] text-ink-700 dark:text-ink-200">
                  
                  <input
                    className="input mt-1 w-full"
                    inputMode="numeric"
                    value={valueDays}
                    onChange={(e) => setValueDays(e.target.value)}
                  />
                </HelpLabel>
              </div>
            </AdvancedSection>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                icon={build.isPending ? Loader2 : Sparkles}
                disabled={!canWrite || blocked || build.isPending}
                onClick={() => build.mutate()}
              >
                {build.isPending ? t('customers.build.busy') : t('customers.build.button')}
              </Button>
              {!canWrite ? (
                <span className="text-[12px] text-ink-500">{t('customers.build.readOnly')}</span>
              ) : null}
            </div>
            {built ? (
              <div className="mt-4 space-y-2 text-[13px] text-ink-700 dark:text-ink-200" role="status">
                <p className="font-medium">
                  {t('customers.build.done', {
                    cutoff: built.cutoff,
                    rows: formatInteger(built.training_rows),
                    rate: Math.round(built.churn_rate * 100),
                    cuts: built.cutoffs?.length ?? 1,
                  })}{' '}
                  <HelpTip id="data.customersCutoff" />
                </p>
                <ValueWarnings warnings={built.value_warnings} />
                {built.inactive_not_scored ? (
                  <p>{t('customers.build.inactive', { count: built.inactive_not_scored })}</p>
                ) : null}
                <p>
                  {built.auto_refresh
                    ? t('customers.build.autoRefresh', { date: built.data_until ?? built.cutoff })
                    : t('customers.build.fixedCopy', { date: built.data_until ?? built.cutoff })}
                </p>
                <ul className="list-disc space-y-1 pl-5">
                  <li>
                    <Link className="text-accent-600 hover:underline dark:text-accent-400" to={studio(built.project_id, built.churn_pipeline_spec_id)}>
                      {t('customers.build.openChurn')}
                    </Link>
                  </li>
                  <li>
                    <Link className="text-accent-600 hover:underline dark:text-accent-400" to={studio(built.project_id, built.value_pipeline_spec_id)}>
                      {t('customers.build.openValue')}
                    </Link>
                  </li>
                  <li>
                    <Link className="text-accent-600 hover:underline dark:text-accent-400" to={`/workspaces/${wsId}/datasets/${built.scoring_data_source_id}`}>
                      {t('customers.build.scoring')}
                    </Link>
                  </li>
                </ul>
                <p className="text-ink-500 dark:text-ink-400">{t('customers.build.note')}</p>
              </div>
            ) : null}
          </Card>
        </>
      ) : null}
    </div>
  );
}

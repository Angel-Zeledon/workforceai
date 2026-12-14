/**
 * /workspaces/:wsId/science: tools for statistics, math, units, chemistry, signals, fitting and
 * lab data. The Tools tab is generated from the server catalog (`/science/catalog`), so a new tool
 * needs no UI change. History, Sweeps and Reports are tabs (`?tab=`); `?area=` and `?tool=` pick a tool.
 */
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams, useSearchParams } from 'react-router-dom';
import { scienceApi, type ScienceRun } from '@/api/science';
import { HistoryTab } from '@/components/science/HistoryTab';
import { formFromParams, type FormValues } from '@/components/science/formState';
import { ReportsTab } from '@/components/science/ReportsTab';
import type { SweepSeed } from '@/components/science/SweepForm';
import { SweepsTab } from '@/components/science/SweepsTab';
import { ToolsTab } from '@/components/science/ToolsTab';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useUrlTab } from '@/nav/useUrlTab';

type TabId = 'tools' | 'history' | 'sweeps' | 'reports';

export function Science() {
  const { t } = useTranslation('science');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [search, setSearch] = useSearchParams();
  const [forms, setForms] = useState<Record<string, FormValues>>({});
  const [run, setRun] = useState<ScienceRun | null>(null);
  const [seed, setSeed] = useState<SweepSeed | null>(null);
  const [sweepId, setSweepId] = useState('');
  const [reportId, setReportId] = useState('');

  const catalog = useQuery({ queryKey: ['science-catalog'], queryFn: scienceApi.catalog, staleTime: 5 * 60_000 });
  const limits = useQuery({ queryKey: ['science-limits', wsId], queryFn: () => scienceApi.limits(wsId), enabled: !!wsId });

  const tab = useUrlTab<TabId>({
    'aria-label': t('tabs.label'),
    tabs: [
      { value: 'tools', label: t('tabs.tools') },
      { value: 'history', label: t('tabs.history') },
      { value: 'sweeps', label: t('tabs.sweeps') },
      { value: 'reports', label: t('tabs.reports') },
    ],
  });

  const tools = catalog.data?.tools ?? [];
  const areas = catalog.data?.areas ?? [];
  const toolId = search.get('tool') ?? '';
  const areaId = search.get('area') ?? tools.find((x) => x.id === toolId)?.area ?? areas[0]?.id ?? '';

  const select = (area: string, tool: string) =>
    setSearch(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set('area', area);
        if (tool) next.set('tool', tool);
        else next.delete('tool');
        return next;
      },
      { replace: true },
    );

  const openRun = (r: ScienceRun) => {
    const tool = tools.find((x) => x.id === r.tool);
    if (tool) setForms((f) => ({ ...f, [tool.id]: formFromParams(tool, r.params) }));
    setRun(r);
    select(r.area, r.tool);
    tab.setValue('tools');
  };
  const sweepThis = (tool: string, params: Record<string, unknown>) => {
    setSeed({ tool, params, metrics: run && run.tool === tool ? Object.keys(run.result.metrics ?? {}) : [] });
    tab.setValue('sweeps');
  };

  const lim = limits.data;
  const caps: string[] = [];
  if (lim) {
    if (lim.seconds != null) caps.push(t('caps.seconds', { n: lim.seconds }));
    if (lim.sweep_points != null) caps.push(t('caps.sweepPoints', { n: lim.sweep_points }));
    if (lim.saved_reports != null) caps.push(t('caps.reports', { used: lim.saved_reports_used, n: lim.saved_reports }));
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('title')}
        meta={
          <span className="inline-flex items-center gap-1">
            <WithHelp id="science.what">{t('subtitle')}</WithHelp>
            <HelpTip id="science.tabs" />
          </span>
        }
        tabs={<Tabs {...tab.tabsProps} />}
      />
      {caps.length ? (
        <p className="flex flex-wrap items-center gap-2 text-xs text-ink-500 dark:text-ink-400" data-testid="science-caps">
          <span className="font-semibold">{t('caps.label')}</span>
          {caps.map((c) => (
            <span key={c} className="pill">
              {c}
            </span>
          ))}
          <HelpTip id="science.caps" />
        </p>
      ) : null}

      <div {...tab.panelProps}>
        {catalog.isError ? (
          <RetryErrorCard error={catalog.error} onRetry={() => void catalog.refetch()} />
        ) : !catalog.data ? (
          <p className="text-sm text-ink-500 dark:text-ink-400" role="status">
            {t('loading')}
          </p>
        ) : tab.value === 'tools' ? (
          <ToolsTab
            wsId={wsId}
            catalog={catalog.data}
            limits={lim}
            canWrite={canWrite}
            areaId={areaId}
            toolId={toolId}
            onSelect={select}
            forms={forms}
            setForm={(id, v) => setForms((f) => ({ ...f, [id]: v }))}
            run={run}
            setRun={setRun}
            onSweep={sweepThis}
          />
        ) : tab.value === 'history' ? (
          <HistoryTab wsId={wsId} catalog={catalog.data} canWrite={canWrite} onOpen={openRun} />
        ) : tab.value === 'sweeps' ? (
          <SweepsTab wsId={wsId} catalog={catalog.data} limits={lim} canWrite={canWrite} seed={seed} selected={sweepId} onSelect={setSweepId} />
        ) : (
          <ReportsTab wsId={wsId} catalog={catalog.data} limits={lim} canWrite={canWrite} selected={reportId} onSelect={setReportId} />
        )}
      </div>
    </div>
  );
}

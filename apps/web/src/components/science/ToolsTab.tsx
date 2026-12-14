/** Tools tab: area rail, tool list and the generated panel of the selected tool. */
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { FlaskConical, Play, Wand2 } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import type { ScienceCatalog, ScienceLimits, ScienceRun, ScienceTool } from '@/api/science';
import { scienceApi } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { CatalogHelp } from './CatalogHelp';
import { formFromParams, initialForm, paramsFromForm, type FieldError, type FormValues } from './formState';
import { langOf, loc } from './localized';
import { ParamForm } from './ParamForm';
import { ResultView } from './ResultView';
import { RunActions } from './RunActions';

export interface ToolsTabProps {
  wsId: string;
  catalog: ScienceCatalog;
  limits: ScienceLimits | undefined;
  canWrite: boolean;
  areaId: string;
  toolId: string;
  onSelect: (area: string, tool: string) => void;
  forms: Record<string, FormValues>;
  setForm: (toolId: string, values: FormValues) => void;
  run: ScienceRun | null;
  setRun: (r: ScienceRun | null) => void;
  onSweep: (tool: string, params: Record<string, unknown>) => void;
}

function Elapsed({ running }: { running: boolean }) {
  const { t } = useTranslation('science');
  const [ms, setMs] = useState(0);
  const start = useRef(0);
  useEffect(() => {
    if (!running) return;
    start.current = Date.now();
    setMs(0);
    const id = setInterval(() => setMs(Date.now() - start.current), 250);
    return () => clearInterval(id);
  }, [running]);
  if (!running) return null;
  return (
    <span role="status" className="text-sm tabular-nums text-ink-600 dark:text-ink-300">
      {t('tool.running', { seconds: (ms / 1000).toFixed(1) })}
    </span>
  );
}

function ToolPanel({ wsId, tool, catalog, limits, canWrite, forms, setForm, run, setRun, onSweep }: ToolsTabProps & { tool: ScienceTool }) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const qc = useQueryClient();
  const values = forms[tool.id] ?? initialForm(tool);
  const [errors, setErrors] = useState<Record<string, FieldError>>({});
  const exec = useMutation({
    mutationFn: (params: Record<string, unknown>) => scienceApi.run(wsId, { tool: tool.id, params }),
    onSuccess: (r) => {
      setRun(r);
      void qc.invalidateQueries({ queryKey: ['science-runs', wsId] });
    },
  });
  useEffect(() => {
    setErrors({});
    exec.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tool.id]);

  const missing = (tool.dependencies ?? []).filter((d) => catalog.optional[d] === false);
  const shown = run && run.tool === tool.id ? run : null;
  const secondsCap = limits?.seconds ?? null;

  const submit = () => {
    const { params, errors: errs } = paramsFromForm(tool, values);
    setErrors(errs);
    if (Object.keys(errs).length === 0) exec.mutate(params);
  };

  return (
    <div className="space-y-5">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">{loc(tool.title, lang)}</h2>
          <CatalogHelp term={loc(tool.title, lang)} help={tool.summary} />
          {tool.heavy ? <span className="pill">{t('tool.heavy')}</span> : null}
        </div>
        <p className="mt-0.5 text-sm text-ink-600 dark:text-ink-300">{loc(tool.summary, lang)}</p>
        {missing.length ? (
          <p role="note" className="mt-2 rounded-lg bg-amber-50 p-2 text-xs text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">
            {t('tool.missingDeps', { names: missing.join(', ') })}
          </p>
        ) : null}
      </div>

      <form
        className="card space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canWrite && !exec.isPending) submit();
        }}
      >
        <ParamForm wsId={wsId} tool={tool} values={values} errors={errors} disabled={!canWrite} onChange={(v) => setForm(tool.id, v)} />
        <div className="flex flex-wrap items-center gap-3">
          {canWrite ? (
            <>
              <Button type="submit" variant="primary" icon={Play} disabled={exec.isPending}>
                {t('tool.run')}
              </Button>
              <Button
                icon={Wand2}
                disabled={exec.isPending}
                onClick={() => {
                  setForm(tool.id, formFromParams(tool, tool.example));
                  setErrors({});
                }}
              >
                {t('tool.fillExample')}
              </Button>
              <Elapsed running={exec.isPending} />
              {secondsCap != null ? <span className="text-xs text-ink-500 dark:text-ink-400">{t('tool.secondsCap', { seconds: secondsCap })}</span> : null}
            </>
          ) : (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('tool.viewOnly')}</p>
          )}
        </div>
        {exec.isError ? (
          <p role="alert" className="text-sm text-danger-600 dark:text-danger-400" data-testid="run-error">
            {errorMessage(exec.error)}
          </p>
        ) : null}
        {Object.keys(errors).length ? (
          <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
            {t('tool.fixFields')}
          </p>
        ) : null}
      </form>

      {shown ? (
        <section className="card space-y-4" aria-label={t('tool.result')}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-base font-semibold">{t('tool.result')}</h3>
            <span className="text-xs text-ink-500 dark:text-ink-400">{t('tool.took', { ms: shown.duration_ms })}</span>
          </div>
          <ResultView result={shown.result} />
          <RunActions wsId={wsId} run={shown} canWrite={canWrite} onSweep={() => onSweep(tool.id, shown.params)} />
        </section>
      ) : null}
    </div>
  );
}

export function ToolsTab(props: ToolsTabProps) {
  const { catalog, areaId, toolId, onSelect } = props;
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const area = catalog.areas.find((a) => a.id === areaId) ?? catalog.areas[0];
  const tools = useMemo(() => catalog.tools.filter((x) => x.area === area?.id), [catalog.tools, area?.id]);
  const tool = catalog.tools.find((x) => x.id === toolId && x.area === area?.id);

  if (catalog.areas.length === 0) {
    return <EmptyState icon={FlaskConical} title={t('empty.catalogTitle')} description={t('empty.catalogBody')} />;
  }
  return (
    <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <nav aria-label={t('rail.label')} className="space-y-1" data-testid="science-rail">
        {catalog.areas.map((a) => {
          const active = a.id === area?.id;
          return (
            <div key={a.id}>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-current={active ? 'true' : undefined}
                  onClick={() => onSelect(a.id, '')}
                  className={`flex-1 rounded-lg px-3 py-1.5 text-left text-sm font-medium ${active ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/10 dark:text-accent-300' : 'hover:bg-ink-100 dark:hover:bg-ink-800'}`}
                >
                  {loc(a.title, lang)}
                </button>
                <CatalogHelp term={loc(a.title, lang)} help={a.help} />
              </div>
              {active ? (
                <ul className="mb-2 ml-3 mt-1 space-y-0.5 border-l border-ink-200 pl-2 dark:border-ink-700">
                  {tools.map((x) => (
                    <li key={x.id}>
                      <button
                        type="button"
                        aria-current={x.id === tool?.id ? 'true' : undefined}
                        onClick={() => onSelect(a.id, x.id)}
                        title={loc(x.summary, lang)}
                        className={`w-full rounded-md px-2 py-1 text-left text-[13px] ${x.id === tool?.id ? 'bg-ink-100 font-semibold dark:bg-ink-800' : 'text-ink-600 hover:bg-ink-50 dark:text-ink-300 dark:hover:bg-ink-800/60'}`}
                      >
                        {loc(x.title, lang)}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          );
        })}
      </nav>
      <div className="min-w-0">
        {tool ? (
          <ToolPanel {...props} tool={tool} />
        ) : (
          <div className="space-y-3">
            <h2 className="text-lg font-semibold">{loc(area?.title, lang)}</h2>
            <p className="text-sm text-ink-600 dark:text-ink-300">{loc(area?.help, lang)}</p>
            <ul className="grid gap-2 sm:grid-cols-2" data-testid="tool-cards">
              {tools.map((x) => (
                <li key={x.id}>
                  <button type="button" onClick={() => onSelect(area!.id, x.id)} className="card w-full text-left hover:border-accent-500">
                    <span className="block text-sm font-semibold">{loc(x.title, lang)}</span>
                    <span className="mt-0.5 block text-xs text-ink-600 dark:text-ink-300">{loc(x.summary, lang)}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="text-xs text-ink-500 dark:text-ink-400">{t('rail.pickTool')}</p>
          </div>
        )}
      </div>
    </div>
  );
}

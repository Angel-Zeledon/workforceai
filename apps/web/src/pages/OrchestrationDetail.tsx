/**
 * /workspaces/:wsId/orchestration/:pipelineId — visual DAG editor, YAML,
 * runs, triggers, versions and export of one pipeline.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { LineageToggle } from '@/components/lineage/LineageToggle';
import { orchestrationApi } from '@/api/endpoints';
import { errorMessage, localizeCode } from '@/api/errors';
import type { PipelineDefinition, PipelineStep, ValidationIssue } from '@/api/orchestrationTypes';
import { DagCanvas } from '@/components/orchestration/DagCanvas';
import { ExportPanel } from '@/components/orchestration/ExportPanel';
import { RunView } from '@/components/orchestration/RunView';
import { RunsTable } from '@/components/orchestration/RunsTable';
import { StepForm } from '@/components/orchestration/StepForm';
import { TriggersPanel } from '@/components/orchestration/TriggersPanel';
import {
  addStep,
  connect,
  disconnect,
  emptySpec,
  parseParam,
  removeStep,
  updateStep,
  validateLocal,
} from '@/components/orchestration/graph';
import { FALLBACK_STEP_TYPES } from '@/components/orchestration/starter';
import { usePt } from '@/components/orchestration/usePt';
import { BackfillDialog } from '@/components/transforms/BackfillDialog';
import { useTranslation } from 'react-i18next';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

type Tab = 'editor' | 'yaml' | 'runs' | 'triggers' | 'versions' | 'export';

function issueText(i: ValidationIssue): string {
  return localizeCode(i.code, i.params ?? {}, i.message ?? i.code) ?? i.code;
}

export function OrchestrationDetail() {
  const { ask, dialog } = useConfirmAction();
  const { wsId, pipelineId } = useParams<{ wsId: string; pipelineId: string }>();
  const ws = wsId ?? '';
  const id = pipelineId ?? '';
  const { t } = usePt();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const access = useWorkspaceAccess(ws);
  const [tab, setTab] = useState<Tab>(search.get('run') ? 'runs' : 'editor');
  const [spec, setSpec] = useState<PipelineDefinition>(emptySpec());
  const [saved, setSaved] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [serverIssues, setServerIssues] = useState<ValidationIssue[]>([]);
  const [notice, setNotice] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [note, setNote] = useState('');
  const [yamlText, setYamlText] = useState('');
  const [yamlIssues, setYamlIssues] = useState<ValidationIssue[]>([]);
  const [newType, setNewType] = useState('');
  const [runParams, setRunParams] = useState<Record<string, string>>({});
  const [showRun, setShowRun] = useState(false);
  const [showBackfill, setShowBackfill] = useState(false);
  const { t: tTransforms } = useTranslation('transforms');
  const loaded = useRef(false);

  const pipeline = useQuery({ queryKey: ['orch-pipeline', id], queryFn: () => orchestrationApi.get(id) });
  const current = pipeline.data;
  const versionQ = useQuery({
    queryKey: ['orch-version', id, current?.current_version],
    queryFn: () => orchestrationApi.version(id, current!.current_version),
    enabled: !!current && !current.spec,
  });
  const types = useQuery({ queryKey: ['orch-step-types', ws], queryFn: () => orchestrationApi.stepTypes(ws), retry: false });
  const limits = useQuery({ queryKey: ['orch-limits', ws], queryFn: () => orchestrationApi.limits(ws), retry: false });
  const stepTypes = types.data?.items ?? FALLBACK_STEP_TYPES.map((type) => ({ type }));
  const knownTypes = stepTypes.map((s) => s.type);

  useEffect(() => {
    const src = current?.spec ?? versionQ.data?.spec;
    if (src && !loaded.current) {
      loaded.current = true;
      setSpec(src);
      setSaved(JSON.stringify(src));
      setNewType(src.steps.length ? '' : 'data_load');
    }
  }, [current, versionQ.data]);

  const dirty = JSON.stringify(spec) !== saved;
  const local = useMemo(
    () => validateLocal(spec, { knownTypes, maxSteps: limits.data?.steps_per_pipeline.cap ?? null }),
    // knownTypes is derived from the query result; its identity changes only with it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [spec, types.data, limits.data],
  );
  const issues = [...local, ...serverIssues.filter((s) => !local.some((l) => l.code === s.code && l.step_id === s.step_id))];

  // Server validation, debounced: the authority on types and expressions.
  const validate = useMutation({
    mutationFn: (s: PipelineDefinition) => orchestrationApi.validate({ spec: s }),
    onSuccess: (r) => setServerIssues(r.errors ?? []),
    onError: () => setServerIssues([]),
  });
  const validateRef = useRef(validate.mutate);
  validateRef.current = validate.mutate;
  useEffect(() => {
    if (!loaded.current || spec.steps.length === 0) return;
    const h = setTimeout(() => validateRef.current(spec), 500);
    return () => clearTimeout(h);
  }, [spec]);

  const save = useMutation({
    mutationFn: () => orchestrationApi.saveVersion(id, { spec, note: note.trim() || undefined, source: 'ui' }),
    onSuccess: (v) => {
      setSaved(JSON.stringify(spec));
      setNote('');
      setNotice({ tone: 'ok', text: t('pipelines.saved', { version: v.version }) });
      void qc.invalidateQueries({ queryKey: ['orch-pipeline', id] });
      void qc.invalidateQueries({ queryKey: ['orch-versions', id] });
    },
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });
  const run = useMutation({
    mutationFn: () => {
      const params: Record<string, unknown> = {};
      for (const [k, def] of Object.entries(spec.params ?? {})) {
        const v = parseParam(runParams[k] ?? (def.default === undefined ? '' : String(def.default)), def.type);
        if (v !== undefined) params[k] = v;
      }
      return orchestrationApi.run(id, { params });
    },
    onSuccess: (r) => {
      setShowRun(false);
      void qc.invalidateQueries({ queryKey: ['orch-runs'] });
      setSearch({ run: r.id });
      setTab('runs');
    },
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });
  const remove = useMutation({
    mutationFn: () => orchestrationApi.remove(id),
    onSuccess: () => nav(`/workspaces/${ws}/orchestration`),
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });
  const clearCache = useMutation({
    mutationFn: () => orchestrationApi.clearCache(id),
    onSuccess: (r) => setNotice({ tone: 'ok', text: t('pipelines.cacheCleared', { count: r.cleared }) }),
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });
  const checkYaml = useMutation({
    mutationFn: () => orchestrationApi.validate({ yaml: yamlText }),
    onSuccess: (r) => {
      setYamlIssues(r.errors ?? []);
      if (r.valid && r.spec) {
        setSpec(r.spec);
        if (r.yaml) setYamlText(r.yaml);
        setNotice({ tone: 'ok', text: t('pipelines.yaml.applied') });
      }
    },
    onError: (e) => setYamlIssues([{ code: 'pipeline_yaml_invalid', message: errorMessage(e) }]),
  });
  const toYaml = useMutation({
    mutationFn: (s: PipelineDefinition) => orchestrationApi.validate({ spec: s }),
    onSuccess: (r) => setYamlText(r.yaml ?? ''),
  });
  const versions = useQuery({
    queryKey: ['orch-versions', id],
    queryFn: () => orchestrationApi.versions(id),
    enabled: tab === 'versions',
  });

  const changeTab = (next: Tab) => {
    if (next === 'yaml') {
      setYamlIssues([]);
      toYaml.mutate(spec);
    }
    setTab(next);
  };

  const canWrite = access.canWrite;
  const step: PipelineStep | undefined = spec.steps.find((s) => s.id === selected);
  const edit = (patch: Partial<PipelineStep>) => {
    if (!selected) return;
    setSpec((s) => updateStep(s, selected, patch));
    if (patch.id && patch.id !== selected) setSelected(patch.id);
  };

  if (pipeline.isLoading) return <p className="muted">{t('pipelines.loading')}</p>;
  if (pipeline.error || !current) {
    return <ErrorBanner error={pipeline.error} />;
  }
  const runId = search.get('run');

  return (
    <>
      {dialog}
    <div className="space-y-4">
      <PageHeader
        title={<WithHelp id="workspace.pipelineDag">{current.name}</WithHelp>}
        meta={current.description ?? t('pipelines.versionLine', { version: current.current_version })}
        primary={canWrite ? { label: t('pipelines.runNow'), onClick: () => setShowRun((v) => !v), disabled: dirty || !current.enabled, title: dirty ? t('pipelines.saveFirst') : undefined } : undefined}
        secondary={canWrite ? [{ label: t('pipelines.save'), onClick: () => save.mutate(), disabled: !dirty || issues.length > 0 || save.isPending }] : []}
        overflow={
          canWrite
            ? [
                { label: tTransforms('runs.backfill'), onSelect: () => setShowBackfill(true) },
                { label: t('pipelines.clearCache'), onSelect: () => clearCache.mutate() },
                ...(access.isAdmin ? [{ label: t('pipelines.delete'), onSelect: () => { ask({ kind: 'delete', body: t('pipelines.deleteConfirm'), onConfirm: () => remove.mutate() }); }, destructive: true }] : []),
              ]
            : undefined
        }
        actions={current.id && wsId ? <AccessButton wsId={wsId} kind="workflow" resourceId={current.id} /> : undefined}
        tabs={
          <Tabs
            aria-label={current.name}
            value={tab}
            onChange={changeTab}
            tabs={[
              { value: 'editor', label: t('pipelines.tabs.editor'), badge: dirty ? '•' : undefined },
              { value: 'yaml', label: t('pipelines.tabs.yaml') },
              { value: 'runs', label: t('pipelines.tabs.runs') },
              { value: 'triggers', label: t('pipelines.tabs.triggers') },
              { value: 'versions', label: t('pipelines.tabs.versions') },
              { value: 'export', label: t('pipelines.tabs.export') },
            ]}
          />
        }
      />
      {showBackfill && <BackfillDialog open wsId={ws} pipelineId={id} onClose={() => setShowBackfill(false)} />}
      {notice && (
        <p role={notice.tone === 'error' ? 'alert' : 'status'} className={notice.tone === 'error' ? 'text-danger-600' : 'text-success-700'}>
          {notice.text}
        </p>
      )}
      {showRun && (
        <form
          className="card space-y-3"
          aria-label={t('pipelines.runNow')}
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate();
          }}
        >
          <h3 className="m-0 text-base font-semibold"><WithHelp id="platform.orchRunParams">{t('pipelines.runParams')}</WithHelp></h3>
          {Object.keys(spec.params ?? {}).length === 0 && <p className="muted small m-0">{t('pipelines.noParams')}</p>}
          {Object.entries(spec.params ?? {}).map(([k, def]) => (
            <HelpLabel key={k} help="platform.orchRunParam" className="field flex flex-col" label={
              <span className="muted small">
                {k}
                {def.required ? ' *' : ''}
              </span>}>
              <input
                className="input"
                value={runParams[k] ?? (def.default === undefined ? '' : String(def.default))}
                onChange={(e) => setRunParams({ ...runParams, [k]: e.target.value })}
              />
              {def.description && <span className="muted small">{def.description}</span>}
            </HelpLabel>
          ))}
          <button type="submit" className="btn-primary" disabled={run.isPending}>
            {t('pipelines.start')}
          </button>
        </form>
      )}

      {tab === 'editor' && (
        <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
          <div className="space-y-3">
            {canWrite && (
              <div className="flex flex-wrap items-end gap-2">
                <HelpLabel help="platform.orchStepType" className="field flex flex-col" label={<span className="muted small">{t('pipelines.editor.stepType')}</span>}>
                  <select className="input" value={newType} onChange={(e) => setNewType(e.target.value)}>
                    <option value="">—</option>
                    {stepTypes.map((s) => (
                      <option key={s.type} value={s.type}>
                        {('label' in s && s.label) || s.type}
                      </option>
                    ))}
                  </select>
                </HelpLabel>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={!newType}
                  onClick={() => {
                    const next = addStep(spec, newType, { needs: selected ? [selected] : [] });
                    setSpec(next);
                    setSelected(next.steps[next.steps.length - 1].id);
                  }}
                >
                  {t('pipelines.editor.addStep')}
                </button>
                <input
                  className="input flex-1"
                  placeholder={t('pipelines.saveNote')}
                  aria-label={t('pipelines.saveNote')}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
                <HelpTip id="platform.orchSaveNote" />
              </div>
            )}
            <DagCanvas
              steps={spec.steps}
              selectedId={selected}
              issues={issues}
              readOnly={!canWrite}
              onSelect={setSelected}
              onConnect={(a, b) => setSpec((s) => connect(s, a, b))}
              onDisconnect={(a, b) => setSpec((s) => disconnect(s, a, b))}
            />
            {issues.length > 0 && (
              <ul className="m-0 list-none space-y-1 p-0 text-sm text-danger-600" role="alert" aria-label={t('pipelines.issuesTitle')}>
                {issues.map((i, k) => (
                  <li key={k}>
                    {i.step_id ? `${i.step_id}: ` : ''}
                    {issueText(i)}
                  </li>
                ))}
              </ul>
            )}
            {issues.length === 0 && spec.steps.length > 0 && <p className="muted small m-0">{t('pipelines.valid')}</p>}
          </div>
          <aside className="card" aria-label={t('pipelines.editor.sidebar')}>
            {step ? (
              <StepForm
                key={step.id}
                step={step}
                allSteps={spec.steps}
                stepTypes={stepTypes}
                issues={issues}
                readOnly={!canWrite}
                onChange={edit}
                onRemove={() => {
                  setSpec((s) => removeStep(s, step.id));
                  setSelected(null);
                }}
              />
            ) : (
              <p className="muted small m-0">{t('pipelines.editor.selectHint')}</p>
            )}
          </aside>
        </div>
      )}

      {tab === 'yaml' && (
        <div className="space-y-3">
          <p className="muted small m-0">{t('pipelines.yaml.help')} <HelpTip id="platform.orchYaml" /></p>
          <textarea
            className="input w-full font-mono"
            rows={22}
            spellCheck={false}
            aria-label={t('pipelines.tabs.yaml')}
            value={yamlText}
            readOnly={!canWrite}
            onChange={(e) => setYamlText(e.target.value)}
          />
          {yamlIssues.length > 0 && (
            <ul className="m-0 list-none space-y-1 p-0 text-sm text-danger-600" role="alert">
              {yamlIssues.map((i, k) => (
                <li key={k}>
                  {i.step_id ? `${i.step_id}: ` : ''}
                  {issueText(i)}
                </li>
              ))}
            </ul>
          )}
          {canWrite && (
            <button type="button" className="btn-primary" disabled={checkYaml.isPending || !yamlText.trim()} onClick={() => checkYaml.mutate()}>
              {t('pipelines.yaml.apply')}
            </button>
          )}
        </div>
      )}

      {tab === 'runs' &&
        (runId ? (
          <div className="space-y-3">
            <button type="button" className="link" onClick={() => setSearch({})}>
              {t('pipelines.runs.back')}
            </button>
            <RunView runId={runId} canWrite={canWrite} onOpenRun={(r) => setSearch({ run: r })} />
          </div>
        ) : (
          <RunsTable workspaceId={ws} pipelineId={id} onOpen={(r) => setSearch({ run: r })} />
        ))}

      {tab === 'triggers' && <TriggersPanel pipelineId={id} canWrite={canWrite} />}

      {tab === 'versions' && (
        <ul className="m-0 list-none space-y-2 p-0">
          {(versions.data?.items ?? []).map((v) => (
            <li key={v.id} className="card flex flex-wrap items-center gap-3">
              <strong>v{v.version}</strong>
              <span className="inline-flex items-center gap-1"><span className="pill">{v.source}</span><HelpTip id="platform.orchVersionSource" /></span>
              <span className="muted small">{v.note ?? ''}</span>
              <span className="muted small">{v.created_at ? formatDateTime(v.created_at) : ''}</span>
              <span className="flex-1" />
              {canWrite && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={async () => {
                    const full = v.spec ?? (await orchestrationApi.version(id, v.version)).spec;
                    if (full) {
                      setSpec(full);
                      setSelected(null);
                      setTab('editor');
                    }
                  }}
                >
                  {t('pipelines.loadVersion')}
                </button>
              )}
            </li>
          ))}
          {versions.error && <li role="alert" className="text-danger-600">{errorMessage(versions.error)}</li>}
        </ul>
      )}

      {tab === 'export' && <ExportPanel pipelineId={id} version={dirty ? undefined : current.current_version} />}
      {wsId && <LineageToggle wsId={wsId} kind="workflow" id={id} />}
    </div>
    </>
  );
}

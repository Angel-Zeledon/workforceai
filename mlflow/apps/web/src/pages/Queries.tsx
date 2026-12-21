/**
 * /workspaces/:wsId/queries — SQL editor.
 *
 * Write or design (visual builder) a read-only query, run it on a connection or an
 * uploaded file, export the rows as CSV and save it with typed parameters. Values
 * travel as typed parameters; the server pastes none of them into the text as raw SQL.
 */

import { AccessButton } from '@/components/access/AccessPanel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Play, Save } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { connectionsApi, dataSourcesApi, queriesApi } from '@/api/endpoints';
import type {
  QueryColumn,
  QueryParamDef,
  QueryResult,
  QuerySchema,
  QuerySource,
  SavedQuery,
  SavedQueryVersion,
} from '@/api/queryTypes';
import { Dialog } from '@/components/Dialog';
import { ParamsPanel } from '@/components/queries/ParamsPanel';
import { AskDataScienceButton } from '@/components/requests/AskDataScienceButton';
import { MaterializeButton } from '@/components/requests/MaterializeButton';
import { ResultsGrid } from '@/components/queries/ResultsGrid';
import { SavedList } from '@/components/queries/SavedList';
import { SchemaSidebar } from '@/components/queries/SchemaSidebar';
import { VisualBuilder } from '@/components/queries/VisualBuilder';
import {
  badFilter,
  buildSpec,
  collectParams,
  emptyBuilder,
  stateFromSpec,
  syncParams,
  type BuilderState,
} from '@/components/queries/queryUtils';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { DesktopHint } from '@/components/ui/DesktopHint';
import { PageHeader } from '@/components/ui/PageHeader';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

const SQL_KINDS = new Set(['postgres', 'redshift', 'mysql', 'sqlserver', 'oracle', 'snowflake', 'bigquery', 'spark', 'databricks']);
const FILE_KINDS = new Set(['csv_upload', 'excel_upload', 'parquet_upload', 'derived']);

type Mode = 'sql' | 'visual';

const sourceOf = (key: string): QuerySource =>
  key.startsWith('c:') ? { connection_id: key.slice(2) } : key.startsWith('d:') ? { data_source_id: key.slice(2) } : {};

const keyOf = (s: QuerySource): string =>
  s.connection_id ? `c:${s.connection_id}` : s.data_source_id ? `d:${s.data_source_id}` : '';

export function Queries() {
  const { t } = useTranslation('queries');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);

  const [sourceKey, setSourceKey] = useState('');
  const [mode, setMode] = useState<Mode>('sql');
  const [sql, setSql] = useState('');
  const [defs, setDefs] = useState<QueryParamDef[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [builder, setBuilder] = useState<BuilderState>(emptyBuilder());
  const [builderCols, setBuilderCols] = useState<QueryColumn[]>([]);
  const [newParam, setNewParam] = useState('');
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<SavedQuery | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveAsNew, setSaveAsNew] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [note, setNote] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);

  const conns = useQuery({ queryKey: ['connections', wsId], queryFn: () => connectionsApi.list(wsId), enabled: !!wsId });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId), enabled: !!wsId });
  const sqlConns = (conns.data ?? []).filter((c) => SQL_KINDS.has(c.kind));
  const files = (sources.data ?? []).filter((d) => FILE_KINDS.has(d.kind));
  const source = sourceOf(sourceKey);

  // Pick the first source once the lists arrive.
  useEffect(() => {
    if (!sourceKey) {
      const first = sqlConns[0] ? `c:${sqlConns[0].id}` : files[0] ? `d:${files[0].id}` : '';
      if (first) setSourceKey(first);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conns.data, sources.data]);

  const schema = useQuery<QuerySchema>({
    queryKey: ['query-schema', wsId, source.connection_id ?? null, source.data_source_id ?? null],
    queryFn: () => queriesApi.schema(wsId, source),
    enabled: !!sourceKey,
    retry: false,
  });
  const tableNames = (schema.data?.tables ?? []).map((x) => x.name);

  const loadColumns = async (table: string) => {
    const inline = schema.data?.tables.find((x) => x.name === table)?.columns;
    if (inline) return setBuilderCols(inline);
    if (source.connection_id) {
      try {
        setBuilderCols(await queriesApi.columns(wsId, source.connection_id, table));
      } catch (e) {
        setError(errorMessage(e));
      }
    }
  };

  // A saved visual query over a file: its columns come with the schema.
  useEffect(() => {
    const inline = schema.data?.tables.find((x) => x.name === builder.table)?.columns;
    if (builder.table && !builderCols.length && inline?.length) setBuilderCols(inline);
  }, [schema.data, builder.table, builderCols.length]);

  // Uploaded files have a single table: select it right away in the visual builder.
  useEffect(() => {
    if (mode === 'visual' && !builder.table && source.data_source_id && tableNames.length === 1) {
      setBuilder((b) => ({ ...b, table: tableNames[0]! }));
      void loadColumns(tableNames[0]!);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, schema.data, sourceKey]);

  const spec = useMemo(() => (builder.table ? buildSpec(builder, builderCols) : null), [builder, builderCols]);

  const onSql = (text: string) => {
    setSql(text);
    setDefs((d) => syncParams(d, text));
  };

  const body = () => ({
    ...source,
    ...(mode === 'sql' ? { sql } : { spec }),
    parameters: defs,
    params: collectParams(defs, values),
  });

  const run = useMutation({
    mutationFn: () => queriesApi.run(wsId, body()),
    onSuccess: (r) => {
      setResult(r);
      setError(null);
    },
    onError: (e) => {
      setResult(null);
      setError(errorMessage(e));
    },
  });

  const toSql = useMutation({
    mutationFn: () => queriesApi.compile(wsId, { ...source, spec: spec!, parameters: defs }),
    onSuccess: (r) => {
      setSql(r.sql);
      setDefs((d) => syncParams(d, r.sql));
      setMode('sql');
      setError(null);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        ...source,
        name: name.trim(),
        description: description.trim() || null,
        note: note.trim() || null,
        parameters: defs,
        ...(mode === 'sql' ? { sql } : { spec: spec! }),
      };
      return active && !saveAsNew
        ? queriesApi.saved.update(wsId, active.id, payload)
        : queriesApi.saved.create(wsId, payload);
    },
    onSuccess: (q) => {
      setActive(q);
      setSaveOpen(false);
      setSaveError(null);
      setNotice(t('saved.savedOk', { name: q.name }));
      void qc.invalidateQueries({ queryKey: ['saved-queries', wsId] });
    },
    onError: (e) => setSaveError(errorMessage(e)),
  });

  const remove = useMutation({
    mutationFn: (q: SavedQuery) => queriesApi.saved.remove(wsId, q.id),
    onSuccess: (_d, q) => {
      if (active?.id === q.id) setActive(null);
      setNotice(t('saved.deleted'));
      void qc.invalidateQueries({ queryKey: ['saved-queries', wsId] });
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const apply = (q: {
    mode: Mode;
    sql?: string | null;
    spec?: SavedQuery['spec'];
    parameters: QueryParamDef[];
  } & QuerySource) => {
    setSourceKey(keyOf(q));
    setMode(q.mode);
    setDefs(q.parameters ?? []);
    setValues({});
    setResult(null);
    setError(null);
    if (q.mode === 'sql') {
      setSql(q.sql ?? '');
    } else if (q.spec) {
      setBuilder(stateFromSpec(q.spec));
      setBuilderCols([]);
      // Columns come from the schema once the source is selected.
      const src = q;
      if (src.connection_id) {
        void queriesApi
          .columns(wsId, src.connection_id, q.spec.table)
          .then(setBuilderCols)
          .catch(() => undefined);
      }
    }
  };

  const openSaved = async (s: SavedQuery) => {
    try {
      const full = s.sql !== undefined || s.spec !== undefined ? s : await queriesApi.saved.get(wsId, s.id);
      setActive(full);
      setName(full.name);
      setDescription(full.description ?? '');
      apply(full);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  // Deep link from search / lineage (`?query=<id>`): open that saved query once.
  const [search] = useSearchParams();
  const deepQuery = search.get('query');
  useEffect(() => {
    if (deepQuery && wsId) void openSaved({ id: deepQuery } as SavedQuery);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the link changes
  }, [deepQuery, wsId]);

  const loadVersion = (q: SavedQuery, v: SavedQueryVersion) => {
    setActive(q);
    apply({ ...q, mode: v.mode, sql: v.sql, spec: v.spec, parameters: v.parameters });
  };

  const newQuery = () => {
    setActive(null);
    setSql('');
    setDefs([]);
    setValues({});
    setBuilder(emptyBuilder());
    setBuilderCols([]);
    setResult(null);
    setError(null);
    setName('');
    setDescription('');
  };

  const hasText = mode === 'sql' ? sql.trim() !== '' : !!spec;
  const filterProblem = mode !== 'sql' && builder.filters.some((f) => badFilter(f, builderCols));
  const canRun = !!sourceKey && hasText && !filterProblem && !run.isPending;
  const openSave = (asNew: boolean) => {
    setSaveAsNew(asNew);
    if (asNew) setName('');
    setNote('');
    setSaveError(null);
    setSaveOpen(true);
  };
  const noSource = conns.isSuccess && sources.isSuccess && sqlConns.length === 0 && files.length === 0;
  const addParam = () => {
    const n = newParam.trim();
    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(n) && !defs.some((d) => d.name === n)) {
      setDefs([...defs, { name: n, type: 'text' }]);
    }
    setNewParam('');
  };

  const sourceOptions = [
    { value: '', label: t('source.pick'), disabled: true },
    ...sqlConns.map((c) => ({ value: `c:${c.id}`, label: `${t('source.connections')}: ${c.name}` })),
    ...files.map((d) => ({ value: `d:${d.id}`, label: `${t('source.files')}: ${d.name}` })),
  ];

  return (
    <div className="space-y-4">
      <PageHeader title={t('title')} meta={<span>{t('meta')}</span>} />
      <DesktopHint id="sql-editor" />
      {noSource ? <p className="rounded-lg bg-ink-50 px-3 py-2 text-sm text-ink-600 dark:bg-ink-900 dark:text-ink-300">{t('source.none')}</p> : null}
      {notice ? (
        <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        <aside className="space-y-4">
          <Card>
            <SchemaSidebar
              wsId={wsId}
              source={source}
              onInsert={(text) => {
                if (mode === 'sql') onSql(sql ? `${sql}${/\s$/.test(sql) ? '' : ' '}${text}` : text);
              }}
              onTable={(table, cols) => {
                setBuilderCols(cols);
                setBuilder((b) => (b.table === table ? b : { ...emptyBuilder(table) }));
              }}
            />
          </Card>
          <Card>
            <SavedList
              wsId={wsId}
              activeId={active?.id ?? null}
              canWrite={canWrite}
              onOpen={(q) => void openSaved(q)}
              onLoadVersion={loadVersion}
              onDelete={(q) => remove.mutate(q)}
            />
          </Card>
        </aside>

        <div className="min-w-0 space-y-4">
          <Card>
            <div className="space-y-3">
              <div className="grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end">
                <div className="space-y-1">
                  <div className="flex items-center gap-1.5">
                    <label htmlFor="query-source" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                      {t('source.label')}
                    </label>
                    <HelpTip id="data.querySource" />
                  </div>
                  <Select id="query-source" options={sourceOptions} value={sourceKey} onChange={(key) => {
                    setSourceKey(key);
                    // The columns ticked belong to the table of the previous source.
                    setBuilder(emptyBuilder());
                    setBuilderCols([]);
                  }} />
                </div>
                <div className="flex items-center gap-1.5">
                  <SegmentedControl
                    aria-label={t('tabs.label')}
                    value={mode}
                    onChange={(v) => setMode(v as Mode)}
                    options={[
                      { value: 'sql', label: t('tabs.sql') },
                      { value: 'visual', label: t('tabs.visual') },
                    ]}
                  />
                  <HelpTip id="data.queryMode" />
                </div>
              </div>

              {mode === 'sql' ? (
                <div className="space-y-1">
                  <div className="flex items-center gap-1.5">
                    <label htmlFor="query-sql" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                      {t('editor.label')}
                    </label>
                    <HelpTip id="data.queryReadOnly" />
                  </div>
                  <textarea
                    id="query-sql"
                    spellCheck={false}
                    rows={9}
                    value={sql}
                    placeholder={t('editor.placeholder')}
                    onChange={(e) => onSql(e.target.value)}
                    className="w-full rounded-lg border border-ink-200 bg-white p-2.5 font-mono text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
                  />
                  <p className="text-xs text-ink-500">{t('editor.readOnly')}</p>
                </div>
              ) : (
                <div className="space-y-3">
                  <VisualBuilder
                    tables={tableNames}
                    columns={builderCols}
                    state={builder}
                    params={defs}
                    onChange={setBuilder}
                    onTable={(table) => {
                      setBuilder(emptyBuilder(table));
                      setBuilderCols([]);
                      if (table) void loadColumns(table);
                    }}
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      aria-label={t('params.add')}
                      placeholder={t('params.addPlaceholder')}
                      value={newParam}
                      onChange={(e) => setNewParam(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') addParam();
                      }}
                      className="rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900"
                    />
                    <Button onClick={addParam}>{t('params.add')}</Button>
                    <Button disabled={!spec || filterProblem || toSql.isPending} onClick={() => toSql.mutate()}>
                      {t('visual.toSql')}
                    </Button>
                  </div>
                  {!builder.table ? <p className="text-xs text-ink-500">{t('visual.needTable')}</p> : null}
                  {filterProblem ? <p role="status" className="text-[13px] text-red-600 dark:text-red-400">{t('visual.filterValue')}</p> : null}
                </div>
              )}

              <ParamsPanel defs={defs} values={values} onDefs={setDefs} onValues={setValues} />

              <div className="flex flex-wrap items-center gap-2">
                <Button variant="primary" icon={Play} disabled={!canRun} onClick={() => run.mutate()}>
                  {run.isPending ? t('editor.running') : t('editor.run')}
                </Button>
                {canWrite ? (
                  <>
                    {active ? (
                      <Button icon={Save} disabled={!hasText || !sourceKey} onClick={() => openSave(false)}>
                        {t('editor.update')}
                      </Button>
                    ) : null}
                    <Button icon={Save} disabled={!hasText || !sourceKey} onClick={() => openSave(true)}>
                      {active ? t('editor.saveNew') : t('editor.save')}
                    </Button>
                  </>
                ) : null}
                {active ? <Button onClick={newQuery}>{t('editor.newQuery')}</Button> : null}
                {active ? (
                  <>
                    <MaterializeButton wsId={wsId} source={{ kind: 'query', id: active.id, name: active.name }} />
                    <AskDataScienceButton wsId={wsId} context={{ kind: 'query', id: active.id, name: active.name }} />
                    <AccessButton wsId={wsId} kind="query" resourceId={active.id} />
                  </>
                ) : null}
              </div>
              {error ? (
                <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-200">
                  {error}
                </p>
              ) : null}
            </div>
          </Card>

          <Card header={<span className="inline-flex items-center gap-1.5">{t('results.title')} <HelpTip id="data.queryResults" /></span>}>
            <ResultsGrid result={result} />
          </Card>
        </div>
      </div>

      <Dialog
        open={saveOpen}
        onClose={() => setSaveOpen(false)}
        title={t('saved.saveTitle')}
        footer={
          <>
            <Button onClick={() => setSaveOpen(false)}>{t('saved.cancel')}</Button>
            <Button variant="primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
              {t('saved.confirmSave')}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <div className="space-y-1">
            <div className="flex items-center gap-1.5">
              <label htmlFor="sq-name" className="text-sm font-medium">{t('saved.nameLabel')}</label>
              <HelpTip id="data.queryName" />
            </div>
            <input id="sq-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120}
              className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900" />
          </div>
          <div className="space-y-1">
            <label htmlFor="sq-desc" className="text-sm font-medium">{t('saved.descriptionLabel')}</label>
            <input id="sq-desc" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500}
              className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900" />
          </div>
          {active && !saveAsNew ? (
            <div className="space-y-1">
              <div className="flex items-center gap-1.5">
                <label htmlFor="sq-note" className="text-sm font-medium">{t('saved.noteLabel')}</label>
                <HelpTip id="data.queryNote" />
              </div>
              <input id="sq-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={300}
                className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900" />
            </div>
          ) : null}
          {saveError ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{saveError}</p> : null}
        </div>
      </Dialog>
    </div>
  );
}

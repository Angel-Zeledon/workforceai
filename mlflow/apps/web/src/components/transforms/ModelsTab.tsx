/** The SQL models of a workspace: a list, and the editor (SQL, how it is kept, tests, notes, versions, preview). */
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Database, Play, Plus, Trash2 } from 'lucide-react';
import { connectionsApi } from '@/api/endpoints';
import { transformsApi } from '@/api/transforms';
import type { EngineChoice, Materialize, ModelInput, PreviewResult, TestResult } from '@/api/transforms';
import { readNumber } from '@/lib/numberText';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { ErrorLine, Field, Section, inputCls, monoCls, statusPill, useT } from './common';
import { FreshnessPill } from './FreshnessPill';
import { useConfirmAction } from '@/components/useConfirmAction';

const MATERIALIZE: Materialize[] = ['table', 'view', 'incremental'];
const ENGINES: EngineChoice[] = ['auto', 'duckdb', 'source'];

/** `col: text` lines <-> the column notes object. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const parseNotes = (text: string): Record<string, string> =>
  Object.fromEntries(
    text
      .split('\n')
      .map((l) => l.trim())
      .filter((l) => l.includes(':'))
      .map((l) => [l.slice(0, l.indexOf(':')).trim(), l.slice(l.indexOf(':') + 1).trim()] as const)
      .filter(([k, v]) => k && v),
  );
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const notesText = (docs: Record<string, string> | undefined): string =>
  Object.entries(docs ?? {})
    .map(([k, v]) => `${k}: ${v}`)
    .join('\n');
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const splitList = (s: string): string[] =>
  s
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean);

export function ModelsTab({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const tt = useT();
  const [openId, setOpenId] = useState<string | 'new' | null>(null);
  const list = useQuery({ queryKey: ['transforms', wsId, 'models'], queryFn: () => transformsApi.models(wsId) });
  const usage = useQuery({ queryKey: ['transforms', wsId, 'usage'], queryFn: () => transformsApi.usage(wsId) });
  if (openId) {
    return <ModelEditor wsId={wsId} modelId={openId === 'new' ? null : openId} canWrite={canWrite} onClose={() => setOpenId(null)} onCreated={setOpenId} />;
  }
  const items = list.data ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('models.intro')}</p>
          <HelpTip id="transforms.model" />
        </div>
        {canWrite ? (
          <Button variant="primary" icon={Plus} onClick={() => setOpenId('new')}>
            {tt('models.new')}
          </Button>
        ) : null}
      </div>
      {usage.data ? (
        <p className="text-[12px] text-ink-500">
          {tt('models.cap', { used: usage.data.models, max: usage.data.models_max ?? tt('models.noCap') })}
        </p>
      ) : null}
      <ErrorLine error={list.error} />
      {list.isSuccess && items.length === 0 ? (
        <EmptyState icon={Database} title={tt('models.emptyTitle')} description={tt('models.emptyBody')} />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-700">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-ink-50 text-[12px] text-ink-600 dark:bg-ink-800 dark:text-ink-300">
              <tr>
                <th className="px-3 py-2">{tt('models.col.name')}</th>
                <th className="px-3 py-2">
                  <span className="inline-flex items-center gap-1">
                    {tt('models.col.kept')}
                    <HelpTip id="transforms.materialize" />
                  </span>
                </th>
                <th className="px-3 py-2">{tt('models.col.reads')}</th>
                <th className="px-3 py-2">{tt('models.col.status')}</th>
                <th className="px-3 py-2">
                  <span className="inline-flex items-center gap-1">
                    {tt('models.col.freshness')}
                    <HelpTip id="transforms.freshness" />
                  </span>
                </th>
                <th className="px-3 py-2 text-right">{tt('models.col.rows')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-200 dark:divide-ink-700">
              {items.map((m) => (
                <tr key={m.id} className="hover:bg-ink-50 dark:hover:bg-ink-800/50">
                  <td className="px-3 py-2">
                    <button type="button" className="font-medium text-accent-700 hover:underline dark:text-accent-300" onClick={() => setOpenId(m.id)}>
                      {m.name}
                    </button>
                    {m.tests_count ? <span className="ml-2 text-[11.5px] text-ink-500">{tt('models.testsCount', { count: m.tests_count })}</span> : null}
                  </td>
                  <td className="px-3 py-2">{tt(`mat.${m.materialize}`)}</td>
                  <td className="px-3 py-2 text-ink-600 dark:text-ink-300">
                    {[...(m.deps.models ?? []), ...(m.deps.data ?? []), ...(m.deps.tables ?? [])].join(', ') || '—'}
                  </td>
                  <td className="px-3 py-2">
                    {m.last_status ? <span className={statusPill(m.last_status)}>{tt(`modelStatus.${m.last_status}`)}</span> : '—'}
                  </td>
                  <td className="px-3 py-2">
                    <FreshnessPill value={m.freshness} />
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.last_rows == null ? '—' : formatInteger(m.last_rows)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const STARTER = 'SELECT *\nFROM [[data:Name of a dataset]]';

function ModelEditor({
  wsId,
  modelId,
  canWrite,
  onClose,
  onCreated,
}: {
  wsId: string;
  modelId: string | null;
  canWrite: boolean;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const tt = useT();
  const qc = useQueryClient();
  const sqlRef = useRef<HTMLTextAreaElement>(null);
  const existing = useQuery({
    queryKey: ['transforms', wsId, 'model', modelId],
    queryFn: () => transformsApi.model(modelId as string),
    enabled: !!modelId,
  });
  const versions = useQuery({
    queryKey: ['transforms', wsId, 'versions', modelId],
    queryFn: () => transformsApi.versions(modelId as string),
    enabled: !!modelId,
  });
  const conns = useQuery({ queryKey: ['connections', wsId], queryFn: () => connectionsApi.list(wsId) });
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [sql, setSql] = useState(STARTER);
  const [materialize, setMaterialize] = useState<Materialize>('table');
  const [engine, setEngine] = useState<EngineChoice>('auto');
  const [key, setKey] = useState('');
  const [incColumn, setIncColumn] = useState('');
  const [sla, setSla] = useState('');
  const [tags, setTags] = useState('');
  const [tests, setTests] = useState('[]');
  const [notes, setNotes] = useState('');
  const [writeConn, setWriteConn] = useState('');
  const [writeTable, setWriteTable] = useState('');
  const [writeMode, setWriteMode] = useState<'append' | 'merge'>('append');
  const [note, setNote] = useState('');
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [testResults, setTestResults] = useState<TestResult[] | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const m = existing.data;
  useEffect(() => {
    if (!m) return;
    setName(m.name);
    setDescription(m.description ?? '');
    setSql(m.sql ?? '');
    setMaterialize(m.materialize);
    setEngine(m.engine);
    setKey((m.unique_key ?? []).join(', '));
    setIncColumn(m.incremental_column ?? '');
    setSla(m.freshness_sla_hours == null ? '' : String(m.freshness_sla_hours));
    setTags((m.tags ?? []).join(', '));
    setTests(JSON.stringify(m.tests ?? [], null, 2));
    setNotes(notesText(m.column_docs));
    setWriteConn(m.write_to?.connection_id ?? '');
    setWriteTable(m.write_to?.table ?? '');
    setWriteMode(m.write_to?.mode === 'merge' ? 'merge' : 'append');
  }, [m]);

  const insert = (token: string) => {
    const el = sqlRef.current;
    if (!el) return setSql((s) => `${s}${token}`);
    const a = el.selectionStart ?? sql.length;
    const b = el.selectionEnd ?? sql.length;
    setSql(`${sql.slice(0, a)}${token}${sql.slice(b)}`);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(a + token.length, a + token.length);
    });
  };

  const body = (): ModelInput | null => {
    let parsedTests: Record<string, unknown>[] = [];
    try {
      const v = JSON.parse(tests || '[]');
      if (!Array.isArray(v)) throw new Error('not a list');
      parsedTests = v as Record<string, unknown>[];
    } catch {
      setLocalError(tt('editor.testsJsonError'));
      return null;
    }
    let slaHours: number | null;
    try {
      slaHours = readNumber(sla, tt('editor.sla'));
    } catch (e) {
      setLocalError((e as Error).message);
      return null;
    }
    setLocalError(null);
    return {
      ...(modelId ? {} : { name: name.trim() }),
      description: description.trim() || null,
      sql,
      materialize,
      engine,
      unique_key: splitList(key),
      incremental_column: incColumn.trim() || null,
      freshness_sla_hours: slaHours,
      tags: splitList(tags),
      tests: parsedTests,
      column_docs: parseNotes(notes),
      write_to: writeConn && writeTable.trim() ? { connection_id: writeConn, table: writeTable.trim(), mode: writeMode, keys: splitList(key) } : null,
      note: note.trim() || undefined,
    };
  };

  const refresh = () => void qc.invalidateQueries({ queryKey: ['transforms', wsId] });
  const save = useMutation({
    mutationFn: () => {
      const b = body();
      if (!b) return Promise.reject(new Error(tt('editor.testsJsonError')));
      return modelId ? transformsApi.updateModel(modelId, b) : transformsApi.createModel(wsId, b);
    },
    onSuccess: (saved) => {
      setNote('');
      refresh();
      if (!modelId) onCreated(saved.id);
    },
  });
  const remove = useMutation({
    mutationFn: () => transformsApi.deleteModel(modelId as string),
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  const run = useMutation({
    mutationFn: () => transformsApi.startRun(wsId, { models: [name || (m?.name as string)] }),
    onSuccess: refresh,
  });
  const doPreview = useMutation({ mutationFn: () => transformsApi.preview(wsId, sql), onSuccess: setPreview });
  const doTest = useMutation({
    mutationFn: () => transformsApi.testModel(modelId as string),
    onSuccess: (r) => setTestResults(r.results),
  });

  const disabled = !canWrite;
  return (
    <>
      {dialog}
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="text-[13px] text-accent-700 underline dark:text-accent-300" onClick={onClose}>
          {tt('editor.back')}
        </button>
        <h2 className="text-[16px] font-semibold">{modelId ? m?.name : tt('editor.newTitle')}</h2>
        {m ? <FreshnessPill value={m.freshness} /> : null}
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          <Section title={tt('editor.sqlTitle')} help="transforms.reference">
            <div className="flex flex-wrap gap-1.5 text-[12px]">
              {(['model', 'data', 'table', 'var'] as const).map((k) => (
                <Button key={k} disabled={disabled} onClick={() => insert(`[[${k}:${tt(`editor.placeholder.${k}`)}]]`)}>
                  {`[[${k}:…]]`}
                </Button>
              ))}
            </div>
            <textarea
              ref={sqlRef}
              aria-label={tt('editor.sqlTitle')}
              className={`${monoCls} min-h-[220px]`}
              spellCheck={false}
              value={sql}
              disabled={disabled}
              onChange={(e) => setSql(e.target.value)}
            />
            <p className="text-[11.5px] text-ink-500">{tt('editor.sqlHint')}</p>
            <div className="flex flex-wrap gap-2">
              <Button icon={Play} disabled={doPreview.isPending || !sql.trim()} onClick={() => doPreview.mutate()}>
                {tt('editor.preview')}
              </Button>
              {modelId ? (
                <Button disabled={doTest.isPending} onClick={() => doTest.mutate()}>
                  {tt('editor.runTests')}
                </Button>
              ) : null}
            </div>
            <ErrorLine error={doPreview.error ?? doTest.error} />
            {preview ? <PreviewTable preview={preview} /> : null}
            {testResults ? <TestList results={testResults} /> : null}
          </Section>

          <Section title={tt('editor.testsTitle')} help="transforms.tests">
            <textarea
              aria-label={tt('editor.testsTitle')}
              className={`${monoCls} min-h-[110px]`}
              spellCheck={false}
              value={tests}
              disabled={disabled}
              onChange={(e) => setTests(e.target.value)}
            />
            <p className="text-[11.5px] text-ink-500">{tt('editor.testsHint')}</p>
            <div className="flex flex-wrap gap-1.5">
              <Button
                disabled={disabled}
                onClick={() => {
                  const col = window.prompt(tt('editor.askColumn'));
                  if (col) setTests((t) => JSON.stringify([...(JSON.parse(t || '[]') as unknown[]), { type: 'not_null', column: col }], null, 2));
                }}
              >
                {tt('editor.addNotNull')}
              </Button>
              <Button
                disabled={disabled}
                onClick={() => {
                  const col = window.prompt(tt('editor.askColumn'));
                  if (col) setTests((t) => JSON.stringify([...(JSON.parse(t || '[]') as unknown[]), { type: 'unique', columns: [col] }], null, 2));
                }}
              >
                {tt('editor.addUnique')}
              </Button>
            </div>
          </Section>

          <Section title={tt('editor.docsTitle')} help="transforms.docs">
            <Field label={tt('editor.description')} htmlFor="tm-desc" help="transforms.description">
              <input id="tm-desc" className={inputCls} value={description} disabled={disabled} onChange={(e) => setDescription(e.target.value)} />
            </Field>
            <Field label={tt('editor.columnNotes')} htmlFor="tm-notes" help="transforms.columnNotes" hint={tt('editor.columnNotesHint')}>
              <textarea id="tm-notes" className={`${inputCls} min-h-[80px]`} value={notes} disabled={disabled} onChange={(e) => setNotes(e.target.value)} />
            </Field>
            <Field label={tt('editor.tags')} htmlFor="tm-tags" help="transforms.tags">
              <input id="tm-tags" className={inputCls} value={tags} disabled={disabled} onChange={(e) => setTags(e.target.value)} />
            </Field>
          </Section>
        </div>

        <div className="space-y-4">
          <Section title={tt('editor.settingsTitle')}>
            {!modelId ? (
              <Field label={tt('editor.name')} htmlFor="tm-name" help="transforms.name" hint={tt('editor.nameHint')}>
                <input id="tm-name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
              </Field>
            ) : null}
            <Field label={tt('editor.materialize')} htmlFor="tm-mat" help="transforms.materialize">
              <Select id="tm-mat" value={materialize} disabled={disabled} onChange={(v) => setMaterialize(v as Materialize)} options={MATERIALIZE.map((v) => ({ value: v, label: tt(`mat.${v}`) }))} />
            </Field>
            {materialize === 'incremental' ? (
              <>
                <Field label={tt('editor.key')} htmlFor="tm-key" help="transforms.uniqueKey" hint={tt('editor.keyHint')}>
                  <input id="tm-key" className={inputCls} value={key} disabled={disabled} onChange={(e) => setKey(e.target.value)} />
                </Field>
                <Field label={tt('editor.incColumn')} htmlFor="tm-inc" help="transforms.incrementalColumn">
                  <input id="tm-inc" className={inputCls} value={incColumn} disabled={disabled} onChange={(e) => setIncColumn(e.target.value)} />
                </Field>
              </>
            ) : null}
            <Field label={tt('editor.engine')} htmlFor="tm-engine" help="transforms.engine">
              <Select id="tm-engine" value={engine} disabled={disabled} onChange={(v) => setEngine(v as EngineChoice)} options={ENGINES.map((v) => ({ value: v, label: tt(`eng.${v}`) }))} />
            </Field>
            <Field label={tt('editor.sla')} htmlFor="tm-sla" help="transforms.freshness" hint={tt('editor.slaHint')}>
              <input id="tm-sla" inputMode="decimal" className={inputCls} value={sla} disabled={disabled} onChange={(e) => setSla(e.target.value)} />
            </Field>
          </Section>

          {materialize !== 'view' ? (
            <Section title={tt('editor.writeTitle')} help="transforms.writeTo">
              <Field label={tt('editor.writeConn')} htmlFor="tm-wconn">
                <Select
                  id="tm-wconn"
                  value={writeConn}
                  disabled={disabled}
                  onChange={setWriteConn}
                  options={[{ value: '', label: tt('editor.writeNone') }, ...(conns.data ?? []).map((c) => ({ value: c.id, label: c.name }))]}
                />
              </Field>
              {writeConn ? (
                <>
                  <Field label={tt('editor.writeTable')} htmlFor="tm-wtable" hint={tt('editor.writeTableHint')}>
                    <input id="tm-wtable" className={inputCls} value={writeTable} disabled={disabled} onChange={(e) => setWriteTable(e.target.value)} />
                  </Field>
                  <Field label={tt('editor.writeMode')} htmlFor="tm-wmode">
                    <Select id="tm-wmode" value={writeMode} disabled={disabled} onChange={(v) => setWriteMode(v as 'append' | 'merge')} options={[{ value: 'append', label: tt('editor.append') }, { value: 'merge', label: tt('editor.merge') }]} />
                  </Field>
                </>
              ) : null}
            </Section>
          ) : null}

          {canWrite ? (
            <div className="space-y-2">
              <Field label={tt('editor.versionNote')} htmlFor="tm-note">
                <input id="tm-note" className={inputCls} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
              </Field>
              <ErrorLine error={save.error ?? remove.error ?? run.error} />
              {localError ? <p role="alert" className="text-[13px] text-red-600">{localError}</p> : null}
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" disabled={save.isPending || (!modelId && !name.trim())} onClick={() => save.mutate()}>
                  {tt('editor.save')}
                </Button>
                {modelId ? (
                  <Button icon={Play} disabled={run.isPending} onClick={() => run.mutate()}>
                    {tt('editor.run')}
                  </Button>
                ) : null}
                {modelId ? (
                  <Button
                    icon={Trash2}
                    onClick={() => {
                      ask({ kind: 'delete', body: tt('editor.deleteConfirm'), onConfirm: () => remove.mutate() });
                    }}
                  >
                    {tt('editor.delete')}
                  </Button>
                ) : null}
              </div>
              {save.isSuccess ? <p className="text-[12px] text-green-700 dark:text-green-400">{tt('editor.saved')}</p> : null}
              {run.isSuccess ? <p className="text-[12px]">{tt(`runStatus.${run.data.status}`)}</p> : null}
            </div>
          ) : null}

          {modelId ? (
            <Section title={tt('editor.versions')} help="transforms.versions">
              <ul className="space-y-2 text-[12.5px]">
                {(versions.data ?? []).map((v) => (
                  <li key={v.id} className="flex items-start justify-between gap-2">
                    <span>
                      <strong>v{v.version}</strong> <span className="text-ink-500">{v.created_at ? formatDateTime(v.created_at) : ''}</span>
                      {v.note ? <span className="block text-ink-600 dark:text-ink-300">{v.note}</span> : null}
                    </span>
                    {canWrite && v.version !== m?.latest_version ? (
                      <button type="button" className="shrink-0 text-accent-700 underline dark:text-accent-300" onClick={() => setSql(v.sql)}>
                        {tt('editor.useVersion')}
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}
        </div>
      </div>
    </div>
    </>
  );
}

export function PreviewTable({ preview }: { preview: PreviewResult }) {
  const tt = useT();
  return (
    <div className="space-y-1.5">
      <p className="text-[12px] text-ink-500">{tt('editor.previewMeta', { rows: preview.rows.length, engine: preview.engine })}</p>
      <div className="max-h-64 overflow-auto rounded-md border border-ink-200 dark:border-ink-700">
        <table className="w-full text-left text-[12px]">
          <thead className="sticky top-0 bg-ink-50 dark:bg-ink-800">
            <tr>
              {preview.columns.map((c) => (
                <th key={c.name} className="px-2 py-1 font-medium">
                  {c.name} <span className="font-normal text-ink-400">{c.dtype}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((r, i) => (
              <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                {preview.columns.map((c) => (
                  <td key={c.name} className="px-2 py-1 tabular-nums">
                    {r[c.name] == null ? '—' : String(r[c.name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="text-[12px]">
        <summary className="cursor-pointer text-ink-600 dark:text-ink-300">{tt('editor.compiled')}</summary>
        <pre className="mt-1 overflow-auto rounded-md bg-ink-50 p-2 font-mono text-[11.5px] dark:bg-ink-800">{preview.compiled_sql}</pre>
      </details>
    </div>
  );
}

export function TestList({ results }: { results: TestResult[] }) {
  const tt = useT();
  if (results.length === 0) return <p className="text-[12.5px] text-ink-500">{tt('editor.noTests')}</p>;
  return (
    <ul className="space-y-1 text-[12.5px]">
      {results.map((r, i) => (
        <li key={`${r.rule_id}-${i}`} className="flex flex-wrap items-center gap-2">
          <span className={statusPill(r.status)}>{tt(`testStatus.${r.status}`)}</span>
          <span className="font-medium">{r.rule_id ?? r.type}</span>
          <span className="text-ink-600 dark:text-ink-300">{r.message}</span>
        </li>
      ))}
    </ul>
  );
}

/** One RAG pipeline: documents and index, a query / ask box, evaluation and deployment. */
import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileText, Pencil, RefreshCw, Rocket, Search, Trash2, Upload } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { errorMessage } from '@/api/client';
import { knowledgeApi } from '@/api/knowledge';
import { ragopsApi } from '@/api/ragops';
import type { RagAnswer, RagDoc, RagPipeline, RagQueryResult, RagSummary, RerankKind, RetrievalMode, RewriteProposal } from '@/api/ragops';
import { formatInteger, formatDateTime } from '@/i18n/format';
import { ErrorLine, Field, inputCls, useT } from './common';
import { EvaluationPanel } from './EvaluationPanel';
import { PipelineDialog } from './PipelineDialog';
import { SourcesCard } from './SourcesCard';

/** `key=value, key=a|b` to a filter object (empty text: no filter). */
function parseFilters(text: string): Record<string, string | string[]> | null {
  const out: Record<string, string | string[]> = {};
  for (const part of text.split(',')) {
    const [k, ...rest] = part.split('=');
    const v = rest.join('=').trim();
    if (!k.trim() || !v) continue;
    out[k.trim()] = v.includes('|') ? v.split('|').map((x) => x.trim()) : v;
  }
  return Object.keys(out).length ? out : null;
}

type Section = 'build' | 'sources' | 'try' | 'evaluate' | 'deploy';

// eslint-disable-next-line react-refresh/only-export-components
export function statusPill(status: string) {
  return status === 'ready' ? 'pill-success' : status === 'stale' ? 'pill-warn' : status === 'error' ? 'pill-danger' : 'pill-neutral';
}

function DocsCard({ wsId, pipeline, canWrite }: { wsId: string; pipeline: RagPipeline; canWrite: boolean }) {
  const tt = useT();
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [textName, setTextName] = useState('');
  const [text, setText] = useState('');
  const [toRemove, setToRemove] = useState<RagDoc | null>(null);
  const docs = useQuery({ queryKey: ['ragops', wsId, 'docs', pipeline.id], queryFn: () => ragopsApi.documents(pipeline.id) });
  const kb = useQuery({ queryKey: ['knowledge', wsId, 'documents'], queryFn: () => knowledgeApi.documents(wsId), enabled: canWrite });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['ragops', wsId] });
  };
  const upload = useMutation({ mutationFn: (f: File) => ragopsApi.addFile(pipeline.id, f), onSuccess: refresh });
  const addText = useMutation({
    mutationFn: () => ragopsApi.addText(pipeline.id, { name: textName.trim(), text }),
    onSuccess: () => {
      setTextName('');
      setText('');
      refresh();
    },
  });
  const fromKb = useMutation({ mutationFn: () => ragopsApi.addFromKnowledge(pipeline.id), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: (id: string) => ragopsApi.removeDocument(pipeline.id, id),
    onSuccess: () => {
      setToRemove(null);
      refresh();
    },
  });
  const list = docs.data ?? [];
  const max = pipeline.index.documents;
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-semibold">{tt('docs.title')}</h3>
        <span className="text-[12px] text-ink-500">{tt('docs.count', { docs: formatInteger(max), chunks: formatInteger(pipeline.index.chunks) })}</span>
      </div>
      {canWrite ? (
        <div className="space-y-3">
          <input
            ref={fileRef}
            type="file"
            hidden
            accept=".pdf,.docx,.html,.htm,.txt,.md,.markdown"
            aria-label={tt('docs.choose')}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              if (f) upload.mutate(f);
            }}
          />
          <div className="flex flex-wrap gap-2">
            <Button icon={Upload} disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
              {upload.isPending ? tt('docs.uploading') : tt('docs.choose')}
            </Button>
            <Button disabled={fromKb.isPending || (kb.data?.length ?? 0) === 0} onClick={() => fromKb.mutate()}>
              {tt('docs.fromKnowledge', { count: kb.data?.length ?? 0 })}
            </Button>
          </div>
          <details>
            <summary className="cursor-pointer text-[12.5px] font-medium">{tt('docs.pasteText')}</summary>
            <div className="mt-2 space-y-2">
              <Field label={tt('docs.textName')} htmlFor="pd-tn">
                <input id="pd-tn" className={inputCls} value={textName} onChange={(e) => setTextName(e.target.value)} maxLength={200} />
              </Field>
              <Field label={tt('docs.text')} htmlFor="pd-text">
                <textarea id="pd-text" rows={5} className={inputCls} value={text} onChange={(e) => setText(e.target.value)} />
              </Field>
              <Button disabled={!textName.trim() || !text.trim() || addText.isPending} onClick={() => addText.mutate()}>
                {tt('docs.addText')}
              </Button>
            </div>
          </details>
          <ErrorLine error={upload.error ?? addText.error ?? fromKb.error} />
        </div>
      ) : null}
      {docs.isSuccess && list.length === 0 ? <p className="text-[13px] text-ink-500">{tt('docs.empty')}</p> : null}
      <ul className="divide-y divide-ink-200 dark:divide-ink-700">
        {list.map((d) => (
          <li key={d.id} className="flex items-center gap-3 py-2">
            <FileText className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13px] font-medium">{d.name}</p>
              <p className="text-[12px] text-ink-500">
                {d.kind.toUpperCase()} · {tt('docs.passages', { count: d.chunk_count })} · {formatDateTime(d.created_at)}
              </p>
            </div>
            {canWrite ? <Button variant="ghost" icon={Trash2} aria-label={tt('docs.remove', { name: d.name })} onClick={() => setToRemove(d)} /> : null}
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={toRemove !== null}
        title={tt('docs.removeTitle')}
        body={tt('docs.removeBody', { name: toRemove?.name ?? '' })}
        confirmLabel={tt('common.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toRemove && remove.mutate(toRemove.id)}
        onClose={() => setToRemove(null)}
      />
    </Card>
  );
}

function TryCard({ pipeline, canAsk }: { pipeline: RagPipeline; canAsk: boolean }) {
  const tt = useT();
  const [q, setQ] = useState('');
  const [mode, setMode] = useState<RetrievalMode | ''>('');
  const [filters, setFilters] = useState('');
  const [rerank, setRerank] = useState<RerankKind | ''>('');
  const [proposal, setProposal] = useState<RewriteProposal | null>(null);
  const [found, setFound] = useState<RagQueryResult | null>(null);
  const [answer, setAnswer] = useState<RagAnswer | null>(null);
  const ready = pipeline.status === 'ready';
  const query = useMutation({
    mutationFn: () =>
      ragopsApi.query(pipeline.id, {
        query: q.trim(),
        ...(mode ? { mode } : {}),
        ...(parseFilters(filters) ? { filters: parseFilters(filters) } : {}),
        ...(rerank ? { rerank: { kind: rerank, endpoint: pipeline.config.retrieval.rerank?.endpoint ?? pipeline.config.generation.endpoint } } : {}),
      }),
    onSuccess: (r) => {
      setFound(r);
      setAnswer(null);
    },
  });
  const ask = useMutation({
    mutationFn: () => ragopsApi.ask(pipeline.id, { question: q.trim(), ...(parseFilters(filters) ? { filters: parseFilters(filters) } : {}) }),
    onSuccess: (r) => {
      setAnswer(r);
      setFound(null);
    },
  });
  const rewrite = useMutation({ mutationFn: () => ragopsApi.rewriteQuery(pipeline.id, { question: q.trim() }), onSuccess: setProposal });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim()) query.mutate();
  };
  return (
    <Card className="space-y-3 p-4">
      <h3 className="text-[13px] font-semibold">{tt('try.title')}</h3>
      {!ready ? <p className="text-[12.5px] text-amber-700 dark:text-amber-300">{tt('try.notReady')}</p> : null}
      <form onSubmit={onSubmit} className="space-y-2">
        <Field label={tt('try.question')} htmlFor="rp-q">
          <input id="rp-q" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} maxLength={2000} />
        </Field>
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-44">
            <Field label={tt('try.mode')} htmlFor="rp-qmode">
              <Select
                id="rp-qmode"
                value={mode}
                onChange={(v) => setMode(v as RetrievalMode | '')}
                options={[{ value: '', label: tt('try.modeDefault') }, ...(['hybrid', 'dense', 'keyword'] as const).map((m) => ({ value: m, label: tt(`policy.retrieval.${m}`) }))]}
              />
            </Field>
          </div>
          <div className="w-44">
            <Field label={tt('try.rerank')} htmlFor="rp-qrerank" help="ragops.rerank">
              <Select
                id="rp-qrerank"
                value={rerank}
                onChange={(v) => setRerank(v as RerankKind | '')}
                options={[{ value: '', label: tt('try.modeDefault') }, ...(['lexical', 'mmr', 'endpoint', 'cross_encoder'] as const).map((k) => ({ value: k, label: tt(`policy.rerank.${k}`) }))]}
              />
            </Field>
          </div>
          <Button type="submit" icon={Search} disabled={!ready || !q.trim() || query.isPending}>
            {tt('try.find')}
          </Button>
          <Button variant="primary" disabled={!ready || !canAsk || !q.trim() || ask.isPending || !pipeline.config.generation.endpoint} onClick={() => ask.mutate()}>
            {ask.isPending ? tt('try.asking') : tt('try.ask')}
          </Button>
        </div>
        <Field label={tt('try.filters')} htmlFor="rp-qfilters" help="ragops.filters" hint={tt('try.filtersHint')}>
          <input id="rp-qfilters" className={inputCls} value={filters} onChange={(e) => setFilters(e.target.value)} placeholder="source=handbook, kind=pdf" />
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={!q.trim() || rewrite.isPending || !pipeline.config.generation.endpoint} onClick={() => rewrite.mutate()}>
            {tt('try.rewrite')}
          </Button>
          <HelpTip id="ragops.rewrite" />
        </div>
        {proposal ? (
          <div role="status" className="rounded-md border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-700">
            <p className="font-medium">{proposal.changed ? tt('try.proposal') : tt('try.sameQuery')}</p>
            <p className="mt-0.5 italic">{proposal.proposed}</p>
            {proposal.changed ? (
              <Button
                className="mt-2"
                onClick={() => {
                  setQ(proposal.proposed);
                  setProposal(null);
                }}
              >
                {tt('try.useProposal')}
              </Button>
            ) : null}
            <p className="mt-1 text-ink-500">{tt('try.advisory')}</p>
          </div>
        ) : null}
        {!pipeline.config.generation.endpoint ? <p className="text-[12px] text-ink-500">{tt('try.noEndpoint')}</p> : null}
      </form>
      <ErrorLine error={query.error ?? ask.error ?? rewrite.error} />
      {found ? (
        <div className="space-y-2">
          <p className="text-[12px] text-ink-500">{tt('try.served', { backend: found.backend, mode: found.mode, ms: found.took_ms })}</p>
          {found.rerank?.applied ? (
            <p className="text-[12px] text-ink-500">
              {tt('try.reranked', { kind: tt(`policy.rerank.${found.rerank.used ?? found.rerank.kind}`) })}
              {found.rerank.fallback ? ` ${tt('try.rerankFallback')}` : ''}
            </p>
          ) : null}
          {found.passages.length === 0 ? <p className="text-[13px]">{tt('try.nothing')}</p> : null}
          <ol className="space-y-2">
            {found.passages.map((p, i) => (
              <li key={p.chunk_id} className="rounded-md border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-700">
                <p className="mb-1 flex flex-wrap gap-x-2 font-medium">
                  <span>{i + 1}.</span>
                  <span className="truncate">{p.document}</span>
                  {p.page ? <span className="text-ink-500">{tt('try.page', { page: p.page })}</span> : null}
                  <span className="ml-auto tabular-nums text-ink-500">{tt('try.score', { score: p.score.toFixed(4) })}</span>
                </p>
                <p className="whitespace-pre-wrap text-ink-700 dark:text-ink-200">{p.text.slice(0, 500)}</p>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {answer ? (
        <div className="space-y-2">
          <p className="whitespace-pre-wrap text-[14px] leading-relaxed">{answer.answer}</p>
          <p className="text-[12px] text-ink-500">{tt('try.advisory')}</p>
          <p className="text-[12px] text-ink-500">
            {tt('try.usage', { tin: answer.usage.tokens_in, tout: answer.usage.tokens_out, cost: answer.usage.cost_usd.toFixed(5), ms: answer.latency_ms })}
          </p>
          <ol className="space-y-1.5">
            {answer.sources.map((s) => (
              <li key={s.n} className={`rounded-md border p-2 text-[12.5px] ${s.cited ? 'border-accent-300 dark:border-accent-700' : 'border-ink-200 dark:border-ink-700'}`}>
                <span className="font-medium">[{s.n}] {s.document}</span>
                <p className="mt-0.5 text-ink-600 dark:text-ink-300">{s.text}</p>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </Card>
  );
}

function DeployCard({ pipeline, canWrite, onChange }: { pipeline: RagPipeline; canWrite: boolean; onChange: () => void }) {
  const tt = useT();
  const [serve, setServe] = useState(pipeline.serve_name ?? pipeline.name);
  const deploy = useMutation({ mutationFn: () => ragopsApi.deploy(pipeline.id, serve.trim()), onSuccess: onChange });
  const undeploy = useMutation({ mutationFn: () => ragopsApi.undeploy(pipeline.id), onSuccess: onChange });
  const name = pipeline.serve_name ?? serve;
  const snippet = `curl -X POST "$MYMLFLOW_URL/llm/v1/chat/completions" \\\n  -H "Authorization: Bearer $MYMLFLOW_API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"model": "${name}", "messages": [{"role": "user", "content": "..."}]}'`;
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center gap-1.5">
        <h3 className="text-[13px] font-semibold">{tt('deploy.title')}</h3>
        <HelpTip id="ragops.deploy" />
      </div>
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{tt('deploy.body')}</p>
      {!pipeline.deployed && canWrite ? (
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-64">
            <Field label={tt('deploy.serveName')} htmlFor="rp-serve">
              <input id="rp-serve" className={inputCls} value={serve} onChange={(e) => setServe(e.target.value)} maxLength={64} />
            </Field>
          </div>
          <Button variant="primary" icon={Rocket} disabled={deploy.isPending || pipeline.status !== 'ready' || !pipeline.config.generation.endpoint} onClick={() => deploy.mutate()}>
            {tt('deploy.deploy')}
          </Button>
        </div>
      ) : null}
      {pipeline.deployed ? (
        <div className="space-y-2">
          <p className="text-[13px]"><span className="pill-success">{tt('deploy.live')}</span> {tt('deploy.servedAs', { name })}</p>
          <CodeBox raw>{snippet}</CodeBox>
          {canWrite ? <Button onClick={() => undeploy.mutate()} disabled={undeploy.isPending}>{tt('deploy.stop')}</Button> : null}
        </div>
      ) : null}
      {!pipeline.config.generation.endpoint ? <p className="text-[12px] text-ink-500">{tt('try.noEndpoint')}</p> : null}
      <ErrorLine error={deploy.error ?? undeploy.error} />
    </Card>
  );
}

export function PipelineDetail({
  wsId,
  pipeline,
  summary,
  onBack,
}: {
  wsId: string;
  pipeline: RagPipeline;
  summary: RagSummary;
  onBack: () => void;
}) {
  const tt = useT();
  const qc = useQueryClient();
  const [section, setSection] = useState<Section>('build');
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const canWrite = summary.can_write;
  const refresh = () => void qc.invalidateQueries({ queryKey: ['ragops', wsId] });
  const rebuild = useMutation({ mutationFn: () => ragopsApi.rebuild(pipeline.id), onSuccess: refresh });
  const del = useMutation({
    mutationFn: () => ragopsApi.deletePipeline(pipeline.id),
    onSuccess: () => {
      refresh();
      onBack();
    },
  });
  const ix = pipeline.index;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" onClick={onBack}>{tt('pipeline.back')}</Button>
        <h2 className="text-lg font-semibold">{pipeline.name}</h2>
        <span className={statusPill(pipeline.status)}>{tt(`pipeline.status.${pipeline.status}`)}</span>
        {pipeline.deployed ? <span className="pill-accent">{tt('deploy.live')}</span> : null}
        <div className="ml-auto flex gap-2">
          {canWrite ? <Button icon={Pencil} onClick={() => setEditing(true)}>{tt('common.edit')}</Button> : null}
          {canWrite ? <Button icon={Trash2} onClick={() => setConfirmDelete(true)}>{tt('common.delete')}</Button> : null}
        </div>
      </div>
      {pipeline.description ? <p className="text-[13px] text-ink-600 dark:text-ink-300">{pipeline.description}</p> : null}
      <p className="text-[12px] text-ink-500">
        {tt('pipeline.indexLine', {
          backend: ix.backend ? tt(`policy.index.${ix.backend}`, { defaultValue: ix.backend }) : tt('pipeline.notBuilt'),
          model: ix.embed_model ?? '—',
          dim: ix.dim ?? '—',
          chunks: formatInteger(ix.chunks),
        })}
      </p>
      {pipeline.status === 'stale' ? (
        <div role="status" className="flex flex-wrap items-center gap-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[13px] text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-100">
          <span className="flex-1">{tt('pipeline.staleBanner')}</span>
          {canWrite ? (
            <Button icon={RefreshCw} disabled={rebuild.isPending} onClick={() => rebuild.mutate()}>
              {rebuild.isPending ? tt('pipeline.rebuilding') : tt('pipeline.rebuild')}
            </Button>
          ) : null}
        </div>
      ) : null}
      <ErrorLine error={rebuild.error} />
      <SegmentedControl<Section>
        aria-label={tt('pipeline.sections')}
        value={section}
        onChange={setSection}
        options={(['build', 'sources', 'try', 'evaluate', 'deploy'] as const).map((s) => ({ value: s, label: tt(`pipeline.section.${s}`) }))}
      />
      {section === 'build' ? (
        <>
          <DocsCard wsId={wsId} pipeline={pipeline} canWrite={canWrite} />
          {canWrite && pipeline.status !== 'stale' ? (
            <Button icon={RefreshCw} disabled={rebuild.isPending} onClick={() => rebuild.mutate()}>
              {rebuild.isPending ? tt('pipeline.rebuilding') : tt('pipeline.rebuild')}
            </Button>
          ) : null}
        </>
      ) : null}
      {section === 'sources' ? <SourcesCard wsId={wsId} pipeline={pipeline} canWrite={canWrite} /> : null}
      {section === 'try' ? <TryCard pipeline={pipeline} canAsk={summary.llm_endpoints_enabled} /> : null}
      {section === 'evaluate' ? <EvaluationPanel wsId={wsId} pipeline={pipeline} summary={summary} /> : null}
      {section === 'deploy' ? <DeployCard pipeline={pipeline} canWrite={canWrite} onChange={refresh} /> : null}
      {editing ? (
        <PipelineDialog open onClose={() => setEditing(false)} wsId={wsId} summary={summary} pipeline={pipeline} onSaved={() => setEditing(false)} />
      ) : null}
      <ConfirmDialog
        open={confirmDelete}
        title={tt('pipeline.deleteTitle')}
        body={tt('pipeline.deleteBody', { name: pipeline.name })}
        confirmLabel={tt('common.delete')}
        pending={del.isPending}
        error={del.isError ? errorMessage(del.error) : undefined}
        onConfirm={() => del.mutate()}
        onClose={() => setConfirmDelete(false)}
      />
    </div>
  );
}

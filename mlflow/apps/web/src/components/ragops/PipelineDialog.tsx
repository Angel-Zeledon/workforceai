/** Create a RAG pipeline or change its policies (chunking, embedding, index, retrieval, generation). */
import { useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi } from '@/api/ragops';
import type { RagConfig, RagPipeline, RagSummary, RerankKind, RerankPolicy } from '@/api/ragops';
import { ErrorLine, Field, inputCls, useT } from './common';

interface Props {
  open: boolean;
  onClose: () => void;
  wsId: string;
  summary: RagSummary;
  /** Present when editing. */
  pipeline?: RagPipeline;
  onSaved: (p: RagPipeline) => void;
}

const toNum = (s: string, fallback: number) => {
  const n = Number(s);
  return Number.isFinite(n) && s.trim() !== '' ? n : fallback;
};

export function PipelineDialog({ open, onClose, wsId, summary, pipeline, onSaved }: Props) {
  const tt = useT();
  const qc = useQueryClient();
  const base: RagConfig = pipeline?.config ?? summary.defaults;
  const [name, setName] = useState(pipeline?.name ?? '');
  const [description, setDescription] = useState(pipeline?.description ?? '');
  const [cfg, setCfg] = useState<RagConfig>(structuredClone(base));
  const endpoints = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId), enabled: open });
  const epOptions = [
    { value: '', label: tt('pipeline.none') },
    ...(endpoints.data ?? []).filter((e) => e.enabled).map((e) => ({ value: e.name, label: e.name })),
  ];

  const set = <S extends keyof RagConfig>(section: S, patch: Partial<RagConfig[S]>) =>
    setCfg((c) => ({ ...c, [section]: { ...c[section], ...patch } }));

  const save = useMutation({
    mutationFn: () => {
      const config = {
        ...cfg,
        embedding: { ...cfg.embedding, endpoint: cfg.embedding.kind === 'endpoint' ? cfg.embedding.endpoint : null },
        generation: {
          ...cfg.generation,
          endpoint: cfg.generation.endpoint || null,
          prompt: cfg.generation.prompt?.trim() || null,
          system: cfg.generation.system?.trim() || null,
        },
      };
      return pipeline
        ? ragopsApi.patchPipeline(pipeline.id, { description: description.trim() || null, config })
        : ragopsApi.createPipeline(wsId, { name: name.trim(), description: description.trim() || null, config });
    },
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['ragops', wsId] });
      onSaved(p);
    },
  });

  const kinds = (['none', 'hashing', 'texts', 'endpoint'] as const).map((k) => ({
    value: k,
    label: tt(k === 'endpoint' ? 'policy.embedding.endpoint_option' : `policy.embedding.${k}`),
    disabled: !summary.embedding_kinds[k],
  }));
  const ib = summary.index_backends;
  const backends = [
    { value: 'auto', label: tt('policy.index.auto') },
    { value: 'pgvector', label: tt('policy.index.pgvector'), disabled: !ib.pgvector },
    { value: 'hnswlib', label: tt('policy.index.hnswlib'), disabled: !ib.hnswlib },
    { value: 'exact', label: tt('policy.index.exact') },
  ];

  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={pipeline ? tt('pipeline.editTitle', { name: pipeline.name }) : tt('pipeline.createTitle')}
      description={pipeline ? tt('pipeline.editBody') : tt('pipeline.createBody')}
      footer={
        <>
          <Button onClick={onClose}>{tt('common.cancel')}</Button>
          <Button variant="primary" type="submit" form="ragops-pipeline-form" disabled={save.isPending || (!pipeline && !name.trim())}>
            {save.isPending ? tt('common.saving') : pipeline ? tt('common.save') : tt('pipeline.create')}
          </Button>
        </>
      }
    >
      <form id="ragops-pipeline-form" onSubmit={submit} className="space-y-5">
        {!pipeline ? (
          <Field label={tt('pipeline.name')} htmlFor="rp-name" hint={tt('pipeline.nameHint')}>
            <input id="rp-name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} maxLength={64} autoComplete="off" />
          </Field>
        ) : null}
        <Field label={tt('pipeline.description')} htmlFor="rp-desc">
          <input id="rp-desc" className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} />
        </Field>

        <fieldset className="space-y-3">
          <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('policy.chunking.title')}</legend>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={tt('policy.chunking.strategy')} htmlFor="rp-strategy" help="ragops.chunking">
              <Select
                id="rp-strategy"
                value={cfg.chunking.strategy}
                onChange={(v) => set('chunking', { strategy: v as RagConfig['chunking']['strategy'] })}
                options={summary.chunk_strategies.map((s) => ({ value: s, label: tt(`policy.chunking.${s}`) }))}
              />
            </Field>
            <Field label={tt('policy.chunking.size')} htmlFor="rp-size">
              <input id="rp-size" type="number" min={100} className={inputCls} value={cfg.chunking.size} onChange={(e) => set('chunking', { size: toNum(e.target.value, 900) })} />
            </Field>
            <Field label={tt('policy.chunking.overlap')} htmlFor="rp-overlap">
              <input id="rp-overlap" type="number" min={0} className={inputCls} value={cfg.chunking.overlap} onChange={(e) => set('chunking', { overlap: toNum(e.target.value, 0) })} />
            </Field>
          </div>
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('policy.embedding.title')}</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={tt('policy.embedding.kind')} htmlFor="rp-embed" help="ragops.embedding">
              <Select id="rp-embed" value={cfg.embedding.kind} onChange={(v) => set('embedding', { kind: v as RagConfig['embedding']['kind'] })} options={kinds} />
            </Field>
            {cfg.embedding.kind === 'endpoint' ? (
              <Field label={tt('policy.embedding.endpoint')} htmlFor="rp-embed-ep">
                <Select id="rp-embed-ep" value={cfg.embedding.endpoint ?? ''} onChange={(v) => set('embedding', { endpoint: v || null })} options={epOptions} />
              </Field>
            ) : null}
          </div>
          {cfg.embedding.kind === 'hashing' ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{tt('policy.embedding.hashingNote')}</p> : null}
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('policy.index.title')}</legend>
          <Field label={tt('policy.index.backend')} htmlFor="rp-index" help="ragops.index" hint={tt('policy.index.available', { pg: ib.pgvector ? tt('common.yes') : tt('common.no'), hnsw: ib.hnswlib ? tt('common.yes') : tt('common.no') })}>
            <Select id="rp-index" value={cfg.index.backend} onChange={(v) => set('index', { backend: v as RagConfig['index']['backend'] })} options={backends} />
          </Field>
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('policy.retrieval.title')}</legend>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={tt('policy.retrieval.mode')} htmlFor="rp-mode">
              <Select id="rp-mode" value={cfg.retrieval.mode} onChange={(v) => set('retrieval', { mode: v as RagConfig['retrieval']['mode'] })} options={summary.retrieval_modes.map((m) => ({ value: m, label: tt(`policy.retrieval.${m}`) }))} />
            </Field>
            <Field label={tt('policy.retrieval.topK')} htmlFor="rp-topk">
              <input id="rp-topk" type="number" min={1} max={20} className={inputCls} value={cfg.retrieval.top_k} onChange={(e) => set('retrieval', { top_k: toNum(e.target.value, 5) })} />
            </Field>
            <Field label={tt('policy.retrieval.rerank')} htmlFor="rp-rerank" help="ragops.rerank">
              <Select
                id="rp-rerank"
                value={cfg.retrieval.rerank?.kind ?? 'none'}
                onChange={(v) => set('retrieval', { rerank: { endpoint: null, model: null, top_n: 20, ...cfg.retrieval.rerank, kind: v as RerankKind } })}
                options={(summary.rerank_kinds ?? ['none']).map((k) => ({ value: k, label: tt(`policy.rerank.${k}`) }))}
              />
            </Field>
            {cfg.retrieval.rerank?.kind === 'endpoint' ? (
              <Field label={tt('policy.rerank.endpoint_label')} htmlFor="rp-rerank-ep" help="ragops.rerank">
                <Select
                  id="rp-rerank-ep"
                  value={cfg.retrieval.rerank.endpoint ?? ''}
                  onChange={(v) => set('retrieval', { rerank: { ...(cfg.retrieval.rerank as RerankPolicy), endpoint: v || null } })}
                  options={epOptions}
                />
              </Field>
            ) : null}
            {cfg.retrieval.rerank && cfg.retrieval.rerank.kind !== 'none' ? (
              <Field label={tt('policy.rerank.topN')} htmlFor="rp-rerank-n" help="ragops.rerank">
                <input
                  id="rp-rerank-n"
                  type="number"
                  min={2}
                  max={50}
                  className={inputCls}
                  value={cfg.retrieval.rerank.top_n}
                  onChange={(e) => set('retrieval', { rerank: { ...(cfg.retrieval.rerank as RerankPolicy), top_n: toNum(e.target.value, 20) } })}
                />
              </Field>
            ) : null}
            <Field label={tt('policy.retrieval.minScore')} htmlFor="rp-min">
              <input id="rp-min" type="number" step="0.01" min={0} className={inputCls} value={cfg.retrieval.min_score ?? ''} onChange={(e) => set('retrieval', { min_score: e.target.value === '' ? null : toNum(e.target.value, 0) })} />
            </Field>
          </div>
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('policy.generation.title')}</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={tt('policy.generation.endpoint')} htmlFor="rp-gen" hint={tt('policy.generation.endpointHint')}>
              <Select id="rp-gen" value={cfg.generation.endpoint ?? ''} onChange={(v) => set('generation', { endpoint: v || null })} options={epOptions} />
            </Field>
            <Field label={tt('policy.generation.prompt')} htmlFor="rp-prompt" hint={tt('policy.generation.promptHint')}>
              <input id="rp-prompt" className={inputCls} value={cfg.generation.prompt ?? ''} onChange={(e) => set('generation', { prompt: e.target.value })} placeholder="rag-answer:production" />
            </Field>
          </div>
          <Field label={tt('policy.generation.system')} htmlFor="rp-system">
            <textarea id="rp-system" rows={2} className={inputCls} value={cfg.generation.system ?? ''} onChange={(e) => set('generation', { system: e.target.value })} />
          </Field>
        </fieldset>

        {pipeline ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{tt('pipeline.rebuildNote')}</p> : null}
        <ErrorLine error={save.error} />
      </form>
    </Dialog>
  );
}

/** Business glossary: one agreed meaning per word, linked to the columns, datasets and metrics it defines. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BookText } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { catalogApi } from '@/api/catalog';
import type { Term } from '@/api/catalog';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ErrorLine, Field, Section, inputCls } from './common';
import { useC, useDebounced } from './helpers';

function TermForm({ wsId, term, canWrite, onDone }: { wsId: string; term: Term | null; canWrite: boolean; onDone: (t: Term | null) => void }) {
  const c = useC();
  const [name, setName] = useState(term?.name ?? '');
  const [definition, setDefinition] = useState(term?.definition ?? '');
  const [synonyms, setSynonyms] = useState((term?.synonyms ?? []).join(', '));
  const [status, setStatus] = useState<'draft' | 'approved'>(term?.status ?? 'draft');
  useEffect(() => {
    setName(term?.name ?? '');
    setDefinition(term?.definition ?? '');
    setSynonyms((term?.synonyms ?? []).join(', '));
    setStatus(term?.status ?? 'draft');
  }, [term?.id, term?.name, term?.definition, term?.status, term?.synonyms]);
  const body = { name, definition, synonyms: synonyms.split(',').map((x) => x.trim()).filter(Boolean), status };
  const save = useMutation({
    mutationFn: () => (term ? catalogApi.updateTerm(term.id, body) : catalogApi.createTerm(wsId, body)),
    onSuccess: (t) => onDone(t),
  });
  return (
    <div className="space-y-3">
      <Field label={c('glossary.name')} htmlFor="term-name" help="catalog.termName">
        <input id="term-name" className={inputCls} value={name} maxLength={128} disabled={!canWrite} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={c('glossary.definition')} htmlFor="term-definition" help="catalog.termDefinition">
        <textarea id="term-definition" className={`${inputCls} min-h-[5rem]`} value={definition} maxLength={4000} disabled={!canWrite} onChange={(e) => setDefinition(e.target.value)} />
      </Field>
      <Field label={c('glossary.synonyms')} htmlFor="term-synonyms" help="catalog.termSynonyms" hint={c('glossary.synonymsHint')}>
        <input id="term-synonyms" className={inputCls} value={synonyms} disabled={!canWrite} onChange={(e) => setSynonyms(e.target.value)} />
      </Field>
      <Field label={c('glossary.status')} htmlFor="term-status" help="catalog.termStatus">
        <Select
          id="term-status"
          value={status}
          disabled={!canWrite}
          onChange={(v) => setStatus(v as 'draft' | 'approved')}
          options={[
            { value: 'draft', label: c('glossary.draft') },
            { value: 'approved', label: c('glossary.approved') },
          ]}
        />
      </Field>
      <ErrorLine error={save.error} />
      {canWrite ? (
        <Button variant="primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
          {c(term ? 'glossary.save' : 'glossary.create')}
        </Button>
      ) : null}
    </div>
  );
}

function TermDetail({ wsId, id, canWrite, onGone }: { wsId: string; id: string; canWrite: boolean; onGone: () => void }) {
  const c = useC();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['catalog', 'term', id], queryFn: () => catalogApi.term(id) });
  const datasets = useQuery({ queryKey: ['catalog', wsId, 'pick'], queryFn: () => catalogApi.list(wsId, { limit: 200 }), enabled: canWrite });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['catalog'] });
  const link = useMutation({ mutationFn: (ds: string) => catalogApi.linkTerm(id, 'dataset', ds), onSuccess: refresh });
  const unlink = useMutation({ mutationFn: (t: { kind: 'column' | 'dataset' | 'metric'; id: string }) => catalogApi.unlinkTerm(id, t.kind, t.id), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: () => catalogApi.deleteTerm(id),
    onSuccess: () => {
      refresh();
      onGone();
    },
  });
  const t = q.data;
  if (!t) return <ErrorLine error={q.error} />;
  const have = new Set((t.targets ?? []).filter((x) => x.kind === 'dataset').map((x) => x.id));
  return (
    <div className="space-y-4">
      <TermForm wsId={wsId} term={t} canWrite={canWrite} onDone={refresh} />
      <Section title={c('glossary.defines')} help="catalog.termTargets">
        {(t.targets ?? []).length === 0 ? <p className="text-[13px] text-ink-500">{c('glossary.noTargets')}</p> : null}
        <ul className="space-y-1">
          {(t.targets ?? []).map((x) => (
            <li key={`${x.kind}:${x.id}`} className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="pill-neutral">{c(`glossary.kind.${x.kind}`)}</span>
              {x.data_source_id ? (
                <Link to={`/workspaces/${wsId}/catalog?asset=${x.data_source_id}`} className="text-accent-600 hover:underline dark:text-accent-400">
                  {x.label}
                </Link>
              ) : (
                <span>{x.label}</span>
              )}
              {canWrite ? (
                <button type="button" className="text-[12px] text-ink-500 hover:text-red-600" aria-label={c('glossary.unlinkTarget', { name: x.label })} onClick={() => unlink.mutate(x)}>
                  ×
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        {canWrite ? (
          <Select
            aria-label={c('glossary.linkDataset')}
            value=""
            options={[{ value: '', label: c('glossary.linkDataset') }, ...(datasets.data?.items ?? []).filter((d) => !have.has(d.id)).map((d) => ({ value: d.id, label: d.name }))]}
            onChange={(v) => v && link.mutate(v)}
          />
        ) : null}
        <p className="text-[12px] text-ink-500">{c('glossary.columnsHint')}</p>
        <ErrorLine error={link.error ?? unlink.error} />
      </Section>
      {canWrite ? (
        <Button variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate()}>
          {c('glossary.delete')}
        </Button>
      ) : null}
      <ErrorLine error={remove.error} />
    </div>
  );
}

export function GlossaryTab({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const c = useC();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const selected = params.get('term');
  const [q, setQ] = useState('');
  const dq = useDebounced(q.trim());
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: ['catalog', wsId, 'terms', dq], queryFn: () => catalogApi.terms(wsId, dq || undefined) });
  const usage = useQuery({ queryKey: ['catalog', wsId, 'limits'], queryFn: () => catalogApi.limits(wsId) });
  const pick = (id: string | null) => {
    const p = new URLSearchParams(params);
    if (id) p.set('term', id);
    else p.delete('term');
    setParams(p, { replace: true });
    setCreating(false);
  };
  const items = list.data?.items ?? [];
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <div className="space-y-3">
        <div className="space-y-1">
          <div className="flex items-center gap-1.5">
            <label htmlFor="glossary-search" className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
              {c('glossary.search')}
            </label>
            <HelpTip id="catalog.glossary" />
          </div>
          <input id="glossary-search" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        {canWrite ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              disabled={usage.data?.terms_max != null && usage.data.terms >= usage.data.terms_max}
              onClick={() => {
                pick(null);
                setCreating(true);
              }}
            >
              {c('glossary.new')}
            </Button>
            {usage.data?.terms_max != null ? (
              <span className="text-[12px] text-ink-500">{c('glossary.quota', { used: usage.data.terms, max: usage.data.terms_max })}</span>
            ) : null}
          </div>
        ) : null}
        <ErrorLine error={list.error} />
        {items.length === 0 && !list.isLoading ? <EmptyState icon={BookText} title={c('glossary.emptyTitle')} description={c('glossary.empty')} /> : null}
        <ul className="space-y-1.5">
          {items.map((t) => (
            <li key={t.id}>
              <button
                type="button"
                onClick={() => pick(t.id)}
                aria-current={t.id === selected ? 'true' : undefined}
                className={`w-full rounded-lg border px-3 py-2 text-left hover:bg-ink-50 dark:hover:bg-ink-800 ${t.id === selected ? 'border-accent-500' : 'border-ink-200 dark:border-ink-700'}`}
              >
                <span className="text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">{t.name}</span>{' '}
                <span className={t.status === 'approved' ? 'pill-success' : 'pill-neutral'}>{c(`glossary.${t.status}`)}</span>
                {t.definition ? <p className="line-clamp-2 text-[12.5px] text-ink-600 dark:text-ink-300">{t.definition}</p> : null}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div>
        {creating ? (
          <Section title={c('glossary.new')} help="catalog.glossary">
            <TermForm
              wsId={wsId}
              term={null}
              canWrite={canWrite}
              onDone={(t) => {
                void qc.invalidateQueries({ queryKey: ['catalog'] });
                if (t) pick(t.id);
              }}
            />
          </Section>
        ) : selected ? (
          <TermDetail wsId={wsId} id={selected} canWrite={canWrite} onGone={() => pick(null)} />
        ) : (
          <p className="text-[13px] text-ink-500">{c('glossary.pick')}</p>
        )}
      </div>
    </div>
  );
}

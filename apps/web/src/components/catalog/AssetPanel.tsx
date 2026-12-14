/** Everything the catalog says about one dataset: notes, trust, columns, glossary, usage, lineage. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { catalogApi, splitTags } from '@/api/catalog';
import type { CatalogDetail } from '@/api/catalog';
import { membersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatNumber } from '@/i18n/format';
import { currentLanguage } from '@/i18n';
import { CertBadge, ErrorLine, Field, FreshnessBadge, ScoreBadge, Section, SensitivityBadge, inputCls } from './common';
import { LineageSidePanel } from '@/components/lineage/LineageSidePanel';
import { ColumnsTable } from './ColumnsTable';
import { SuggestionsCard } from './SuggestionsCard';
import { docPercent, partShare, useC } from './helpers';

const NONE = '';

export function TrustPanel({ d }: { d: CatalogDetail }) {
  const c = useC();
  return (
    <Section title={c('trust.title')} help="catalog.trustScore">
      <div className="flex flex-wrap items-center gap-2">
        <ScoreBadge score={d.quality.score} />
        <FreshnessBadge value={d.freshness} />
        {d.contract?.status ? <span className={d.contract.status === 'ok' ? 'pill-success' : 'pill-danger'}>{c(`trust.contract.${d.contract.status}`)}</span> : null}
        {!d.has_contract ? <span className="pill-neutral">{c('trust.contract.none')}</span> : null}
      </div>
      <ul className="space-y-1.5">
        {d.quality.parts.map((p) => (
          <li key={p.key} className="text-[12.5px]">
            <div className="flex justify-between text-ink-700 dark:text-ink-200">
              <span>{c(`trust.part.${p.key}`)}</span>
              <span className="tabular-nums text-ink-500">
                {formatNumber(p.points, { maximumFractionDigits: 1 })} / {formatNumber(p.max)}
              </span>
            </div>
            <div className="mt-0.5 h-1.5 rounded bg-ink-100 dark:bg-ink-800" role="presentation">
              <div className="h-1.5 rounded bg-accent-500" style={{ width: `${Math.round(partShare(p) * 100)}%` }} />
            </div>
            <p className="mt-0.5 text-[11.5px] text-ink-500">{c(`trust.hint.${p.hint}`, { defaultValue: '' })}</p>
          </li>
        ))}
      </ul>
      {d.freshness.as_of ? (
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
          {c('trust.asOf', { when: formatDateTime(d.freshness.as_of) })}
          {d.freshness.sla_hours != null ? ` · ${c('trust.sla', { hours: d.freshness.sla_hours })}` : ''}
        </p>
      ) : null}
      {d.contract?.violations.length ? (
        <ul className="list-disc space-y-0.5 pl-5 text-[12.5px] text-red-700 dark:text-red-300">
          {d.contract.violations.map((v, i) => (
            <li key={i}>{currentLanguage() === 'es' && v.message_es ? v.message_es : v.message}</li>
          ))}
        </ul>
      ) : null}
    </Section>
  );
}

function UsagePanel({ wsId, d }: { wsId: string; d: CatalogDetail }) {
  const c = useC();
  const consumers = d.consumers;
  const rows = consumers ? Object.entries(consumers.downstream).filter(([k]) => k !== 'dataset_version') : [];
  return (
    <Section title={c('usage.title')} help="catalog.usage">
      <p className="text-[13px] text-ink-700 dark:text-ink-200">
        {c('usage.views', { views: d.usage.views, viewers: d.usage.viewers })}
        {d.usage.last_viewed_on ? ` · ${c('usage.last', { day: d.usage.last_viewed_on })}` : ''}
      </p>
      {consumers === undefined || consumers === null ? (
        <p className="text-[12.5px] text-ink-500">{c('usage.noLineage')}</p>
      ) : rows.length === 0 ? (
        <p className="text-[12.5px] text-ink-500">{c('usage.noConsumers')}</p>
      ) : (
        <div className="space-y-2">
          <p className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">{c('usage.consumers', { count: consumers.total })}</p>
          {rows.map(([kind, items]) => (
            <div key={kind} className="text-[12.5px]">
              <span className="text-ink-500">{c('usage.kind', { kind, defaultValue: kind })}</span>{' '}
              {items.slice(0, 6).map((it, i) => (
                <span key={it.id}>
                  {i > 0 ? ', ' : ''}
                  {it.url ? (
                    <Link to={it.url} className="text-accent-600 hover:underline dark:text-accent-400">
                      {it.label}
                    </Link>
                  ) : (
                    it.label
                  )}
                </span>
              ))}
              {items.length > 6 ? ` +${items.length - 6}` : ''}
            </div>
          ))}
        </div>
      )}
      <Link to={`/workspaces/${wsId}/models?tab=lineage&node=data_source:${d.id}`} className="inline-block text-[12.5px] text-accent-600 hover:underline dark:text-accent-400">
        {c('usage.openLineage')}
      </Link>
    </Section>
  );
}

function CertificationBar({ d, onChanged }: { d: CatalogDetail; onChanged: () => void }) {
  const c = useC();
  const [note, setNote] = useState('');
  const [replacement, setReplacement] = useState(NONE);
  const [mode, setMode] = useState<'certify' | 'deprecate' | null>(null);
  const others = useQuery({
    queryKey: ['catalog', d.workspace_id, 'pick', d.id],
    queryFn: () => catalogApi.list(d.workspace_id, { limit: 200 }),
    enabled: mode === 'deprecate',
  });
  const done = () => {
    setMode(null);
    setNote('');
    setReplacement(NONE);
    onChanged();
  };
  const certify = useMutation({ mutationFn: () => catalogApi.certify(d.id, note), onSuccess: done });
  const deprecate = useMutation({ mutationFn: () => catalogApi.deprecate(d.id, { note, replaced_by_id: replacement || null }), onSuccess: done });
  const clear = useMutation({ mutationFn: () => catalogApi.uncertify(d.id), onSuccess: done });
  const det = d.certification_detail;
  return (
    <div className="space-y-2" data-testid="certification">
      <div className="flex flex-wrap items-center gap-2">
        <CertBadge value={d.certification} />
        <HelpTip id="catalog.certification" />
        {d.certification === 'certified' && det.certified_by ? (
          <span className="text-[12.5px] text-ink-600 dark:text-ink-300">
            {c('cert.by', { name: det.certified_by.name, when: formatDateTime(det.certified_at) })}
          </span>
        ) : null}
        {d.certification === 'deprecated' && det.replaced_by ? (
          <span className="text-[12.5px] text-ink-600 dark:text-ink-300">
            {c('cert.useInstead')}{' '}
            <Link to={`/workspaces/${d.workspace_id}/catalog?asset=${det.replaced_by.id}`} className="text-accent-600 hover:underline dark:text-accent-400">
              {det.replaced_by.name}
            </Link>
          </span>
        ) : null}
      </div>
      {(det.note && d.certification === 'certified') || (det.deprecation_note && d.certification === 'deprecated') ? (
        <p className="text-[12.5px] italic text-ink-600 dark:text-ink-300">{d.certification === 'certified' ? det.note : det.deprecation_note}</p>
      ) : null}
      {d.can_certify ? (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            {d.certification !== 'certified' ? (
              <Button onClick={() => setMode(mode === 'certify' ? null : 'certify')}>{c('cert.actions.certify')}</Button>
            ) : null}
            {d.certification !== 'deprecated' ? (
              <Button onClick={() => setMode(mode === 'deprecate' ? null : 'deprecate')}>{c('cert.actions.deprecate')}</Button>
            ) : null}
            {d.certification !== 'none' ? (
              <Button variant="ghost" disabled={clear.isPending} onClick={() => clear.mutate()}>
                {c('cert.actions.clear')}
              </Button>
            ) : null}
          </div>
          {mode ? (
            <div className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
              <Field label={c('cert.note')} htmlFor="cert-note" help="catalog.certNote">
                <input id="cert-note" className={inputCls} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
              </Field>
              {mode === 'deprecate' ? (
                <Field label={c('cert.replacement')} htmlFor="cert-replacement" help="catalog.replacement">
                  <Select
                    id="cert-replacement"
                    value={replacement}
                    onChange={setReplacement}
                    options={[{ value: NONE, label: c('cert.noReplacement') }, ...(others.data?.items ?? []).filter((i) => i.id !== d.id).map((i) => ({ value: i.id, label: i.name }))]}
                  />
                </Field>
              ) : null}
              <Button variant="primary" disabled={certify.isPending || deprecate.isPending} onClick={() => (mode === 'certify' ? certify.mutate() : deprecate.mutate())}>
                {c(mode === 'certify' ? 'cert.confirmCertify' : 'cert.confirmDeprecate')}
              </Button>
            </div>
          ) : null}
          <ErrorLine error={certify.error ?? deprecate.error ?? clear.error} />
        </div>
      ) : (
        <p className="text-[12px] text-ink-500">{c('cert.onlyOwner')}</p>
      )}
    </div>
  );
}

function AboutForm({ d, canWrite, onSaved }: { d: CatalogDetail; canWrite: boolean; onSaved: () => void }) {
  const c = useC();
  const members = useQuery({ queryKey: ['members', d.workspace_id], queryFn: () => membersApi.list(d.workspace_id), retry: false });
  const [description, setDescription] = useState(d.description ?? '');
  const [owner, setOwner] = useState(d.owner?.id ?? NONE);
  const [steward, setSteward] = useState(d.steward?.id ?? NONE);
  const [tags, setTags] = useState(d.tags.join(', '));
  useEffect(() => {
    setDescription(d.description ?? '');
    setOwner(d.owner?.id ?? NONE);
    setSteward(d.steward?.id ?? NONE);
    setTags(d.tags.join(', '));
  }, [d.id, d.description, d.owner?.id, d.steward?.id, d.tags]);
  const save = useMutation({
    mutationFn: () => catalogApi.putAsset(d.id, { description: description.trim() || null, owner_id: owner || null, steward_id: steward || null, tags: splitTags(tags) }),
    onSuccess: onSaved,
  });
  const people = [{ value: NONE, label: c('about.nobody') }, ...(members.data ?? []).map((m) => ({ value: m.user_id, label: m.display_name || m.email }))];
  // A person already set stays selectable even when the member list could not be read.
  for (const p of [d.owner, d.steward]) if (p && !people.some((o) => o.value === p.id)) people.push({ value: p.id, label: p.name });

  return (
    <Section title={c('about.title')} help="catalog.about">
      <Field label={c('about.description')} htmlFor="asset-description" help="catalog.description">
        <textarea
          id="asset-description"
          className={`${inputCls} min-h-[5rem]`}
          value={description}
          maxLength={4000}
          disabled={!canWrite}
          onChange={(e) => setDescription(e.target.value)}
        />
      </Field>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label={c('about.owner')} htmlFor="asset-owner" help="catalog.owner">
          <Select id="asset-owner" value={owner} onChange={setOwner} options={people} disabled={!canWrite} />
        </Field>
        <Field label={c('about.steward')} htmlFor="asset-steward" help="catalog.steward">
          <Select id="asset-steward" value={steward} onChange={setSteward} options={people} disabled={!canWrite} />
        </Field>
      </div>
      <Field label={c('about.tags')} htmlFor="asset-tags" help="catalog.tags" hint={c('about.tagsHint')}>
        <input id="asset-tags" className={inputCls} value={tags} disabled={!canWrite} onChange={(e) => setTags(e.target.value)} />
      </Field>
      <ErrorLine error={save.error} />
      {canWrite ? (
        <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
          {c('about.save')}
        </Button>
      ) : null}
    </Section>
  );
}

function DatasetTerms({ d, canWrite }: { d: CatalogDetail; canWrite: boolean }) {
  const c = useC();
  const qc = useQueryClient();
  const terms = useQuery({ queryKey: ['catalog', d.workspace_id, 'terms'], queryFn: () => catalogApi.terms(d.workspace_id) });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['catalog'] });
  const link = useMutation({ mutationFn: (term: string) => catalogApi.linkTerm(term, 'dataset', d.id), onSuccess: refresh });
  const unlink = useMutation({ mutationFn: (term: string) => catalogApi.unlinkTerm(term, 'dataset', d.id), onSuccess: refresh });
  const free = (terms.data?.items ?? []).filter((t) => !d.terms.some((x) => x.id === t.id));
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5 text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
        {c('glossary.defines')}
        <HelpTip id="catalog.glossary" />
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {d.terms.length === 0 ? <span className="text-[12.5px] text-ink-500">{c('glossary.none')}</span> : null}
        {d.terms.map((t) => (
          <span key={t.id} className="pill-accent inline-flex items-center gap-1">
            {t.name}
            {canWrite ? (
              <button type="button" aria-label={c('glossary.unlink', { term: t.name })} onClick={() => unlink.mutate(t.id)}>
                ×
              </button>
            ) : null}
          </span>
        ))}
        {canWrite && free.length > 0 ? (
          <Select
            className="w-48"
            aria-label={c('glossary.addToDataset')}
            value=""
            options={[{ value: '', label: c('glossary.addTerm') }, ...free.map((t) => ({ value: t.id, label: t.name }))]}
            onChange={(v) => v && link.mutate(v)}
          />
        ) : null}
      </div>
      <ErrorLine error={link.error ?? unlink.error} />
    </div>
  );
}

export function AssetPanel({ wsId, dataSourceId, canWrite, track = false }: { wsId: string; dataSourceId: string; canWrite: boolean; track?: boolean }) {
  const c = useC();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['catalog', 'asset', dataSourceId],
    queryFn: () => catalogApi.detail(dataSourceId, { lineage: true, track }),
  });
  const terms = useQuery({ queryKey: ['catalog', wsId, 'terms'], queryFn: () => catalogApi.terms(wsId) });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['catalog'] });
  const d = q.data;
  if (q.isLoading) return <p className="text-[13px] text-ink-500">{c('asset.loading')}</p>;
  if (!d) return <ErrorLine error={q.error} />;
  return (
    <Card>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="h-section">{d.name}</h2>
          <SensitivityBadge value={d.sensitivity} />
          <FreshnessBadge value={d.freshness} />
          <ScoreBadge score={d.quality.score} />
          <Link to={`/workspaces/${wsId}/datasets/${d.id}`} className="ml-auto text-[12.5px] text-accent-600 hover:underline dark:text-accent-400">
            {c('asset.openDataset')}
          </Link>
        </div>
        <p className="text-[12.5px] text-ink-500">
          {c('asset.summary', { kind: d.kind, columns: d.columns, documented: docPercent(d.columns_documented, d.columns) })}
        </p>
        <CertificationBar d={d} onChanged={refresh} />
        <AboutForm d={d} canWrite={canWrite} onSaved={refresh} />
        <TrustPanel d={d} />
        <Section title={c('columns.title')} help="catalog.columns">
          <ColumnsTable dataSourceId={d.id} columns={d.columns_list} canWrite={canWrite} termOptions={(terms.data?.items ?? []).map((t) => ({ id: t.id, name: t.name }))} />
        </Section>
        <SuggestionsCard dataSourceId={d.id} canWrite={canWrite} />
        <Section title={c('glossary.title')} help="catalog.glossary">
          <DatasetTerms d={d} canWrite={canWrite} />
        </Section>
        <UsagePanel wsId={wsId} d={d} />
        <Section title={c('lineage.title')} help="catalog.lineage">
          <LineageSidePanel wsId={wsId} kind="data_source" id={d.id} />
        </Section>
      </div>
    </Card>
  );
}

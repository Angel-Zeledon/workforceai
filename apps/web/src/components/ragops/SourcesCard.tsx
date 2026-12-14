/** Document sources of a pipeline: object storage, web crawl, sitemap and REST, synced on demand or on a schedule. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CloudDownload, Eye, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { errorMessage } from '@/api/client';
import { ragopsApi } from '@/api/ragops';
import type { RagPipeline, RagSourceRow, SourceKind, SourcePreview } from '@/api/ragops';
import { formatDateTime } from '@/i18n/format';
import { ErrorLine, Field, codeText, inputCls, useT } from './common';

const OBJECT_KINDS: SourceKind[] = ['s3', 'gcs', 'azure_blob'];
const lines = (v: string) => v.split('\n').map((x) => x.trim()).filter(Boolean);

function statusTone(s: string) {
  return s === 'ok' ? 'pill-success' : s === 'failed' ? 'pill-danger' : s === 'partial' ? 'pill-warn' : 'pill-neutral';
}

function SourceDialog({ wsId, pipeline, onClose }: { wsId: string; pipeline: RagPipeline; onClose: () => void }) {
  const tt = useT();
  const qc = useQueryClient();
  const kinds = useQuery({ queryKey: ['ragops', wsId, 'source-kinds'], queryFn: () => ragopsApi.sourceKinds(wsId) });
  const [kind, setKind] = useState<SourceKind>('web');
  const [name, setName] = useState('');
  const [connection, setConnection] = useState('');
  const [secret, setSecret] = useState('');
  const [minutes, setMinutes] = useState('');
  const [prefix, setPrefix] = useState('');
  const [exts, setExts] = useState('pdf, docx, html, txt, md');
  const [urls, setUrls] = useState('');
  const [maxPages, setMaxPages] = useState('50');
  const [depth, setDepth] = useState('1');
  const [exclude, setExclude] = useState('');
  const [tags, setTags] = useState('');
  const [rest, setRest] = useState('{\n  "url": "https://api.example.com/items",\n  "items_path": "results",\n  "id_field": "id",\n  "title_field": "title",\n  "text_fields": ["body"]\n}');
  const [parseError, setParseError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => {
      let config: Record<string, unknown>;
      if (OBJECT_KINDS.includes(kind)) {
        config = { prefix, extensions: exts.split(',').map((e) => e.trim()).filter(Boolean) };
      } else if (kind === 'web') {
        config = { urls: lines(urls), max_pages: Number(maxPages) || 50, max_depth: Number(depth) || 0, exclude: lines(exclude) };
      } else if (kind === 'sitemap') {
        config = { url: urls.trim(), max_pages: Number(maxPages) || 100, exclude: lines(exclude) };
      } else {
        try {
          config = JSON.parse(rest) as Record<string, unknown>;
        } catch {
          setParseError(tt('sources.badJson'));
          return Promise.reject(new Error(tt('sources.badJson')));
        }
      }
      setParseError(null);
      const tagList = tags.split(',').map((x) => x.trim()).filter(Boolean);
      if (tagList.length) config = { ...config, tags: tagList };
      return ragopsApi.createSource(pipeline.id, {
        name: name.trim(),
        kind,
        config,
        connection_id: OBJECT_KINDS.includes(kind) ? connection || null : null,
        secret_id: !OBJECT_KINDS.includes(kind) && secret ? secret : null,
        schedule_minutes: minutes ? Number(minutes) : null,
      });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'sources', pipeline.id] });
      onClose();
    },
  });
  const k = kinds.data;
  const conns = (k?.connections ?? []).filter((c) => c.kind === kind);
  return (
    <div role="dialog" aria-modal="true" aria-label={tt('sources.add')} className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-xl space-y-3 overflow-y-auto rounded-lg bg-white p-5 dark:bg-ink-900">
        <h3 className="text-sm font-semibold">{tt('sources.add')}</h3>
        <Field label={tt('sources.kind')} htmlFor="sd-kind" help="ragops.sourceKind">
          <Select id="sd-kind" value={kind} onChange={(v) => setKind(v as SourceKind)} options={(k?.kinds ?? ['web']).map((x) => ({ value: x, label: tt(`sources.kinds.${x}`) }))} />
        </Field>
        <Field label={tt('sources.name')} htmlFor="sd-name">
          <input id="sd-name" className={inputCls} value={name} maxLength={64} onChange={(e) => setName(e.target.value)} />
        </Field>
        {OBJECT_KINDS.includes(kind) ? (
          <>
            <Field label={tt('sources.connection')} htmlFor="sd-conn" help="ragops.sourceConnection" hint={conns.length === 0 ? tt('sources.noConnection') : undefined}>
              <Select id="sd-conn" value={connection} onChange={setConnection} options={[{ value: '', label: '—' }, ...conns.map((c) => ({ value: c.id, label: c.name }))]} />
            </Field>
            <Field label={tt('sources.prefix')} htmlFor="sd-prefix" help="ragops.sourcePrefix">
              <input id="sd-prefix" className={inputCls} value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="docs/handbook/" />
            </Field>
            <Field label={tt('sources.extensions')} htmlFor="sd-exts">
              <input id="sd-exts" className={inputCls} value={exts} onChange={(e) => setExts(e.target.value)} />
            </Field>
          </>
        ) : null}
        {kind === 'web' || kind === 'sitemap' ? (
          <>
            <Field label={kind === 'web' ? tt('sources.urls') : tt('sources.sitemapUrl')} htmlFor="sd-urls" help="ragops.sourceWeb" hint={tt('sources.robotsNote')}>
              {kind === 'web' ? (
                <textarea id="sd-urls" rows={3} className={inputCls} value={urls} onChange={(e) => setUrls(e.target.value)} placeholder="https://docs.example.com/" />
              ) : (
                <input id="sd-urls" className={inputCls} value={urls} onChange={(e) => setUrls(e.target.value)} placeholder="https://example.com/sitemap.xml" />
              )}
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label={tt('sources.maxPages')} htmlFor="sd-pages" help="ragops.sourceCaps">
                <input id="sd-pages" type="number" min={1} className={inputCls} value={maxPages} onChange={(e) => setMaxPages(e.target.value)} />
              </Field>
              {kind === 'web' ? (
                <Field label={tt('sources.depth')} htmlFor="sd-depth" help="ragops.sourceCaps">
                  <input id="sd-depth" type="number" min={0} max={k?.limits.max_depth ?? 3} className={inputCls} value={depth} onChange={(e) => setDepth(e.target.value)} />
                </Field>
              ) : null}
            </div>
            <Field label={tt('sources.exclude')} htmlFor="sd-excl" help="ragops.sourceExclude">
              <textarea id="sd-excl" rows={2} className={inputCls} value={exclude} onChange={(e) => setExclude(e.target.value)} placeholder="/blog/" />
            </Field>
          </>
        ) : null}
        {kind === 'rest' ? (
          <>
            <Field label={tt('sources.restPreset')} htmlFor="sd-preset" help="ragops.sourceRest" hint={tt('sources.restNote')}>
              <Select
                id="sd-preset"
                value=""
                onChange={(v) => v && k && setRest(JSON.stringify(k.rest_presets[v].config, null, 2))}
                options={[{ value: '', label: '—' }, ...Object.entries(k?.rest_presets ?? {}).map(([id, p]) => ({ value: id, label: p.label }))]}
              />
            </Field>
            <Field label={tt('sources.restConfig')} htmlFor="sd-rest">
              <textarea id="sd-rest" rows={9} className={`${inputCls} font-mono`} value={rest} onChange={(e) => setRest(e.target.value)} spellCheck={false} />
            </Field>
          </>
        ) : null}
        {!OBJECT_KINDS.includes(kind) ? (
          <Field label={tt('sources.secret')} htmlFor="sd-secret" help="ragops.sourceSecret">
            <Select id="sd-secret" value={secret} onChange={setSecret} options={[{ value: '', label: tt('sources.noSecret') }, ...(k?.secrets ?? []).map((s) => ({ value: s.id, label: s.name }))]} />
          </Field>
        ) : null}
        <div className="grid grid-cols-2 gap-2">
          <Field label={tt('sources.schedule')} htmlFor="sd-sched" help="ragops.sourceSchedule" hint={tt('sources.scheduleHint', { min: k?.limits.min_schedule_minutes ?? 15 })}>
            <input id="sd-sched" type="number" min={k?.limits.min_schedule_minutes ?? 15} className={inputCls} value={minutes} onChange={(e) => setMinutes(e.target.value)} placeholder={tt('sources.manual')} />
          </Field>
          <Field label={tt('sources.tags')} htmlFor="sd-tags" help="ragops.sourceTags">
            <input id="sd-tags" className={inputCls} value={tags} onChange={(e) => setTags(e.target.value)} placeholder="hr, policies" />
          </Field>
        </div>
        {parseError ? <p role="alert" className="text-[13px] text-red-600">{parseError}</p> : null}
        <ErrorLine error={create.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{tt('common.cancel')}</Button>
          <Button variant="primary" disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>
            {tt('sources.create')}
          </Button>
        </div>
      </div>
    </div>
  );
}

function SourceRow({ wsId, src, canWrite }: { wsId: string; src: RagSourceRow; canWrite: boolean }) {
  const tt = useT();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [alsoDocs, setAlsoDocs] = useState(false);
  const [preview, setPreview] = useState<SourcePreview | null>(null);
  const detail = useQuery({
    queryKey: ['ragops', wsId, 'source', src.id],
    queryFn: () => ragopsApi.source(src.id),
    enabled: open,
    refetchInterval: (q) => (['queued', 'running'].includes(q.state.data?.status ?? src.status) ? 2000 : false),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['ragops', wsId] });
  };
  const sync = useMutation({ mutationFn: () => ragopsApi.syncSource(src.id), onSuccess: refresh });
  const prev = useMutation({ mutationFn: () => ragopsApi.previewSource(src.id), onSuccess: setPreview });
  const toggle = useMutation({ mutationFn: () => ragopsApi.patchSource(src.id, { enabled: !src.enabled }), onSuccess: refresh });
  const del = useMutation({
    mutationFn: () => ragopsApi.deleteSource(src.id, alsoDocs),
    onSuccess: () => {
      setRemoving(false);
      refresh();
    },
  });
  const runs = detail.data?.runs ?? [];
  const busy = src.status === 'running' || src.status === 'queued';
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <CloudDownload className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        <button type="button" className="text-[13px] font-medium underline-offset-2 hover:underline" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {src.name}
        </button>
        <span className="text-[12px] text-ink-500">{tt(`sources.kinds.${src.kind}`)}</span>
        <span className={statusTone(src.status)}>{tt(`sources.status.${src.status}`)}</span>
        {!src.enabled ? <span className="pill-neutral">{tt('sources.paused')}</span> : null}
        <span className="ml-auto text-[12px] text-ink-500">
          {src.last_sync_at ? tt('sources.lastSync', { when: formatDateTime(src.last_sync_at) }) : tt('sources.never')}
          {src.schedule_minutes ? ` · ${tt('sources.every', { min: src.schedule_minutes })}` : ''}
        </span>
        {canWrite ? (
          <>
            <Button icon={Eye} disabled={prev.isPending} onClick={() => prev.mutate()}>{tt('sources.preview')}</Button>
            <Button icon={RefreshCw} disabled={sync.isPending || busy} onClick={() => sync.mutate()}>{busy ? tt('sources.syncing') : tt('sources.sync')}</Button>
            <Button variant="ghost" aria-label={tt('sources.remove', { name: src.name })} icon={Trash2} onClick={() => setRemoving(true)} />
          </>
        ) : null}
      </div>
      {src.last_error ? <p className="text-[12px] text-red-600 dark:text-red-400">{codeText(src.last_error)}</p> : null}
      <ErrorLine error={sync.error ?? prev.error ?? toggle.error} />
      {preview ? (
        <div className="rounded-md border border-ink-200 p-2 text-[12.5px] dark:border-ink-700">
          <p className="mb-1 font-medium">{tt('sources.previewTitle', { count: preview.items.length })}{preview.truncated ? ` ${tt('sources.previewMore')}` : ''}</p>
          <ul className="space-y-0.5">
            {preview.items.map((i) => (
              <li key={i.id} className="flex gap-2">
                <span className="truncate">{i.name}</span>
                {i.skip ? <span className="text-amber-700 dark:text-amber-300">{codeText(i.skip)}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {open ? (
        <div className="space-y-2 pl-6">
          {canWrite ? (
            <label className="flex items-center gap-2 text-[12.5px]">
              <input type="checkbox" checked={src.enabled} onChange={() => toggle.mutate()} />
              {tt('sources.enabled')}
            </label>
          ) : null}
          {runs.length === 0 ? <p className="text-[12.5px] text-ink-500">{tt('sources.noRuns')}</p> : null}
          <ul className="space-y-1">
            {runs.map((r) => (
              <li key={r.id} className="text-[12.5px]">
                <span className={statusTone(r.status)}>{tt(`sources.status.${r.status}`)}</span>{' '}
                {formatDateTime(r.started_at)} · {tt(r.trigger === 'schedule' ? 'sources.byClock' : 'sources.byHand')} ·{' '}
                {tt('sources.counts', { added: r.added, updated: r.updated, unchanged: r.unchanged, removed: r.removed, failed: r.failed })}
                {r.error_code ? <span className="text-red-600 dark:text-red-400"> · {codeText(r.error_code)}</span> : null}
                {r.errors.slice(0, 3).map((e) => (
                  <span key={e.id} className="block pl-3 text-ink-500">
                    {e.id.slice(0, 80)}: {codeText(e.code)}
                  </span>
                ))}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ConfirmDialog
        open={removing}
        title={tt('sources.removeTitle')}
        body={
          <div className="space-y-2">
            <p>{tt('sources.removeBody', { name: src.name })}</p>
            <label className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={alsoDocs} onChange={(e) => setAlsoDocs(e.target.checked)} />
              {tt('sources.removeDocs')}
            </label>
          </div>
        }
        confirmLabel={tt('common.delete')}
        pending={del.isPending}
        error={del.isError ? errorMessage(del.error) : undefined}
        onConfirm={() => del.mutate()}
        onClose={() => setRemoving(false)}
      />
    </li>
  );
}

export function SourcesCard({ wsId, pipeline, canWrite }: { wsId: string; pipeline: RagPipeline; canWrite: boolean }) {
  const tt = useT();
  const [adding, setAdding] = useState(false);
  const list = useQuery({
    queryKey: ['ragops', wsId, 'sources', pipeline.id],
    queryFn: () => ragopsApi.sources(pipeline.id),
    refetchInterval: (q) => ((q.state.data ?? []).some((s) => s.status === 'running' || s.status === 'queued') ? 2500 : false),
  });
  return (
    <Card className="space-y-3 p-4">
      <div className="flex items-center gap-1.5">
        <h3 className="text-[13px] font-semibold">{tt('sources.title')}</h3>
        <HelpTip id="ragops.sources" />
        {canWrite ? (
          <Button className="ml-auto" icon={Plus} onClick={() => setAdding(true)}>
            {tt('sources.add')}
          </Button>
        ) : null}
      </div>
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{tt('sources.intro')}</p>
      {list.isSuccess && list.data.length === 0 ? <p className="text-[13px] text-ink-500">{tt('sources.empty')}</p> : null}
      <ErrorLine error={list.error} />
      <ul className="divide-y divide-ink-200 dark:divide-ink-700">
        {(list.data ?? []).map((s) => (
          <SourceRow key={s.id} wsId={wsId} src={s} canWrite={canWrite} />
        ))}
      </ul>
      {adding ? <SourceDialog wsId={wsId} pipeline={pipeline} onClose={() => setAdding(false)} /> : null}
    </Card>
  );
}

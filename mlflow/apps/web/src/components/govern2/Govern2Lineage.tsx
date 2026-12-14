import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { saveBlob } from '@/api/downloads';
import { dataSourcesApi, registryApi } from '@/api/endpoints';
import { govern2Api } from '@/api/govern2';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { StatusChip } from '@/components/deploy/StatusChip';
import { formatDateTime } from '@/i18n/format';
import { columnPaths, openLineageBlob } from './govern2.helpers';

const ERR = 'text-[12.5px] text-red-600 dark:text-red-400';

/** Column lineage of a model version, column impact, cross-workspace moves and OpenLineage export. */
export function Govern2Lineage({ wsId }: { wsId: string }) {
  return (
    <div className="space-y-8">
      <ColumnLineageSection wsId={wsId} />
      <ColumnImpactSection wsId={wsId} />
      <CrossWorkspaceSection wsId={wsId} />
      <OpenLineageSection wsId={wsId} />
    </div>
  );
}

function ColumnLineageSection({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const models = useQuery({ queryKey: ['registered-models', wsId], queryFn: () => registryApi.list(wsId) });
  const [modelId, setModelId] = useState('');
  const [versionId, setVersionId] = useState('');
  const mid = modelId || models.data?.[0]?.id || '';
  const versions = useQuery({
    queryKey: ['registered-models', 'versions', mid],
    queryFn: () => registryApi.versions(mid),
    enabled: !!mid,
  });
  const vid = versionId || versions.data?.[0]?.id || '';
  const [shown, setShown] = useState<{ m: string; v: string } | null>(null);
  const lineage = useQuery({
    queryKey: ['column-lineage', shown?.m, shown?.v],
    queryFn: () => govern2Api.lineage.version(shown!.m, shown!.v),
    enabled: !!shown,
    retry: false,
  });
  const rows = lineage.data ? columnPaths(lineage.data) : [];

  return (
    <section aria-labelledby="g2-col-lineage" className="space-y-3">
      <div>
        <h2 id="g2-col-lineage" className="h-section">{t('govern2.lineage.columnTitle')}</h2>
        <p className="text-sm text-ink-500">{t('govern2.lineage.columnSubtitle')}</p>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <div>
          <label className="field" htmlFor="g2-cl-model">{t('govern2.lineage.model')}</label>
          <Select
            id="g2-cl-model"
            className="w-56"
            options={(models.data ?? []).map((m) => ({ value: m.id, label: m.name }))}
            value={mid}
            onChange={(v) => { setModelId(v); setVersionId(''); setShown(null); }}
          />
        </div>
        <div>
          <label className="field" htmlFor="g2-cl-version">{t('govern2.lineage.version')}</label>
          <Select
            id="g2-cl-version"
            className="w-32"
            options={(versions.data ?? []).map((v) => ({ value: v.id, label: `v${v.version}` }))}
            value={vid}
            onChange={(v) => { setVersionId(v); setShown(null); }}
          />
        </div>
        <Button variant="primary" disabled={!mid || !vid} onClick={() => setShown({ m: mid, v: vid })}>
          {t('govern2.lineage.load')}
        </Button>
      </div>
      {lineage.isLoading && <p className="text-sm text-ink-500">{t('govern2.lineage.loading')}</p>}
      {lineage.error && <p role="alert" className={ERR}>{errorMessage(lineage.error)}</p>}
      {lineage.data && (
        <div className="space-y-2">
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-left text-[13px]">
              <thead className="text-xs text-ink-500">
                <tr>
                  <th scope="col" className="px-3 py-2">{t('govern2.lineage.col.column')}</th>
                  <th scope="col" className="px-3 py-2">{t('govern2.lineage.col.type')}</th>
                  <th scope="col" className="px-3 py-2">{t('govern2.lineage.col.steps')}</th>
                  <th scope="col" className="px-3 py-2">{t('govern2.lineage.col.reaches')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.column} className="border-t border-[#ececef] dark:border-ink-800">
                    <td className="px-3 py-2 font-mono">{r.column}</td>
                    <td className="px-3 py-2">{r.dtype ?? ''}</td>
                    <td className="px-3 py-2">{r.steps.length ? r.steps.join(' → ') : t('govern2.lineage.noSteps')}</td>
                    <td className="px-3 py-2">
                      {r.isTarget ? (
                        <StatusChip tone="accent">{t('govern2.lineage.targetRow')}</StatusChip>
                      ) : (
                        <StatusChip tone={r.reachesModel ? 'success' : 'warn'}>
                          {r.reachesModel ? t('govern2.lineage.reachesYes') : t('govern2.lineage.reachesNo')}
                        </StatusChip>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {lineage.data.target && <p className="text-xs text-ink-500">{t('govern2.lineage.target', { name: lineage.data.target })}</p>}
          {lineage.data.inputs.length > 0 && <p className="text-xs text-ink-500">{t('govern2.lineage.inputs', { list: lineage.data.inputs.join(', ') })}</p>}
          {lineage.data.dropped.length > 0 && <p className="text-xs text-ink-500">{t('govern2.lineage.dropped', { list: lineage.data.dropped.join(', ') })}</p>}
          {lineage.data.notes.map((n) => (
            <p key={n} className="text-xs text-ink-500">{t(`govern2.lineage.notes.${n}`, { defaultValue: t('govern2.lineage.noteOther', { note: n }) })}</p>
          ))}
        </div>
      )}
    </section>
  );
}

function ColumnImpactSection({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const [sourceId, setSourceId] = useState('');
  const [column, setColumn] = useState('');
  const sid = sourceId || sources.data?.[0]?.id || '';
  const impact = useMutation({ mutationFn: () => govern2Api.lineage.columnImpact(wsId, sid, column.trim()) });
  const d = impact.data;
  const empty = d && d.specs.length + d.models.length + d.deployments.length === 0;

  return (
    <section aria-labelledby="g2-impact" className="space-y-3">
      <div>
        <h2 id="g2-impact" className="h-section">{t('govern2.lineage.impactTitle')}</h2>
        <p className="text-sm text-ink-500">{t('govern2.lineage.impactHelp')}</p>
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (sid && column.trim()) impact.mutate();
        }}
      >
        <div>
          <label className="field" htmlFor="g2-ci-source">{t('govern2.lineage.dataSource')}</label>
          <Select id="g2-ci-source" className="w-56" options={(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))} value={sid} onChange={setSourceId} />
        </div>
        <div>
          <label className="field" htmlFor="g2-ci-column">{t('govern2.lineage.column')}</label>
          <input id="g2-ci-column" className="input w-48" value={column} onChange={(e) => setColumn(e.target.value)} />
        </div>
        <Button type="submit" disabled={!sid || !column.trim() || impact.isPending}>{t('govern2.lineage.impactRun')}</Button>
      </form>
      {impact.error && <p role="alert" className={ERR}>{errorMessage(impact.error)}</p>}
      {empty && <p className="text-sm text-ink-500">{t('govern2.lineage.impactNone')}</p>}
      {d && !empty && (
        <dl className="grid gap-3 md:grid-cols-3 text-[13px]">
          <div>
            <dt className="font-medium">{t('govern2.lineage.impactSpecs')}</dt>
            {d.specs.map((s) => <dd key={s.id}>{s.name} v{s.version}</dd>)}
          </div>
          <div>
            <dt className="font-medium">{t('govern2.lineage.impactModels')}</dt>
            {d.models.map((m) => <dd key={m.version_id}>{m.model} v{m.version}</dd>)}
          </div>
          <div>
            <dt className="font-medium">{t('govern2.lineage.impactDeployments')}</dt>
            {d.deployments.map((x) => <dd key={x.id}>/{x.slug}</dd>)}
          </div>
        </dl>
      )}
    </section>
  );
}

function CrossWorkspaceSection({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const cross = useQuery({ queryKey: ['lineage-cross', wsId], queryFn: () => govern2Api.lineage.crossWorkspace(wsId), retry: false });
  const edges = cross.data?.edges ?? [];
  return (
    <section aria-labelledby="g2-cross" className="space-y-3">
      <h2 id="g2-cross" className="h-section">{t('govern2.lineage.crossTitle')}</h2>
      {cross.error && <p role="alert" className={ERR}>{errorMessage(cross.error)}</p>}
      {cross.data && edges.length === 0 && <p className="text-sm text-ink-500">{t('govern2.lineage.crossEmpty')}</p>}
      {edges.length > 0 && (
        <ul className="space-y-1.5">
          {edges.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-[#ececef] bg-white px-3.5 py-2 text-[13px] dark:border-ink-800 dark:bg-ink-900">
              <StatusChip tone="neutral" icon={null}>{e.direction === 'in' ? t('govern2.lineage.crossIn') : t('govern2.lineage.crossOut')}</StatusChip>
              <span>
                {e.peer_workspace_name ?? (e.peer_kind === 'installation' ? t(`govern2.transfers.peer.installation`) : t('govern2.lineage.crossHidden'))}
                {e.peer_model_name ? ` · ${e.peer_model_name}${e.peer_version != null ? ` v${e.peer_version}` : ''}` : ''}
              </span>
              {e.at && <span className="ml-auto text-xs text-ink-500">{formatDateTime(e.at)}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function OpenLineageSection({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const [open, setOpen] = useState(false);
  const download = useMutation({
    mutationFn: async () => saveBlob(openLineageBlob(await govern2Api.lineage.openlineage(wsId)), 'openlineage.json'),
  });
  return (
    <section aria-labelledby="g2-ol" className="space-y-3">
      <div>
        <h2 id="g2-ol" className="h-section">{t('govern2.lineage.openTitle')}</h2>
        <p className="text-sm text-ink-500">{t('govern2.lineage.openSubtitle')}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button disabled={download.isPending} onClick={() => download.mutate()}>{t('govern2.lineage.download')}</Button>
        <Button onClick={() => setOpen(true)}>{t('govern2.lineage.emit')}</Button>
      </div>
      {download.error && <p role="alert" className={ERR}>{t('govern2.lineage.downloadFailed')} {errorMessage(download.error)}</p>}
      {open && <EmitDialog wsId={wsId} onClose={() => setOpen(false)} />}
    </section>
  );
}

function EmitDialog({ wsId, onClose }: { wsId: string; onClose: () => void }) {
  const { t } = useTranslation('models');
  const [url, setUrl] = useState('');
  const [key, setKey] = useState('');
  const emit = useMutation({ mutationFn: () => govern2Api.lineage.emit(wsId, { url: url.trim(), api_key: key.trim() || null }) });
  const r = emit.data;
  return (
    <Dialog
      open
      onClose={onClose}
      size="md"
      title={t('govern2.lineage.emitTitle')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t('actions.close', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!/^https?:\/\/\S+$/i.test(url.trim()) || emit.isPending} onClick={() => emit.mutate()}>
            {t('govern2.lineage.emitSend')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <label className="field" htmlFor="g2-emit-url">{t('govern2.lineage.collectorUrl')}</label>
          <input id="g2-emit-url" className="input" value={url} onChange={(e) => setUrl(e.target.value)} />
        </div>
        <div>
          <label className="field" htmlFor="g2-emit-key">{t('govern2.lineage.apiKey')}</label>
          <input id="g2-emit-key" type="password" autoComplete="off" className="input" value={key} onChange={(e) => setKey(e.target.value)} />
        </div>
        {emit.error && <p role="alert" className={ERR}>{errorMessage(emit.error)}</p>}
        {r && (
          <p role="status" className="text-sm">
            {r.failed > 0
              ? t('govern2.lineage.emitFailed', { failed: r.failed, error: r.error ?? '' })
              : t('govern2.lineage.emitDone', { sent: r.sent, events: r.events })}
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** The pipelines of a workspace; a pipeline opens at `?pipeline=<id>`. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Database, Plus } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { ragopsApi } from '@/api/ragops';
import type { RagSummary } from '@/api/ragops';
import { formatInteger } from '@/i18n/format';
import { ErrorLine, useT } from './common';
import { PipelineDetail, statusPill } from './PipelineDetail';
import { PipelineDialog } from './PipelineDialog';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export function PipelinesTab({ wsId, summary }: { wsId: string; summary: RagSummary }) {
  const tt = useT();
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const list = useQuery({ queryKey: ['ragops', wsId, 'pipelines'], queryFn: () => ragopsApi.pipelines(wsId) });
  const openId = params.get('pipeline');
  const open = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set('pipeline', id);
        else next.delete('pipeline');
        return next;
      },
      { replace: false },
    );
  const current = list.data?.find((p) => p.id === openId);
  if (current) return <PipelineDetail wsId={wsId} pipeline={current} summary={summary} onBack={() => open(null)} />;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('pipelines.intro')}</p>
          <HelpTip id="ragops.pipeline" />
        </div>
        {summary.can_write ? (
          <Button variant="primary" icon={Plus} onClick={() => setCreating(true)}>
            {tt('pipeline.create')}
          </Button>
        ) : null}
      </div>
      <p className="text-[12px] text-ink-500">
        {tt('pipelines.cap', { used: list.data?.length ?? 0, max: summary.caps.pipelines })}
      </p>
      <ErrorLine error={list.error} />
      {list.isSuccess && list.data.length === 0 ? (
        <EmptyState icon={Database} title={tt('pipelines.emptyTitle')} description={tt('pipelines.emptyBody')} extra={<EmptyNext wsId={wsId} />} />
      ) : (
        <ul className="divide-y divide-ink-200 rounded-lg border border-ink-200 dark:divide-ink-700 dark:border-ink-700">
          {list.data?.map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => open(p.id)} className="flex w-full flex-wrap items-center gap-3 px-3 py-2.5 text-left hover:bg-ink-50 dark:hover:bg-ink-800/50">
                <span className="text-[13.5px] font-medium">{p.name}</span>
                <span className={statusPill(p.status)}>{tt(`pipeline.status.${p.status}`)}</span>
                {p.deployed ? <span className="pill-accent">{tt('deploy.live')}</span> : null}
                <span className="ml-auto text-[12px] text-ink-500">
                  {tt('docs.count', { docs: formatInteger(p.index.documents), chunks: formatInteger(p.index.chunks) })}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {creating ? (
        <PipelineDialog
          open
          onClose={() => setCreating(false)}
          wsId={wsId}
          summary={summary}
          onSaved={(p) => {
            setCreating(false);
            open(p.id);
          }}
        />
      ) : null}
    </div>
  );
}

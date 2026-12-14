/** Pods of a runtime that runs on a compute pool, and the last lines of their logs (admins). */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { RefreshCw, ScrollText } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { fleetApi, type FleetPod, type PodScope } from '@/api/fleet';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';
import { HINT } from './fleetUi';

export function PodLogsPanel({ wsId, scope, id }: { wsId: string; scope: PodScope; id: string }) {
  const { t } = useTranslation('deploy');
  const pods = useQuery({
    queryKey: ['fleet-pods', wsId, scope, id],
    queryFn: () => fleetApi.pods(wsId, scope, id),
    retry: false,
  });
  const [picked, setPicked] = useState<string | null>(null);
  const [container, setContainer] = useState('');
  const [tail, setTail] = useState('200');
  const [previous, setPrevious] = useState(false);
  const items = pods.data?.items ?? [];
  const pod = items.find((p) => p.name === picked) ?? items[0] ?? null;
  const logs = useMutation({
    mutationFn: (p: FleetPod) =>
      fleetApi.podLogs(wsId, p.name, {
        scope,
        id,
        tail: Number(tail) || 200,
        container: container || undefined,
        previous: previous || undefined,
      }),
  });

  return (
    <section className="space-y-2" aria-label={t('fleet.pods.title')} data-testid="pod-logs">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
          <ScrollText size={14} aria-hidden className="text-ink-500" />
          <WithHelp id="deploy.podLogs">{t('fleet.pods.title')}</WithHelp>
        </h4>
        <Button variant="ghost" icon={RefreshCw} onClick={() => void pods.refetch()} disabled={pods.isFetching}>
          {t('fleet.pods.refresh')}
        </Button>
      </div>
      {pods.isLoading && <p className={HINT}>{t('states.loading', { ns: 'common' })}</p>}
      {pods.error && <p className="error">{errorMessage(pods.error)}</p>}
      {pods.data && items.length === 0 && <p className={HINT}>{t('fleet.pods.none')}</p>}
      {items.length > 0 && (
        <>
          <ul className="space-y-1" aria-label={t('fleet.pods.list')}>
            {items.map((p) => (
              <li key={p.name} className="flex flex-wrap items-center gap-x-3 text-[13px]">
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name={`pod-${id}`}
                    checked={pod?.name === p.name}
                    onChange={() => {
                      setPicked(p.name);
                      setContainer('');
                    }}
                  />
                  <span className="font-mono">{p.name}</span>
                </label>
                <StatusChip tone={p.ready ? 'success' : p.phase === 'Running' ? 'warn' : 'neutral'}>
                  {p.phase ?? '-'}
                </StatusChip>
                {p.restarts > 0 && <span className={HINT}>{t('fleet.pods.restarts', { count: p.restarts })}</span>}
                {p.reason && <span className="text-danger-700">{p.reason}</span>}
                {p.started_at && <span className={HINT}>{formatDateTime(p.started_at)}</span>}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-end gap-3">
            {pod && pod.containers.length > 1 && (
              <div className="space-y-1">
                <HelpLabel htmlFor={`pod-c-${id}`} help="deploy.podLogs">
                  {t('fleet.pods.container')}
                </HelpLabel>
                <Select
                  id={`pod-c-${id}`}
                  className="w-44"
                  value={container}
                  onChange={setContainer}
                  options={[{ value: '', label: t('fleet.pods.defaultContainer') }, ...pod.containers.map((c) => ({ value: c, label: c }))]}
                />
              </div>
            )}
            <div className="space-y-1">
              <HelpLabel htmlFor={`pod-t-${id}`} help="deploy.podLogs">
                {t('fleet.pods.lines')}
              </HelpLabel>
              <Select
                id={`pod-t-${id}`}
                className="w-28"
                value={tail}
                onChange={setTail}
                options={['100', '200', '500', '1000'].map((n) => ({ value: n, label: n }))}
              />
            </div>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" checked={previous} onChange={(e) => setPrevious(e.target.checked)} />
              {t('fleet.pods.previous')}
            </label>
            <Button variant="primary" disabled={!pod || logs.isPending} onClick={() => pod && logs.mutate(pod)}>
              {logs.isPending ? t('fleet.pods.loading') : t('fleet.pods.show')}
            </Button>
          </div>
        </>
      )}
      {logs.error && (
        <p role="alert" className="error">
          {errorMessage(logs.error)}
        </p>
      )}
      {logs.data && (
        <div>
          {logs.data.note && <p className={HINT}>{logs.data.note}</p>}
          {logs.data.truncated && <p className={HINT}>{t('fleet.pods.truncated')}</p>}
          <pre
            tabIndex={0}
            aria-label={t('fleet.pods.output', { pod: logs.data.pod })}
            className="max-h-80 overflow-auto rounded-lg bg-ink-950 p-3 font-mono text-[12px] leading-5 text-ink-100"
          >
            {logs.data.lines.length ? logs.data.lines.join('\n') : t('fleet.pods.empty')}
          </pre>
          <p className={HINT}>{t('fleet.pods.masked')}</p>
        </div>
      )}
    </section>
  );
}

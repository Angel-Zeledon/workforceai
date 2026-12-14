/**
 * "Keep as dataset": turns a saved query or pivot into a versioned dataset, once or on a schedule,
 * and lists the datasets already kept from it. Nothing is fetched until the dialog opens.
 */
import { useState } from 'react';
import { Database } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { materializeApi, type Frequency, type Materialization } from '@/api/requests';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const FREQUENCIES: Frequency[] = ['off', 'hourly', 'daily', 'weekly'];

export type MaterializeSource = { kind: 'query' | 'pivot'; id: string; name: string };

type Translate = (key: string, options?: Record<string, unknown>) => string;

function resultNote(t: Translate, m: Materialization): string | null {
  const o = m.outcome;
  if (!o) return null;
  const parts = [t(`materialize.result.${o.status}`, { v: o.version ?? '', rows: formatInteger(o.rows) })];
  if (o.truncated) parts.push(t('materialize.result.truncated'));
  return parts.join(' ');
}

export function MaterializeButton({ wsId, source }: { wsId: string; source: MaterializeSource }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('requests');
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(source.name);
  const [frequency, setFrequency] = useState<Frequency>('off');
  const [hour, setHour] = useState('3');
  const [weekday, setWeekday] = useState('0');
  const [rowLimit, setRowLimit] = useState('');
  const [runNow, setRunNow] = useState(true);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const key = ['materializations', wsId, source.kind, source.id];
  const list = useQuery({
    queryKey: key,
    queryFn: () => materializeApi.list(wsId, { source_kind: source.kind, source_id: source.id }),
    enabled: open && !!wsId,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim() || source.name,
        row_limit: rowLimit ? Number(rowLimit) : null,
        run_now: runNow,
        frequency,
        hour: Number(hour),
        weekday: Number(weekday),
      };
      return source.kind === 'query'
        ? materializeApi.fromQuery(wsId, source.id, body)
        : materializeApi.fromPivot(wsId, source.id, body);
    },
    onSuccess: (m) => {
      setError(null);
      setNote(resultNote(t as unknown as Translate, m));
      void qc.invalidateQueries({ queryKey: key });
      void qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const run = useMutation({
    mutationFn: (id: string) => materializeApi.run(wsId, id),
    onSuccess: (m) => {
      setError(null);
      setNote(resultNote(t as unknown as Translate, m));
      void qc.invalidateQueries({ queryKey: key });
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => materializeApi.remove(wsId, id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
    onError: (e) => setError(errorMessage(e)),
  });
  const takeOver = useMutation({
    mutationFn: (id: string) => materializeApi.takeOver(wsId, id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
    onError: (e) => setError(errorMessage(e)),
  });

  if (!canWrite) return null;
  const usage = list.data?.usage;
  const freqOptions = FREQUENCIES.map((f) => ({ value: f, label: t(`materialize.freq.${f}`) }));
  const dayOptions = [0, 1, 2, 3, 4, 5, 6].map((d) => ({ value: String(d), label: (t as unknown as Translate)(`materialize.days.${d}`) }));
  const hourOptions = Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: `${String(h).padStart(2, '0')}:00` }));

  return (
    <>
      {dialog}
    <>
      <Button
        icon={Database}
        onClick={() => {
          setName(source.name);
          setNote(null);
          setError(null);
          setOpen(true);
        }}
      >
        {t('materialize.button')}
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        size="lg"
        title={
          <span className="inline-flex items-center gap-1.5">
            {t('materialize.title')} <HelpTip id="data.materializeWhat" />
          </span>
        }
        description={t(source.kind === 'query' ? 'materialize.queryBody' : 'materialize.pivotBody')}
        footer={
          <>
            <Button onClick={() => setOpen(false)}>{t('materialize.close')}</Button>
            <Button variant="primary" disabled={create.isPending || !name.trim()} onClick={() => create.mutate()}>
              {create.isPending ? t('materialize.creating') : t('materialize.create')}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <HelpLabel htmlFor="mz-name" help="data.materializeName">{t('materialize.name')}</HelpLabel>
              <input id="mz-name" className={INPUT} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <HelpLabel htmlFor="mz-freq" help="data.materializeFrequency">{t('materialize.frequency')}</HelpLabel>
              <Select id="mz-freq" options={freqOptions} value={frequency} onChange={(v) => setFrequency(v as Frequency)} />
            </div>
            <div>
              <HelpLabel htmlFor="mz-rows" help="data.materializeRows">{t('materialize.rowLimit')}</HelpLabel>
              <input id="mz-rows" className={INPUT} inputMode="numeric" value={rowLimit} placeholder={t('materialize.rowLimitHint')}
                onChange={(e) => setRowLimit(e.target.value.replace(/\D/g, ''))} />
            </div>
            {frequency === 'daily' || frequency === 'weekly' ? (
              <div>
                <label className="field" htmlFor="mz-hour">{t('materialize.hour')}</label>
                <Select id="mz-hour" options={hourOptions} value={hour} onChange={setHour} />
              </div>
            ) : null}
            {frequency === 'weekly' ? (
              <div>
                <label className="field" htmlFor="mz-day">{t('materialize.weekday')}</label>
                <Select id="mz-day" options={dayOptions} value={weekday} onChange={setWeekday} />
              </div>
            ) : null}
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={runNow} onChange={(e) => setRunNow(e.target.checked)} />
            {t('materialize.runNow')}
          </label>
          <p className="flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
            <HelpTip id="data.materializeRunAs" /> <HelpTip id="data.materializeRls" />
          </p>
          {note ? <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">{note}</p> : null}
          {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}

          <section aria-label={t('materialize.existing')} className="space-y-2">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold">
              {t('materialize.existing')} <HelpTip id="data.materializeVersions" />
            </h3>
            {usage ? (
              <p className="text-xs text-ink-500 dark:text-ink-400">
                {usage.max == null ? t('materialize.usageNoMax', { used: usage.used }) : t('materialize.usage', { used: usage.used, max: usage.max })}
              </p>
            ) : null}
            {list.data && list.data.items.length === 0 ? (
              <p className="text-sm text-ink-500 dark:text-ink-400">{t('materialize.noneYet')}</p>
            ) : null}
            <ul className="space-y-2">
              {(list.data?.items ?? []).map((m) => (
                <li key={m.id} className="rounded-lg border border-ink-200 p-3 text-sm dark:border-ink-700">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{m.name}</span>
                    <span className="pill-neutral">{t(`materialize.freq.${m.schedule.frequency}`)}</span>
                    {m.last.status ? (
                      <span className={m.last.status === 'error' ? 'pill-danger' : m.last.status === 'held' ? 'pill-warn' : 'pill-success'}>
                        {t(`materialize.status.${m.last.status}`)}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
                    {m.last.at ? t('materialize.lastRun', { when: formatDateTime(m.last.at) }) : t('materialize.never')}
                    {m.last.version != null ? ` · ${t('materialize.version', { v: m.last.version })}` : ''}
                    {m.last.rows != null ? ` · ${t('materialize.rows', { n: formatInteger(m.last.rows) })}` : ''}
                    {m.schedule.next_run_at ? ` · ${t('materialize.next', { when: formatDateTime(m.schedule.next_run_at) })}` : ''}
                  </p>
                  {m.last.error ? <p className="mt-1 text-xs text-red-700 dark:text-red-300">{m.last.error}</p> : null}
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button disabled={run.isPending} onClick={() => run.mutate(m.id)}>{t('materialize.runAgain')}</Button>
                    {m.data_source ? (
                      <Link className="text-sm text-accent-700 underline dark:text-accent-400" to={`/workspaces/${wsId}/datasets/${m.data_source.id}`}>
                        {t('materialize.openDataset')}
                      </Link>
                    ) : null}
                    <Button variant="ghost" onClick={() => takeOver.mutate(m.id)}>{t('materialize.takeOver')}</Button>
                    <Button variant="ghost" onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(m.id) })}>{t('materialize.delete')}</Button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </Dialog>
    </>
    </>
  );
}

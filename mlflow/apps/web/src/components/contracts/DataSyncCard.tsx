/** How a database source is read on refresh: everything, or only rows past a cursor merged by key. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { syncApi } from '@/api/transforms';
import type { SyncMode } from '@/api/transforms';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ErrorLine, Field, inputCls, useT } from '@/components/transforms/common';
import { useConfirmAction } from '@/components/useConfirmAction';

export function DataSyncCard({ dataSourceId, canWrite }: { dataSourceId: string; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['sync', dataSourceId], queryFn: () => syncApi.get(dataSourceId) });
  const [mode, setMode] = useState<SyncMode>('full');
  const [cursor, setCursor] = useState('');
  const [keys, setKeys] = useState('');
  useEffect(() => {
    if (!q.data) return;
    setMode(q.data.sync.mode);
    setCursor(q.data.sync.cursor_column ?? '');
    setKeys((q.data.sync.keys ?? []).join(', '));
  }, [q.data]);
  const refresh = () => void qc.invalidateQueries({ queryKey: ['sync', dataSourceId] });
  const save = useMutation({
    mutationFn: () => syncApi.put(dataSourceId, { mode, cursor_column: mode === 'full' ? null : cursor.trim(), keys: keys.split(',').map((k) => k.trim()).filter(Boolean) }),
    onSuccess: refresh,
  });
  const reset = useMutation({ mutationFn: () => syncApi.reset(dataSourceId), onSuccess: refresh });
  const full = useMutation({
    mutationFn: () => syncApi.refreshFull(dataSourceId),
    onSuccess: () => {
      refresh();
      void qc.invalidateQueries();
    },
  });
  if (!q.data?.supported) return null; // only databases and warehouses can sync incrementally
  const st = q.data.state;
  return (
    <>
      {dialog}
    <Card>
      <div className="space-y-3">
        <div className="flex items-center gap-1.5">
          <h2 className="h-section">{tt('sync.title')}</h2>
          <HelpTip id="transforms.sync" />
        </div>
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('sync.intro')}</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={tt('sync.mode')} htmlFor="sy-mode" help="transforms.syncMode">
            <Select id="sy-mode" value={mode} disabled={!canWrite} onChange={(v) => setMode(v as SyncMode)} options={(['full', 'incremental', 'append'] as const).map((m) => ({ value: m, label: tt(`sync.modes.${m}`) }))} />
          </Field>
          {mode !== 'full' ? (
            <Field label={tt('sync.cursor')} htmlFor="sy-cursor" help="transforms.cursor" hint={tt('sync.cursorHint')}>
              <input id="sy-cursor" className={inputCls} value={cursor} disabled={!canWrite} onChange={(e) => setCursor(e.target.value)} />
            </Field>
          ) : null}
          {mode === 'incremental' ? (
            <Field label={tt('sync.keys')} htmlFor="sy-keys" help="transforms.uniqueKey">
              <input id="sy-keys" className={inputCls} value={keys} disabled={!canWrite} onChange={(e) => setKeys(e.target.value)} />
            </Field>
          ) : null}
        </div>
        {st?.cursor != null ? (
          <p className="text-[12px] text-ink-500">
            {tt('sync.position', { cursor: String(st.cursor), rows: st.delta_rows ?? 0 })}
          </p>
        ) : null}
        <ErrorLine error={save.error ?? reset.error ?? full.error} />
        {canWrite ? (
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>{tt('sync.save')}</Button>
            {mode !== 'full' ? <Button disabled={full.isPending} onClick={() => full.mutate()}>{tt('sync.readAll')}</Button> : null}
            {st ? <Button disabled={reset.isPending} onClick={() => ask({ kind: 'remove', onConfirm: () => reset.mutate() })}>{tt('sync.reset')}</Button> : null}
          </div>
        ) : null}
      </div>
    </Card>
    </>
  );
}

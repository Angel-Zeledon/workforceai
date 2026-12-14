/** GPU pools: named accelerator capacity that LLM runtimes and target deployments draw from. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Cpu, Pencil, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { gpuPoolsApi } from '@/api/endpoints';
import type { GpuPool } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { HINT, INPUT, LABEL, NUM_INPUT, numOrNull } from '@/components/serving/servingUi';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

/** `key=value` lines -> object; `null` when a line has no `=`. */
// eslint-disable-next-line react-refresh/only-export-components
export function parseSelector(text: string): Record<string, string> | null {
  const out: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const l = line.trim();
    if (!l) continue;
    const i = l.indexOf('=');
    if (i < 1) return null;
    out[l.slice(0, i).trim()] = l.slice(i + 1).trim();
  }
  return out;
}

export function GpuPools({ wsId, isAdmin }: { wsId: string; isAdmin: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['gpu-pools', wsId] as const;
  const list = useQuery({ queryKey: key, queryFn: () => gpuPoolsApi.list(wsId), enabled: !!wsId });
  const [editing, setEditing] = useState<GpuPool | 'new' | null>(null);
  const [removing, setRemoving] = useState<GpuPool | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const remove = useMutation({
    mutationFn: (id: string) => gpuPoolsApi.remove(id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  const items = list.data?.items ?? [];

  return (
    <section aria-label={t('targets.gpuPools.title')} className="space-y-3 border-t border-ink-100 pt-4 dark:border-ink-800">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="deploy.gpuPool">{t('targets.gpuPools.title')}</WithHelp>
          </h2>
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('targets.gpuPools.subtitle')}</p>
        </div>
        {isAdmin && (
          <Button variant="primary" icon={Plus} onClick={() => setEditing('new')}>
            {t('targets.gpuPools.add')}
          </Button>
        )}
      </header>
      {list.error && <p className="error">{errorMessage(list.error)}</p>}
      {!list.isLoading && items.length === 0 && <div className="card text-sm text-ink-500">{t('targets.gpuPools.empty')}</div>}
      <ul className="space-y-2">
        {items.map((p) => (
          <li key={p.id} className="card flex flex-wrap items-center gap-x-4 gap-y-1.5">
            <span className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
              <Cpu size={14} aria-hidden className="text-ink-500" />
              {p.name}
            </span>
            <span className="text-xs text-ink-600 dark:text-ink-300">
              {p.accelerator} · {t('targets.gpuPools.usage', { used: p.gpus_used, capacity: p.gpu_capacity, free: p.gpus_free })}
            </span>
            {isAdmin && (
              <span className="ml-auto flex gap-2">
                <Button variant="ghost" icon={Pencil} onClick={() => setEditing(p)}>
                  {t('serving.runtimes.edit')}
                </Button>
                <Button
                  variant="ghost"
                  icon={Trash2}
                  onClick={() => {
                    remove.reset();
                    setRemoving(p);
                  }}
                >
                  {t('serving.runtimes.remove')}
                </Button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {editing && (
        <PoolDialog
          wsId={wsId}
          pool={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={t('targets.gpuPools.removeTitle')}
        body={t('targets.gpuPools.removeBody', { name: removing?.name ?? '' })}
        confirmLabel={t('serving.runtimes.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => setRemoving(null)}
      />
    </section>
  );
}

function PoolDialog({
  wsId,
  pool,
  onClose,
  onDone,
}: {
  wsId: string;
  pool: GpuPool | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [name, setName] = useState(pool?.name ?? '');
  const [accel, setAccel] = useState(pool?.accelerator ?? '');
  const [cap, setCap] = useState(String(pool?.gpu_capacity ?? 1));
  const [sel, setSel] = useState(
    Object.entries(pool?.node_selector ?? {})
      .map(([k, v]) => `${k}=${v}`)
      .join('\n'),
  );
  const capN = numOrNull(cap);
  const selector = parseSelector(sel);
  const valid =
    name.trim() !== '' && accel.trim() !== '' && capN != null && capN >= 1 && selector != null && capN >= (pool?.gpus_used ?? 0);
  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        accelerator: accel.trim(),
        gpu_capacity: Math.round(capN as number),
        node_selector: selector as Record<string, string>,
      };
      return pool ? gpuPoolsApi.update(pool.id, body) : gpuPoolsApi.create(wsId, body);
    },
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={pool ? t('targets.gpuPools.editTitle') : t('targets.gpuPools.addTitle')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!valid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t('serving.saving') : t('serving.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="gp-name" className={LABEL}>
            {t('targets.gpuPools.name')}
          </label>
<HelpTip id="deploy.gpuPoolName" />
</span>
          <input id="gp-name" className={INPUT} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="gp-accel" className={LABEL}>
            {t('targets.gpuPools.accelerator')}
          </label>
<HelpTip id="deploy.gpuAccelerator" />
</span>
          <input id="gp-accel" className={INPUT} value={accel} placeholder="nvidia-a100" onChange={(e) => setAccel(e.target.value)} />
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="gp-cap" className={LABEL}>
            {t('targets.gpuPools.capacity')}
          </label>
<HelpTip id="deploy.gpuCapacity" />
</span>
          <input id="gp-cap" type="number" min={1} className={NUM_INPUT} value={cap} onChange={(e) => setCap(e.target.value)} />
          {pool && capN != null && capN < pool.gpus_used && (
            <p className="error">{t('targets.gpuPools.capacityBelowUsed', { used: pool.gpus_used })}</p>
          )}
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="gp-sel" className={LABEL}>
            {t('targets.gpuPools.selector')}
          </label>
<HelpTip id="deploy.gpuSelector" />
</span>
          <textarea id="gp-sel" className={INPUT} rows={3} value={sel} spellCheck={false} onChange={(e) => setSel(e.target.value)} />
          <p className={HINT}>{t('targets.gpuPools.selectorHint')}</p>
          {selector == null && <p className="error">{t('targets.gpuPools.selectorInvalid')}</p>}
        </div>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

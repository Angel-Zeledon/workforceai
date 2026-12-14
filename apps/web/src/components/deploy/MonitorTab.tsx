import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Ban, Bell, ChevronDown, KeyRound, Plus, RotateCw, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { externalDeploymentsApi } from '@/api/endpoints';
import { restGapsApi } from '@/api/restGaps';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import type { ExternalDeployment } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { DriftAlertsPanel } from '@/components/monitoring/DriftAlertsPanel';
import { Button } from '@/components/ui/Button';
import { StatusChip } from './StatusChip';
import { Select } from '@/components/ui/Select';
import { CopyField } from './CopyField';
import { formatInteger } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { buildMonitorSnippet, parseColumns, platformOptions } from './deployExport.helpers';

/** A one-time reveal: held in component state only, gone when the tab unmounts. */
interface Revealed {
  id: string;
  name: string;
  monitorUrl: string;
  key: string;
}

export function MonitorTab({
  workspaceId,
  trialId,
  defaultName,
}: {
  workspaceId: string | null;
  trialId: string;
  defaultName: string;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  // Registering, rotating and deleting are writes: hidden for read-only roles.
  const { canWrite, isAdmin } = useWorkspaceAccess(workspaceId);
  const listKey = ['external-deployments', workspaceId];
  const list = useQuery({
    queryKey: listKey,
    queryFn: () => externalDeploymentsApi.list(workspaceId!),
    enabled: !!workspaceId,
  });
  // Entries of this trial, plus the ones registered from a model reference (they belong to no trial).
  const mine = (list.data ?? []).filter((e) => e.trial_id === trialId || e.source === 'reference');

  const [name, setName] = useState(defaultName);
  const [platform, setPlatform] = useState('docker');
  const [mode, setMode] = useState<'trial' | 'ref'>('trial');
  const [ref, setRef] = useState({ version: '', uri: '', framework: '', task: '', target: '', columns: '' });
  const setRefField = (k: keyof typeof ref, v: string) => setRef((r) => ({ ...r, [k]: v }));
  const columns = parseColumns(ref.columns);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Revealed | null>(null);
  const [toDelete, setToDelete] = useState<ExternalDeployment | null>(null);
  const [toRotate, setToRotate] = useState<ExternalDeployment | null>(null);
  const [toRevoke, setToRevoke] = useState<ExternalDeployment | null>(null);
  const { t: tg } = useTranslation('restgaps');
  const [driftFor, setDriftFor] = useState<ExternalDeployment | null>(null);
  const [shown, setShown] = useState<string | null>(null);

  if (!workspaceId) {
    return <p className="text-[13px] text-ink-500">{t('monitorTab.noWorkspace')}</p>;
  }

  const register = async () => {
    setBusy(true);
    setError(null);
    try {
      // Direct call (not a mutation) so the one-time key never enters a query/mutation cache.
      const clean = (v: string) => (v.trim() ? v.trim() : undefined);
      const res = await externalDeploymentsApi.create(
        workspaceId,
        mode === 'trial'
          ? { name: name.trim(), trial_id: trialId, platform }
          : {
              name: name.trim(),
              platform,
              model_ref: {
                name: name.trim(),
                version: clean(ref.version),
                uri: clean(ref.uri),
                framework: clean(ref.framework),
                task: clean(ref.task),
                target: clean(ref.target),
                columns: columns ?? [],
              },
            },
      );
      setRevealed({ id: res.id, name: res.name, monitorUrl: res.monitor_url, key: res.key });
      await qc.invalidateQueries({ queryKey: listKey });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const rotate = async (e: ExternalDeployment) => {
    setError(null);
    setToRotate(null);
    try {
      const res = await externalDeploymentsApi.rotateKey(e.id);
      setRevealed({ id: res.id, name: res.name, monitorUrl: res.monitor_url, key: res.key });
      await qc.invalidateQueries({ queryKey: listKey });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const confirmRevoke = async () => {
    if (!toRevoke) return;
    try {
      await restGapsApi.revokeExternalKey(toRevoke.id);
      setToRevoke(null);
      await qc.invalidateQueries({ queryKey: listKey });
    } catch (err) {
      setError(errorMessage(err));
      setToRevoke(null);
    }
  };

  const confirmDelete = async () => {
    if (!toDelete) return;
    try {
      await externalDeploymentsApi.remove(toDelete.id);
      if (revealed?.id === toDelete.id) setRevealed(null);
      setToDelete(null);
      await qc.invalidateQueries({ queryKey: listKey });
    } catch (err) {
      setError(errorMessage(err));
      setToDelete(null);
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">
        {t('monitorTab.intro')}
      </p>

      <div className="flex items-start gap-1">
      <div role="radiogroup" aria-label={t('monitorTab.modeLabel')} className="flex flex-wrap gap-4 text-[13px] text-ink-800 dark:text-ink-100">
        {(['trial', 'ref'] as const).map((m) => (
          <label key={m} className="flex items-center gap-1.5">
            <input type="radio" name="monitor-mode" checked={mode === m} onChange={() => setMode(m)} />
            {t(`monitorTab.mode.${m}`)}
          </label>
        ))}
      </div>
        <HelpTip id="deploy.modelRef" />
      </div>
      {mode === 'ref' && (
        <div className="grid gap-2.5 rounded-xl border border-[#ececef] p-3 dark:border-ink-800 sm:grid-cols-2">
          {(['version', 'uri', 'framework', 'task', 'target'] as const).map((k) => (
            <label key={k} className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
              {t(`monitorTab.ref.${k}`)}
              <input
                value={ref[k]}
                onChange={(e) => setRefField(k, e.target.value)}
                className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
              />
            </label>
          ))}
          <label className="text-[12px] font-medium text-ink-600 dark:text-ink-300 sm:col-span-2">
            {t('monitorTab.ref.columns')}
            <textarea
              rows={3}
              value={ref.columns}
              spellCheck={false}
              onChange={(e) => setRefField('columns', e.target.value)}
              className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 font-mono text-[12px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
            />
            <span className="block font-normal text-ink-500">{t('monitorTab.ref.columnsHint')}</span>
            {columns == null && (
              <span role="alert" className="block text-danger-700 dark:text-danger-400">
                {t('monitorTab.ref.columnsInvalid')}
              </span>
            )}
          </label>
        </div>
      )}

      <div className="grid gap-2.5 rounded-xl border border-[#ececef] p-3 dark:border-ink-800 sm:grid-cols-[1fr_200px_auto] sm:items-end">
        <div className="flex items-center gap-1">
          <label className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {t('fields.name', { ns: 'common' })}
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={128}
            className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
          />
        </label>
          <HelpTip id="deploy.externalDeployment" />
        </div>
        <HelpLabel help="deploy.platform" label={t('monitorTab.platform')} className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
          <Select
            className="mt-1"
            aria-label={t('monitorTab.platform')}
            options={platformOptions(t('kits.other'))}
            value={platform}
            onChange={setPlatform}
          />
        </HelpLabel>
        <Button
          variant="primary"
          icon={Plus}
          disabled={busy || !name.trim() || !canWrite || (mode === 'ref' && columns == null)}
          onClick={() => void register()}
        >
          {busy ? t('monitorTab.registering') : t('monitorTab.register')}
        </Button>
      </div>

      {error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-400">
          {error}
        </p>
      )}

      {revealed && (
        <div
          role="region"
          aria-label={t('monitorTab.revealAria')}
          className="space-y-3 rounded-xl border border-accent-200 bg-accent-50/60 p-3 dark:border-accent-900 dark:bg-accent-950/30"
        >
          <p className="flex items-start gap-2 text-[13px] font-medium text-ink-900 dark:text-ink-50">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-hidden />
            {t('monitorTab.copyNow')}
          </p>
          <CopyField label={t('monitorTab.ingestionKey')} value={revealed.key} />
          <CopyField label={t('monitorTab.monitorUrl')} value={revealed.monitorUrl} />
          <CopyField
            label={t('monitorTab.envVars')}
            multiline
            value={`PYCARET_MONITOR_URL=${revealed.monitorUrl}\nPYCARET_MONITOR_KEY=${revealed.key}`}
          />
          <CopyField
            label={t('monitorTab.snippet')}
            multiline
            value={buildMonitorSnippet(revealed.monitorUrl)}
          />
          <Button variant="ghost" onClick={() => setRevealed(null)}>
            {t('monitorTab.saved')}
          </Button>
        </div>
      )}

      <div>
        <h3 className="mb-2 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
          <WithHelp id="deploy.externalDeployment">{t('monitorTab.registeredTitle')}</WithHelp>
        </h3>
        {mine.length === 0 ? (
          <p className="text-[12px] text-ink-500">{t('monitorTab.none')}</p>
        ) : (
          <ul className="space-y-2">
            {mine.map((e) => (
              <li
                key={e.id}
                className="flex flex-wrap items-center gap-2 rounded-xl border border-[#ececef] p-3 dark:border-ink-800"
              >
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
                    {e.name}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-3 text-[12px] text-ink-500">
                    <span>{e.platform}</span>
                    <StatusChip tone="neutral" icon={null}>
                      {t(`monitorTab.source.${e.source === 'reference' ? 'reference' : 'trial'}`)}
                    </StatusChip>
                    <span className="inline-flex items-center gap-1">
                      <KeyRound className="h-3 w-3" aria-hidden />
                      {e.key_active ? `${e.key_prefix ?? ''}...` : t('monitorTab.noActiveKey')}
                    </span>
                    <span>
                      {t('monitorTab.records', {
                        count: e.record_count,
                        formatted: formatInteger(e.record_count),
                      })}
                    </span>
                  </div>
                  <div className="mt-0.5 flex gap-3 text-[12px]">
                    <Link
                      className="text-accent-700 hover:underline dark:text-accent-400"
                      to={`/workspaces/${e.workspace_id}/deployments?tab=health`}
                    >
                      {t('monitorTab.monitoring')}
                    </Link>
                    <Link
                      className="text-accent-700 hover:underline dark:text-accent-400"
                      to={`/workspaces/${e.workspace_id}/deployments?tab=health`}
                    >
                      {t('monitorTab.drift')}
                    </Link>
                  </div>
                  <button
                    type="button"
                    aria-expanded={shown === e.id}
                    onClick={() => setShown(shown === e.id ? null : e.id)}
                    className="mt-1 inline-flex items-center gap-1 text-[12px] text-accent-700 hover:underline dark:text-accent-400"
                  >
                    <ChevronDown
                      className={`h-3 w-3 transition-transform ${shown === e.id ? 'rotate-180' : ''}`}
                      aria-hidden
                    />
                    {t('monitorTab.connectionDetails')}
                  </button>
                  {shown === e.id && (
                    <div className="mt-2 space-y-2">
                      <CopyField
                        label={t('monitorTab.monitorUrlFor', { name: e.name })}
                        value={e.monitor_url}
                      />
                      <CopyField
                        label={t('monitorTab.envVarsFor', { name: e.name })}
                        multiline
                        value={`PYCARET_MONITOR_URL=${e.monitor_url}
PYCARET_MONITOR_KEY=${t('monitorTab.keyPlaceholder')}`}
                      />
                      <CopyField
                        label={t('monitorTab.snippetFor', { name: e.name })}
                        multiline
                        value={buildMonitorSnippet(e.monitor_url)}
                      />
                    </div>
                  )}
                </div>
                <Button
                  icon={Bell}
                  aria-label={t('monitorTab.driftAlertsAria', { name: e.name })}
                  onClick={() => setDriftFor(e)}
                >
                  {t('monitorTab.driftAlerts')}
                </Button>
                {canWrite && (
                  <>
                    <Button
                      icon={RotateCw}
                      aria-label={t('monitorTab.rotateKeyAria', { name: e.name })}
                      onClick={() => setToRotate(e)}
                    >
                      {t('monitorTab.rotateKey')}
                    </Button>
                    {e.key_active && (
                      <Button
                        icon={Ban}
                        aria-label={tg('key.revokeAria', { name: e.name })}
                        onClick={() => setToRevoke(e)}
                      >
                        {tg('key.revoke')}
                      </Button>
                    )}
                    <Button
                      icon={Trash2}
                      aria-label={t('monitorTab.deleteAria', { name: e.name })}
                      onClick={() => setToDelete(e)}
                    >
                      {t('actions.delete', { ns: 'common' })}
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <Dialog
        open={!!driftFor}
        onClose={() => setDriftFor(null)}
        title={t('monitorTab.driftAlertsTitle', { name: driftFor?.name ?? '' })}
        size="lg"
      >
        {driftFor && <DriftAlertsPanel deploymentId={driftFor.deployment_id} canWrite={canWrite} canAdmin={isAdmin} />}
      </Dialog>

      <Dialog
        open={!!toRotate}
        onClose={() => setToRotate(null)}
        title={t('monitorTab.rotateTitle')}
        size="sm"
        footer={
          <>
            <Button onClick={() => setToRotate(null)}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" onClick={() => toRotate && void rotate(toRotate)}>
              {t('monitorTab.rotateKey')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('monitorTab.rotateBody', { name: toRotate?.name ?? '' })}
        </p>
      </Dialog>

      <ConfirmDialog
        open={!!toRevoke}
        title={tg('key.title')}
        body={tg('key.body', { name: toRevoke?.name ?? '' })}
        confirmLabel={tg('key.confirm')}
        onConfirm={() => void confirmRevoke()}
        onClose={() => setToRevoke(null)}
      />

      <Dialog
        open={!!toDelete}
        onClose={() => setToDelete(null)}
        title={t('monitorTab.deleteTitle')}
        size="sm"
        footer={
          <>
            <Button onClick={() => setToDelete(null)}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" onClick={() => void confirmDelete()}>
              {t('monitorTab.deleteSubmit')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('monitorTab.deleteBody', { name: toDelete?.name ?? '' })}
        </p>
      </Dialog>
    </div>
  );
}

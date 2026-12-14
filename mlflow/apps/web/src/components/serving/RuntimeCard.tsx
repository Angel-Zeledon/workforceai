/** Where a deployment runs: inside the app (default) or on a dedicated runtime. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Server, Stethoscope } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { servingRuntimesApi } from '@/api/endpoints';
import type {
  DeploymentServing,
  DeploymentServingConfigUpdate,
  ServingMode,
  ServingRuntime,
  ServingRuntimeHealth,
} from '@/api/types';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime } from '@/i18n/format';
import { settingsPath } from '@/nav/settingsSections';
import { HINT, LABEL, runtimeTone } from './servingUi';

export interface RuntimeCardProps {
  data: DeploymentServing;
  runtimes: ServingRuntime[] | undefined;
  workspaceId: string;
  canWrite: boolean;
  saving: boolean;
  onSave: (body: DeploymentServingConfigUpdate) => void;
}

export function RuntimeCard({ data, runtimes, workspaceId, canWrite, saving, onSave }: RuntimeCardProps) {
  const { t } = useTranslation('deploy');
  const cfg = data.config;
  const [mode, setMode] = useState<ServingMode>(cfg.mode);
  const [runtimeId, setRuntimeId] = useState<string>(cfg.runtime_id ?? '');
  const [fallback, setFallback] = useState(cfg.fallback_in_process);
  const [health, setHealth] = useState<ServingRuntimeHealth | null>(null);
  const check = useMutation({
    mutationFn: (id: string) => servingRuntimesApi.health(id),
    onSuccess: setHealth,
  });

  const list = runtimes ?? [];
  const dirty =
    mode !== cfg.mode ||
    (mode === 'dedicated' && runtimeId !== (cfg.runtime_id ?? '')) ||
    fallback !== cfg.fallback_in_process;
  const missingRuntime = mode === 'dedicated' && !runtimeId;
  const runtime = data.runtime;

  return (
    <Card
      header={
        <>
          <Server className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('serving.runtime.title')}</span>
          <span className="ml-auto">
            {cfg.mode === 'in_process' ? (
              <StatusChip tone="neutral">{t('serving.runtime.inProcessChip')}</StatusChip>
            ) : runtime ? (
              <StatusChip tone={runtimeTone[runtime.status]}>
                {t(`serving.runtimeStatus.${runtime.status}`)}
              </StatusChip>
            ) : (
              <StatusChip tone="warn">{t('serving.runtime.noRuntimeChip')}</StatusChip>
            )}
          </span>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <span className={LABEL}>
            <WithHelp id="deploy.servingMode">{t('serving.runtime.where')}</WithHelp>
          </span>
          {canWrite ? (
            <SegmentedControl
              aria-label={t('serving.runtime.where')}
              value={mode}
              onChange={setMode}
              options={[
                { value: 'in_process', label: t('serving.runtime.inProcess') },
                { value: 'dedicated', label: t('serving.runtime.dedicated') },
              ]}
            />
          ) : (
            <p className="text-[13px] text-ink-800 dark:text-ink-100">
              {t(mode === 'dedicated' ? 'serving.runtime.dedicated' : 'serving.runtime.inProcess')}
            </p>
          )}
          <p className={HINT}>
            {t(mode === 'dedicated' ? 'serving.runtime.dedicatedHint' : 'serving.runtime.inProcessHint')}
          </p>
        </div>

        {mode === 'dedicated' && (
          <div className="space-y-3">
            <div className="space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="srv-runtime" className={LABEL}>
                {t('serving.runtime.pick')}
              </label>
                <HelpTip id="deploy.servingRuntime" />
              </div>
              {list.length === 0 ? (
                <p className={HINT}>
                  {t('serving.runtime.noneYet')}{' '}
                  <Link
                    to={settingsPath(workspaceId, 'compute', 'serving')}
                    className="text-accent-600 hover:underline dark:text-accent-400"
                  >
                    {t('serving.runtime.manage')}
                  </Link>
                </p>
              ) : (
                <Select
                  id="srv-runtime"
                  className="max-w-sm"
                  value={runtimeId}
                  disabled={!canWrite}
                  onChange={setRuntimeId}
                  options={[
                    { value: '', label: t('serving.runtime.pickPlaceholder') },
                    ...list.map((r) => ({ value: r.id, label: r.name })),
                  ]}
                />
              )}
            </div>
            <div className="flex items-start gap-2.5">
              <Switch
                checked={fallback}
                disabled={!canWrite}
                onChange={setFallback}
                aria-label={t('serving.runtime.fallback')}
              />
              <div>
                <span className="text-[13px] text-ink-800 dark:text-ink-100">
                  <WithHelp id="deploy.servingFallback">{t('serving.runtime.fallback')}</WithHelp>
                </span>
                <p className={HINT}>{t('serving.runtime.fallbackHint')}</p>
              </div>
            </div>
          </div>
        )}

        {cfg.mode === 'dedicated' && runtime && (
          <div className="rounded-lg border border-[#ececef] px-3 py-2.5 dark:border-ink-800">
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
              <span className="font-medium">{runtime.name}</span>
              <span className={HINT}>
                {t('serving.runtime.replicas', {
                  min: runtime.min_replicas,
                  max: runtime.max_replicas,
                })}
              </span>
              {runtime.gpu && <span className={HINT}>{t('serving.runtime.gpuOn', { n: runtime.gpu_count })}</span>}
              <Button
                className="ml-auto"
                icon={Stethoscope}
                disabled={check.isPending}
                onClick={() => check.mutate(runtime.id)}
              >
                {check.isPending ? t('serving.runtime.checking') : t('serving.runtime.check')}
              </Button>
            </div>
            {runtime.status_detail && <p className={`mt-1 ${HINT}`}>{runtime.status_detail}</p>}
            {health && (
              <p role="status" className="mt-1.5 text-[12.5px] text-ink-700 dark:text-ink-200">
                {t(health.ready ? 'serving.runtime.healthReady' : 'serving.runtime.healthNotReady', {
                  status: t(`serving.runtimeStatus.${health.status}`),
                  models: health.models_loaded ?? '-',
                })}
                {health.detail ? ` ${health.detail}` : ''}
                {health.checked_at ? ` (${formatDateTime(health.checked_at)})` : ''}
              </p>
            )}
            {check.error && (
              <p role="alert" className="mt-1.5 text-[12.5px] text-danger-700 dark:text-danger-500">
                {errorMessage(check.error)}
              </p>
            )}
          </div>
        )}

        {canWrite && (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              disabled={!dirty || missingRuntime || saving}
              onClick={() =>
                onSave({
                  mode,
                  runtime_id: mode === 'dedicated' ? runtimeId : null,
                  fallback_in_process: fallback,
                })
              }
            >
              {saving ? t('serving.saving') : t('serving.save')}
            </Button>
            <Link
              to={settingsPath(workspaceId, 'compute', 'serving')}
              className="text-[12.5px] text-accent-600 hover:underline dark:text-accent-400"
            >
              {t('serving.runtime.manage')}
            </Link>
          </div>
        )}
      </div>
    </Card>
  );
}

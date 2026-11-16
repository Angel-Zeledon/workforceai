import { useState } from 'react';
import type { ComponentType } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  Boxes,
  ChevronDown,
  Cloud,
  CloudCog,
  Container,
  Download,
  Rocket,
  Server,
  ShieldAlert,
} from 'lucide-react';
import { errorMessage } from '@/api/client';
import { runsApi, trialsApi } from '@/api/endpoints';
import type { KitTarget } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { Button } from '@/components/ui/Button';
import { KIT_TARGETS, safeStem } from './deployExport.helpers';

const ICONS: Record<KitTarget, ComponentType<{ className?: string }>> = {
  docker: Container,
  'aws-ecs': Server,
  'aws-sagemaker': CloudCog,
  'azure-containerapps': Cloud,
  'gcp-cloudrun': Cloud,
  kubernetes: Boxes,
};

const card = 'rounded-xl border border-[#ececef] p-3 dark:border-ink-800';

function InHouseCard({
  runId,
  trialId,
  name,
}: {
  runId: string;
  trialId: string;
  name: string;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const trial = useQuery({
    queryKey: ['trials', trialId],
    queryFn: () => trialsApi.get(trialId),
  });
  const [open, setOpen] = useState(false);
  const [pipelineId, setPipelineId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const existing = trial.data?.fitted_pipeline_id ?? null;

  const [confirmOpen, setConfirmOpen] = useState(false);

  const start = () => {
    setError(null);
    if (existing) {
      setPipelineId(existing);
      setOpen(true);
    } else {
      setConfirmOpen(true);
    }
  };

  const promoteThenDeploy = async () => {
    setConfirmOpen(false);
    setBusy(true);
    try {
      const p = await runsApi.trialPromote(runId, trialId, { name });
      await qc.invalidateQueries({ queryKey: ['trials', trialId] });
      setPipelineId(p.id);
      setOpen(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={card}>
      <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
        <Rocket className="h-4 w-4 text-accent-600" aria-hidden /> {t('anywhere.inHouseTitle')}
      </div>
      <p className="mt-1 text-[12px] text-ink-500">
        {existing ? t('anywhere.inHouseBody') : t('anywhere.inHousePromoteNote')}
      </p>
      <Button
        className="mt-2"
        variant="primary"
        icon={Rocket}
        disabled={busy}
        onClick={start}
      >
        {busy ? t('anywhere.promoting') : t('anywhere.inHouseTitle')}
      </Button>
      {error && (
        <p role="alert" className="mt-1 text-[12px] text-danger-700 dark:text-danger-400">
          {error}
        </p>
      )}
      <Dialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title={t('anywhere.confirmTitle')}
        size="sm"
        footer={
          <>
            <Button onClick={() => setConfirmOpen(false)}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" onClick={() => void promoteThenDeploy()}>
              {t('anywhere.confirmContinue')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('anywhere.confirmBody')}
        </p>
      </Dialog>
      {pipelineId && (
        <DeployFromPipelineDialog
          open={open}
          onClose={() => setOpen(false)}
          pipelineId={pipelineId}
          pipelineName={name}
          workspaceId={trial.data?.workspace_id}
        />
      )}
    </div>
  );
}

export function DeployAnywhereTab({
  runId,
  trialId,
  modelId,
  displayName,
}: {
  runId: string;
  trialId: string;
  modelId: string;
  displayName: string;
}) {
  const { t } = useTranslation('deploy');
  const [busy, setBusy] = useState<KitTarget | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<KitTarget | null>(null);

  const download = async (target: KitTarget) => {
    setBusy(target);
    setError(null);
    try {
      await runsApi.trialKit(runId, trialId, target, `${safeStem(modelId)}_${target}_kit.zip`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <div className="grid gap-2.5 sm:grid-cols-2">
        <InHouseCard runId={runId} trialId={trialId} name={displayName} />
        {KIT_TARGETS.map((k) => {
          const Icon = ICONS[k.target];
          const isOpen = expanded === k.target;
          return (
            <div key={k.target} className={card}>
              <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
                <Icon className="h-4 w-4 text-ink-500" aria-hidden /> {k.label}
              </div>
              <p className="mt-1 text-[12px] text-ink-500">{t(k.descriptionKey)}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button
                  icon={Download}
                  disabled={busy !== null}
                  onClick={() => void download(k.target)}
                  aria-label={t('anywhere.downloadKitAria', { label: k.label })}
                >
                  {busy === k.target ? t('anywhere.preparing') : t('anywhere.downloadKit')}
                </Button>
                <Button
                  variant="ghost"
                  icon={ChevronDown}
                  aria-expanded={isOpen}
                  aria-label={t('anywhere.howToAria', { label: k.label })}
                  onClick={() => setExpanded(isOpen ? null : k.target)}
                >
                  {t('anywhere.howTo')}
                </Button>
              </div>
              {isOpen && (
                <ol className="mt-2 list-decimal space-y-1 pl-5 text-[12px] text-ink-600 dark:text-ink-300">
                  {k.stepKeys.map((s) => (
                    <li key={s}>{t(s)}</li>
                  ))}
                </ol>
              )}
            </div>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-400">
          {t('anywhere.kitFailed', { error })}
        </p>
      )}
      <p className="flex items-start gap-2 text-[12px] text-ink-500">
        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        {t('anywhere.noAuthWarning')}
      </p>
    </div>
  );
}

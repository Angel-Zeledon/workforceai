/**
 * "Where to train" in the Train step: the mlflow server, or one of the workspace's
 * compute agents (its status and the CPU / GPU / RAM it reported). An offline agent
 * cannot be chosen. When a GPU agent is online a line says GPU training is available.
 * Rendered only when the workspace has at least one agent; otherwise a quiet link
 * explains how to add one.
 */
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { computeAgentsApi } from '@/api/endpoints';
import type { ComputeAgent } from '@/api/types';
import { WithHelp } from '@/components/ui/HelpTip';
import { settingsPath } from '@/nav/settingsSections';
import { AgentStatus, hardwareLine } from '@/pages/ComputeAgents';

export const SERVER_TARGET = '';

export interface ComputeTargetPickerProps {
  wsId: string;
  /** Agent id, or '' for the mlflow server. */
  value: string;
  onChange: (agentId: string) => void;
  disabled?: boolean;
}

/** Agents that can take work now. */
export function usableAgents(agents: readonly ComputeAgent[]): ComputeAgent[] {
  return agents.filter((a) => a.status === 'online');
}

export function ComputeTargetPicker({ wsId, value, onChange, disabled }: ComputeTargetPickerProps) {
  const { t } = useTranslation('studio');
  const { t: ts } = useTranslation('settings');
  const agents = useQuery({
    queryKey: ['compute-agents', wsId],
    queryFn: () => computeAgentsApi.list(wsId),
    enabled: !!wsId,
    refetchInterval: 15_000,
    retry: false,
  });
  const live = (agents.data ?? []).filter((a) => a.status !== 'revoked');
  if (agents.isLoading || agents.error) return null;
  if (live.length === 0) {
    return (
      <p className="mt-4 text-[13px] text-ink-500 dark:text-ink-400" data-testid="compute-none">
        {t('compute.none')}{' '}
        <Link
          to={settingsPath(wsId, 'compute')}
          className="font-semibold text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
        >
          {t('compute.add')}
        </Link>
      </p>
    );
  }
  const gpuOnline = usableAgents(live).some((a) => a.has_gpu);
  return (
    <fieldset className="mt-4" disabled={disabled} data-testid="compute-target">
      <legend className="field">
        <WithHelp id="workspace.computeTarget">{t('compute.legend')}</WithHelp>
      </legend>
      <div className="mt-1 grid gap-2 sm:grid-cols-2">
        <label
          className={`flex cursor-pointer items-start gap-2 rounded-[12px] border px-3 py-2.5 text-sm ${
            value === SERVER_TARGET
              ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/30'
              : 'border-ink-200 dark:border-ink-800'
          }`}
        >
          <input
            type="radio"
            name="compute-target"
            className="mt-1"
            checked={value === SERVER_TARGET}
            onChange={() => onChange(SERVER_TARGET)}
          />
          <span>
            <span className="block font-medium text-ink-900 dark:text-ink-50">{t('compute.server')}</span>
            <span className="block text-xs text-ink-500">{t('compute.serverHint')}</span>
          </span>
        </label>
        {live.map((a) => {
          const offline = a.status !== 'online';
          return (
            <label
              key={a.id}
              className={`flex items-start gap-2 rounded-[12px] border px-3 py-2.5 text-sm ${
                offline ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'
              } ${
                value === a.id
                  ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/30'
                  : 'border-ink-200 dark:border-ink-800'
              }`}
            >
              <input
                type="radio"
                name="compute-target"
                className="mt-1"
                disabled={offline}
                checked={value === a.id}
                onChange={() => onChange(a.id)}
              />
              <span className="min-w-0">
                <span className="flex flex-wrap items-center gap-x-2 font-medium text-ink-900 dark:text-ink-50">
                  {a.name}
                  <AgentStatus status={a.status} />
                </span>
                <span className="block text-xs text-ink-500">{hardwareLine(a, ts as unknown as (k: string, o?: Record<string, unknown>) => string)}</span>
              </span>
            </label>
          );
        })}
      </div>
      {gpuOnline && <p className="mt-2 text-xs text-ink-500">{t('compute.gpuOnline')}</p>}
      {value !== SERVER_TARGET && <p className="mt-2 text-xs text-ink-500">{t('compute.agentNote')}</p>}
    </fieldset>
  );
}

/**
 * Reproducibility of a run: the immutable record of what it trained on, with and
 * where; determinism warnings; environment lock download; "Reproduce run" with a
 * tolerance, and the comparison report of each reproduction.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Download, RotateCcw } from 'lucide-react';
import { errorMessage } from '@/api/client';
import {
  costsApi,
  downloadFile,
  formatMoney,
  reproApi,
  type EnvFormat,
  type Reproduction,
  type ReproRecord,
  type ReproWarning,
} from '@/api/costs';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDecimal } from '@/i18n/format';

const ENV_FILES: Record<EnvFormat, string> = {
  requirements: 'requirements.txt',
  conda: 'environment.yml',
  json: 'environment.json',
};

/** `seed` entries as `session_id=42` text (keys shortened to their last part). */
// eslint-disable-next-line react-refresh/only-export-components
export function formatSeeds(seeds: Record<string, unknown>): string[] {
  return Object.entries(seeds).map(([k, v]) => `${k.split('.').pop()}=${String(v)}`);
}

/** Short form of a hash or commit for display. */
// eslint-disable-next-line react-refresh/only-export-components
export function shortHash(value: string | null | undefined, n = 12): string {
  if (!value) return '';
  return value.replace(/^sha256:/, '').slice(0, n);
}

/** Whether a reproduction is still being waited for. */
// eslint-disable-next-line react-refresh/only-export-components
export function isReproPending(r: Reproduction): boolean {
  return r.status === 'running';
}

function Row({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-4 px-4 py-2 text-sm">
      <dt className="col-span-1 text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="col-span-2 break-all text-ink-900 dark:text-ink-50">{children}</dd>
    </div>
  );
}

function Warnings({ warnings }: { warnings: ReproWarning[] }) {
  const { t } = useTranslation('runs');
  if (warnings.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm" aria-label={t('repro.title')}>
      {warnings.map((w) => (
        <li key={w.code} className={w.severity === 'warning' ? 'text-warn-700 dark:text-warn-400' : 'text-ink-500 dark:text-ink-400'}>
          {t(`repro.warn.${w.code}` as 'repro.warn.no_seed', { defaultValue: w.code })}
        </li>
      ))}
    </ul>
  );
}

function ReproductionReport({ r }: { r: Reproduction }) {
  const { t } = useTranslation('runs');
  const rep = r.report;
  const verdict = t(`repro.verdict.${r.status}`);
  return (
    <div className="space-y-2 border-t border-ink-100 py-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className={r.status === 'reproduced' ? 'pill-success' : r.status === 'running' ? 'pill-neutral' : 'pill-danger'}>
          {verdict}
        </span>
        {rep?.trials && (
          <span>
            {t('repro.report.trials', { matching: rep.trials.trials_matching, total: rep.trials.trials_compared })}
          </span>
        )}
        {r.new_run_id && (
          <Link className="link" to={`/runs/${r.new_run_id}`}>
            {t('repro.report.openRun')}
          </Link>
        )}
      </div>
      {rep?.explanations && rep.explanations.length > 0 && (
        <ul className="list-disc pl-5 text-sm">
          {rep.explanations.map((c) => (
            <li key={c}>{t(`repro.explain.${c}` as 'repro.explain.unknown', { defaultValue: c })}</li>
          ))}
        </ul>
      )}
      {rep?.environment && (
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {rep.environment.same
            ? t('repro.report.envSame')
            : t('repro.report.envChanged', {
                count: rep.environment.changed.length,
                added: rep.environment.added.length,
                removed: rep.environment.removed.length,
              })}
        </p>
      )}
      {rep?.trials?.pairs
        .filter((p) => !p.match && p.metrics.length > 0)
        .slice(0, 6)
        .map((p) => (
          <details key={`${p.model_id}-${p.kind}-${p.name}`}>
            <summary className="cursor-pointer text-sm">{p.name}</summary>
            <table className="mt-1 w-full text-xs">
              <thead>
                <tr className="text-left text-ink-500 dark:text-ink-400">
                  <th>{t('repro.report.metric')}</th>
                  <th className="text-right">{t('repro.report.original')}</th>
                  <th className="text-right">{t('repro.report.repeated')}</th>
                  <th className="text-right">{t('repro.report.diff')}</th>
                </tr>
              </thead>
              <tbody>
                {p.metrics
                  .filter((m) => !m.ok)
                  .map((m) => (
                    <tr key={m.metric}>
                      <td>{m.metric}</td>
                      <td className="text-right tabular-nums">{formatDecimal(m.original, 6)}</td>
                      <td className="text-right tabular-nums">{formatDecimal(m.repeated, 6)}</td>
                      <td className="text-right tabular-nums">{m.rel_diff.toExponential(2)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </details>
        ))}
    </div>
  );
}

function Record({ rec }: { rec: ReproRecord }) {
  const { t } = useTranslation('runs');
  const hw = rec.hardware ?? {};
  const seeds = formatSeeds(rec.seeds ?? {});
  const none = t('repro.none');
  return (
    <dl className="divide-y divide-ink-100 dark:divide-ink-800">
      <Row
        label={
          <span className="inline-flex items-center gap-1">
            {t('repro.dataHash')}
            <HelpTip id="runs.dataHash" />
          </span>
        }
      >
        <span className="font-mono text-xs">{rec.data_hash ?? none}</span>
        {rec.data_version != null && <span className="ml-2 text-xs">{t('repro.dataVersion')} {rec.data_version}</span>}
      </Row>
      <Row label={t('repro.dataSource')}>
        <span className="text-xs">{JSON.stringify(rec.data_ref ?? {})}</span>
      </Row>
      <Row label={t('repro.specVersion')}>
        {rec.pipeline_spec_id ? `${shortHash(rec.pipeline_spec_id, 8)} v${rec.pipeline_spec_version ?? ''}` : none}
      </Row>
      <Row label={t('repro.code')}>
        {rec.git_commit ? (
          <>
            <span className="font-mono text-xs">{shortHash(rec.git_commit, 12)}</span>
            {rec.git_dirty && <span className="ml-2 text-warn-700 dark:text-warn-400">{t('repro.dirty')}</span>}
          </>
        ) : (
          none
        )}
      </Row>
      <Row label={t('repro.environment')}>
        {rec.environment ? (
          <>
            {t('repro.python')} {rec.environment.python_version} · {t('repro.packages', { count: rec.environment.package_count })}
            <div className="font-mono text-xs text-ink-500 dark:text-ink-400">
              {Object.entries(rec.environment.engine_versions)
                .map(([k, v]) => `${k} ${v}`)
                .join(' · ')}
            </div>
          </>
        ) : (
          none
        )}
      </Row>
      <Row label={t('repro.image')}>
        <span className="font-mono text-xs">{rec.image_digest ?? none}</span>
      </Row>
      <Row label={t('repro.seeds')}>{seeds.length ? seeds.join(', ') : t('repro.noSeeds')}</Row>
      <Row label={t('repro.hardware')}>
        {[
          hw.cpu_count ? t('repro.cpus', { count: hw.cpu_count }) : null,
          hw.memory_gb ? t('repro.ram', { value: hw.memory_gb }) : null,
          hw.gpu_count ? t('repro.gpus', { count: hw.gpu_count }) : null,
        ]
          .filter(Boolean)
          .join(' · ') || none}
      </Row>
    </dl>
  );
}

export function RunReproCard({ runId, terminal }: { runId: string; terminal: boolean }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const repro = useQuery({ queryKey: ['repro', runId], queryFn: () => reproApi.get(runId) });
  const reps = useQuery({
    queryKey: ['reproductions', runId],
    queryFn: () => reproApi.list(runId),
    refetchInterval: (q) => ((q.state.data ?? []).some(isReproPending) ? 3000 : false),
  });
  const cost = useQuery({ queryKey: ['run-cost', runId], queryFn: () => costsApi.runCost(runId), retry: false });
  const [rtol, setRtol] = useState('1e-6');
  const [allowData, setAllowData] = useState(false);
  const go = useMutation({
    mutationFn: () => reproApi.reproduce(runId, { rtol: Number(rtol) || undefined, allow_data_change: allowData }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['reproductions', runId] }),
  });
  const data = repro.data;
  const warnings = data?.warnings ?? [];
  const download = (fmt: EnvFormat) => downloadFile(reproApi.environmentUrl(runId, fmt), ENV_FILES[fmt]);
  return (
    <Card
      header={
        <>
          <span>{t('repro.title')}</span>
          <HelpTip id="runs.reproducibility" />
          {cost.data?.priced && (
            <span className="ml-auto text-xs font-normal text-ink-500 dark:text-ink-400">
              {formatMoney(cost.data.cost, cost.data.currency)}
            </span>
          )}
        </>
      }
    >
      <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('repro.hint')}</p>
      {repro.error && <p className="error">{errorMessage(repro.error)}</p>}
      {data && !data.recorded && <p className="text-sm">{t('repro.notRecorded')}</p>}
      {data?.run && <Record rec={data.run} />}
      {data && data.environments_used > 1 && (
        <p className="mt-2 text-xs">{t('repro.environments', { count: data.environments_used })}</p>
      )}
      <div className="mt-3">
        <Warnings warnings={warnings} />
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        {data?.environments_used ? (
          (['requirements', 'conda', 'json'] as const).map((f) => (
            <Button key={f} icon={Download} onClick={() => download(f)}>
              {t(`repro.${f === 'requirements' ? 'reqs' : f}` as 'repro.reqs')}
            </Button>
          ))
        ) : null}
        {data?.environments_used ? <HelpTip id="runs.envLock" /> : null}
        <label className="text-xs">
          <span className="field">{t('repro.toleranceLabel')}</span>
          <input className="input w-24" value={rtol} onChange={(e) => setRtol(e.target.value)} />
        </label>
        <label className="flex items-center gap-1.5 text-xs">
          <input type="checkbox" checked={allowData} onChange={(e) => setAllowData(e.target.checked)} />
          {t('repro.allowDataChange')}
        </label>
        <Button icon={RotateCcw} variant="primary" disabled={!terminal || go.isPending} onClick={() => go.mutate()}>
          {go.isPending ? t('repro.reproducing') : t('repro.reproduce')}
        </Button>
        <HelpTip id="runs.reproduce" />
      </div>
      {go.isSuccess && <p className="mt-2 text-sm text-success-600">{t('repro.started')}</p>}
      {go.error && <p className="error mt-2">{errorMessage(go.error)}</p>}
      {reps.data && reps.data.length > 0 && (
        <div className="mt-4">
          <h3 className="h-section">{t('repro.history')}</h3>
          {reps.data.map((r) => (
            <ReproductionReport key={r.id} r={r} />
          ))}
        </div>
      )}
    </Card>
  );
}

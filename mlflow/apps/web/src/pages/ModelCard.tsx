/**
 * Model Card — per-model deep-dive at /runs/:runId/model-card.
 *
 * Layout:
 *   h1 · description (breadcrumb comes from the nav registry)
 *   [KPI strip from leaderboard]
 *   [Tabs: Diagnostics | Explainability | Curves | Raw]
 *   [grid of <PlotlyFigure> cards]
 *
 * Pre-flight: the Plot endpoints all 404 if the run hasn't been
 * "promoted" yet — i.e., the trained pipeline isn't yet a Pipeline
 * row in the workspace's registry. We detect that via a probe on
 * the first plot kind. If the probe 404s with the well-known
 * "No saved pipeline" detail, we replace the entire plots area
 * with a single empty state + "Promote this run" button (modal).
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { useTranslation } from 'react-i18next';
import { useRunLinks } from '@/nav/runLinks';

import { plotsApi, registryApi, runsApi } from '../api/endpoints';
import { errorMessage } from '../api/client';
import { PlotlyFigure } from '../components/PlotlyFigure';
import { Dialog } from '../components/Dialog';
import type { PlotEnvelope, PlotRegistry } from '../api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { formatFixed, formatInteger } from '@/i18n/format';
import { plotTitleKey } from './plotTitles';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { MetricHelp } from '@/components/MetricHelp';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type Tab = 'diagnostics' | 'explainability' | 'curves' | 'raw';

const TAB_DISPATCH: Record<string, Record<Tab, string[]>> = {
  classification: {
    diagnostics: ['confusion_matrix', 'roc_curve', 'pr_curve', 'class_distribution'],
    explainability: ['feature_importance', 'permutation_importance'],
    curves: ['calibration_curve', 'threshold_curve', 'lift_curve', 'gain_curve'],
    raw: [],
  },
  regression: {
    diagnostics: ['prediction_error', 'residuals', 'residuals_distribution'],
    explainability: ['feature_importance', 'permutation_importance'],
    curves: ['learning_curve'],
    raw: [],
  },
  clustering: {
    diagnostics: ['cluster_distribution', 'silhouette_plot'],
    explainability: [],
    curves: ['elbow_curve', 'silhouette_curve'],
    raw: ['embedding_2d'],
  },
  anomaly: {
    diagnostics: ['score_distribution'],
    explainability: [],
    curves: [],
    raw: ['anomaly_map'],
  },
  time_series: {
    diagnostics: ['forecast', 'residual_diagnostics'],
    explainability: [],
    curves: ['decomposition', 'acf', 'pacf'],
    raw: [],
  },
};

function isNoPipelineError(err: unknown): boolean {
  const msg = errorMessage(err).toLowerCase();
  return (
    msg.includes('no saved pipeline') ||
    msg.includes('promote') ||
    msg.includes('not yet promoted')
  );
}

// ─── Plot card ────────────────────────────────────────────────────

function PlotCard({ runId, kind }: { runId: string; kind: string }) {
  const { t } = useTranslation('runs');
  const titleKey = plotTitleKey(kind);
  const q = useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'plots', kind],
    queryFn: () => plotsApi.forRun(runId, kind),
    enabled: !!runId,
    staleTime: 60_000,
    retry: false,
  });

  return (
    <PlotlyFigure
      figure={q.data?.figure}
      loading={q.isLoading}
      error={q.error ?? undefined}
      onRetry={() => q.refetch()}
      title={titleKey ? t(titleKey) : kind}
    />
  );
}

// ─── KPI strip ────────────────────────────────────────────────────

function KpiStrip({ leaderboard }: { leaderboard: unknown }) {
  const { t } = useTranslation('runs');
  const tiles = useMemo<Array<{ label: string; value: string }>>(() => {
    const arr: unknown[] = Array.isArray(leaderboard) ? leaderboard : [];
    // The baseline (dummy model) row can sort first; it is a reference
    // point, never the model this card describes.
    const top = arr.find(
      (r): r is Record<string, unknown> =>
        !!r && typeof r === 'object' && !(r as Record<string, unknown>).Baseline,
    );
    if (!top) return [];
    const out: Array<{ label: string; value: string }> = [];
    for (const [k, v] of Object.entries(top)) {
      if (k === 'Model') continue;
      if (typeof v === 'number') {
        out.push({ label: k, value: Number.isInteger(v) ? formatInteger(v) : formatFixed(v, 4) });
      }
      if (out.length >= 6) break;
    }
    return out;
  }, [leaderboard]);

  if (tiles.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 bg-white dark:bg-ink-900 px-4 py-3 text-sm text-ink-500 dark:text-ink-400">
        {t('modelCard.kpiEmpty')}
      </div>
    );
  }

  return (
    <div
      className="grid gap-px rounded-xl overflow-hidden bg-ink-200 dark:bg-ink-800 border border-ink-200 dark:border-ink-800"
      style={{ gridTemplateColumns: `repeat(${tiles.length}, minmax(0, 1fr))` }}
    >
      {tiles.map((tile) => (
        <div key={tile.label} className="bg-white dark:bg-ink-900 px-4 py-3">
          <div className="inline-flex items-center gap-1 text-xs font-medium text-ink-500 dark:text-ink-400 uppercase tracking-wider">
            {tile.label}
            <MetricHelp metric={tile.label} />
          </div>
          <div className="mt-1 text-2xl font-semibold text-ink-900 dark:text-ink-50 tabular-nums">
            {tile.value}
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── Promote dialog ───────────────────────────────────────────────

function PromoteDialog({
  runId,
  workspaceId,
  open,
  onClose,
  onSuccess,
}: {
  runId: string;
  workspaceId?: string;
  open: boolean;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const { t } = useTranslation('runs');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const existing = useQuery({
    queryKey: ['registered-models', workspaceId],
    queryFn: () => registryApi.list(workspaceId!),
    enabled: open && !!workspaceId,
    retry: false,
  });
  const sameName = existing.data?.find((m) => m.name === name.trim());

  useEffect(() => {
    if (!open) {
      setName('');
      setDescription('');
    }
  }, [open]);

  const promote = useMutation({
    mutationFn: () =>
      runsApi.promote(runId, {
        name: name.trim(),
        description: description.trim() || undefined,
      }),
    onSuccess: () => {
      onSuccess();
      onClose();
    },
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('modelCard.promoteTitle')}
      description={t('modelCard.promoteDescription')}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) promote.mutate();
        }}
        className="space-y-4"
      >
        <div>
          <HelpLabel htmlFor="promote-name" help="runs.mcPipelineName">
            {t('modelCard.pipelineName')} <span className="text-ink-500 dark:text-ink-400 font-normal">*</span>
          </HelpLabel>
          <input
            id="promote-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('modelCard.pipelineNamePlaceholder')}
            autoFocus
            required
            maxLength={128}
          />
          {sameName && (
            <p className="mt-1 text-[12.5px] text-ink-600 dark:text-ink-300" role="status">
              {sameName.current_version != null
                ? t('modelCard.nameExistsNext', { name: sameName.name, next: sameName.current_version + 1 })
                : t('modelCard.nameExists', { name: sameName.name })}
            </p>
          )}
          {name.length >= 100 && (
            <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">
              {t('modelCard.nameCount', { count: name.length, max: 128 })}
            </p>
          )}
        </div>
        <div>
          <HelpLabel htmlFor="promote-desc" help="runs.mcDescription">
            {t('fields.description', { ns: 'common' })}
          </HelpLabel>
          <textarea
            id="promote-desc"
            className="input resize-none"
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t('modelCard.descriptionPlaceholder')}
          />
        </div>
        {promote.error && <ErrorBanner error={promote.error} />}
        <div className="flex items-center justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="btn-ghost">
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="submit"
            className="btn-primary"
            disabled={promote.isPending || !name.trim()}
          >
            {promote.isPending ? t('modelCard.promoting') : t('modelCard.promoteSubmit')}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

// ─── Empty state for "no pipeline" ────────────────────────────────

function NoPipelineEmptyState({
  onPromote,
  canPromote,
  runId,
}: {
  onPromote: () => void;
  /** Viewers cannot promote: the button is replaced by a note. */
  canPromote: boolean;
  runId: string;
}) {
  const links = useRunLinks();
  const { t } = useTranslation('runs');
  return (
    <div className="rounded-xl bg-white dark:bg-ink-900 border border-dashed border-ink-300 dark:border-ink-700 px-6 py-14 text-center">
      <div className="mx-auto h-12 w-12 rounded-xl bg-accent-50 dark:bg-accent-500/15 text-accent-600 dark:text-accent-400 flex items-center justify-center mb-4">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
             strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M12 2v6 M5 9l7-7 7 7 M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6" />
        </svg>
      </div>
      <h3 className="inline-flex items-center gap-1.5 text-base font-semibold text-ink-900 dark:text-ink-50">
        {t('modelCard.notPromotedTitle')}
        <HelpTip id="runs.promote" />
      </h3>
      <p className="mt-2 text-sm text-ink-500 dark:text-ink-400 max-w-xl mx-auto">{t('modelCard.notPromotedBody')}</p>
      {!canPromote && (
        <p className="mt-2 text-sm text-ink-500 dark:text-ink-400">{t('modelCard.promoteViewerOnly')}</p>
      )}
      <div className="mt-6 flex items-center justify-center gap-2">
        {canPromote && (
          <button type="button" onClick={onPromote} className="btn-primary">
            {t('modelCard.promoteTitle')}
          </button>
        )}
        <Link to={links.results(runId)} className="btn-ghost">
          {t('modelCard.backToRun')}
        </Link>
      </div>
    </div>
  );
}

// ─── Main page ────────────────────────────────────────────────────

/**
 * The model-card body (KPI strip + plot tabs, or the not-promoted empty
 * state), reusable as a tab panel. `onNeedsPromotion` lets the page header
 * hide its "back to run" button while the empty state shows its own.
 */
export function ModelCardPanel({
  runId,
  onNeedsPromotion,
}: {
  runId: string;
  onNeedsPromotion?: (needs: boolean) => void;
}) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('diagnostics');
  const [promoteOpen, setPromoteOpen] = useState(false);

  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
  });
  // Promoting changes the workspace registry: editors only.
  const { canEdit } = useProjectAccess(run.data?.project_id);

  const registry = useQuery<PlotRegistry, Error>({
    queryKey: ['plots', 'registry'],
    queryFn: () => plotsApi.registry(),
    staleTime: 5 * 60_000,
  });

  const taskKey = useMemo(() => {
    const r = run.data;
    if (!r) return '';
    const snap = (r.snapshot ?? {}) as Record<string, unknown>;
    const task =
      (snap.task as string | undefined) ??
      (snap.task_type as string | undefined) ??
      '';
    return task.toLowerCase();
  }, [run.data]);

  const dispatch = TAB_DISPATCH[taskKey] ?? null;

  const supported = useMemo(() => {
    const set = new Set(registry.data?.tasks?.[taskKey] ?? []);
    if (!dispatch) return null;
    return {
      diagnostics: dispatch.diagnostics.filter((k) => set.has(k)),
      explainability: dispatch.explainability.filter((k) => set.has(k)),
      curves: dispatch.curves.filter((k) => set.has(k)),
      raw: dispatch.raw.filter((k) => set.has(k)),
    } as Record<Tab, string[]>;
  }, [dispatch, registry.data, taskKey]);

  const tabs = useMemo(() => {
    if (!supported) return [];
    return (
      [
        { key: 'diagnostics' as const, label: t('plotCategories.diagnostics') },
        { key: 'explainability' as const, label: t('plotCategories.explainability') },
        { key: 'curves' as const, label: t('plotCategories.curves') },
        { key: 'raw' as const, label: t('plotCategories.raw') },
      ]
    )
      .filter(({ key }) => supported[key].length > 0)
      .map(({ key, label }) => ({ key, label, kinds: supported[key] }));
  }, [supported, t]);

  const activeKinds = supported?.[tab] ?? [];

  // Pre-flight: probe the first available plot to detect the
  // "no promoted pipeline" situation without rendering 4 broken cards.
  const probeKind = activeKinds[0] ?? '';
  const probe = useQuery<PlotEnvelope, Error>({
    queryKey: ['runs', runId, 'plots', probeKind],
    queryFn: () => plotsApi.forRun(runId, probeKind),
    enabled: !!runId && !!probeKind,
    staleTime: 60_000,
    retry: false,
  });

  const needsPromotion = probe.isError && isNoPipelineError(probe.error);
  useEffect(() => {
    onNeedsPromotion?.(needsPromotion);
  }, [needsPromotion, onNeedsPromotion]);

  const handlePromoteSuccess = () => {
    // Re-fetch all plots for this run + the registry, and the lists that show
    // the new pipeline (same set as the trial page's promote).
    qc.invalidateQueries({ queryKey: ['runs', runId] });
    qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
    qc.invalidateQueries({ queryKey: ['pipelines'] });
    qc.invalidateQueries({
      predicate: (q) => {
        const k = q.queryKey;
        return Array.isArray(k) && k[0] === 'runs' && k[1] === runId && k[2] === 'plots';
      },
    });
  };

  return (
    <div className="space-y-8">
      {/* ─── KPI strip ────────────────────────────────────────── */}
      <KpiStrip leaderboard={run.data?.leaderboard} />

      {/* ─── Body: empty state or plots grid ─────────────────── */}
      {needsPromotion ? (
        <NoPipelineEmptyState
          runId={runId}
          onPromote={() => setPromoteOpen(true)}
          canPromote={canEdit}
        />
      ) : tabs.length > 0 ? (
        <>
          {/* Tabs */}
          <div
            role="tablist"
            className="flex gap-1 border-b border-ink-200 dark:border-ink-800"
          >
            {tabs.map(({ key, label }) => (
              <button
                key={key}
                role="tab"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`px-3.5 py-2 text-sm font-medium transition-colors border-b-2 -mb-px ${
                  tab === key
                    ? 'border-ink-900 dark:border-ink-50 text-ink-900 dark:text-ink-50'
                    : 'border-transparent text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Plot grid */}
          <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
            {activeKinds.map((kind) => (
              <PlotCard key={kind} runId={runId} kind={kind} />
            ))}
          </div>
        </>
      ) : (
        <div className="card text-sm text-ink-500 dark:text-ink-400">
          {!taskKey
            ? t('modelCard.loadingRun')
            : t('modelCard.noPlots', { task: taskKey })}
        </div>
      )}

      <PromoteDialog
        runId={runId}
        workspaceId={run.data?.workspace_id ?? undefined}
        open={promoteOpen && canEdit}
        onClose={() => setPromoteOpen(false)}
        onSuccess={handlePromoteSuccess}
      />
    </div>
  );
}

// ─── Standalone page (/runs/:runId/model-card) ────────────────────
// Kept for the old URL (N2 redirects it to the trial's Model card tab).

export function ModelCard() {
  const { t } = useTranslation('runs');
  const { runId = '' } = useParams<{ runId: string }>();
  const [needsPromotion, setNeedsPromotion] = useState(false);
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
  });

  return (
    <div className="space-y-8">
      <PageHeader
        title={<WithHelp id="runs.modelCard">{t('modelCard.title')}</WithHelp>}
        meta={
          run.data?.status === 'succeeded'
            ? t('modelCard.subtitle', { id: runId.slice(0, 8) })
            : t('forecastWorkbench.awaiting')
        }
        secondary={needsPromotion ? [] : [{ label: t('modelCard.backToRun'), to: `/runs/${runId}` }]}
      />
      <ModelCardPanel runId={runId} onNeedsPromotion={setNeedsPromotion} />
    </div>
  );
}

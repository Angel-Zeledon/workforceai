/**
 * No-raw-literal coverage for the run / results components (group C, ns `runs`).
 * The pages have their own file: src/pages/runs.i18n.test.tsx.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import type { EnsembleOptions, StepCard } from '@/api/types';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  trials: vi.fn(),
  events: vi.fn(),
  trialPlot: vi.fn(),
  ensembleOptions: vi.fn(),
  createEnsemble: vi.fn(),
  models: vi.fn(),
  debugRun: vi.fn(),
  explainRun: vi.fn(),
  recommendations: vi.fn(),
  recommendationDismissals: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: api.get,
    trials: api.trials,
    events: api.events,
    trialPlot: api.trialPlot,
    ensembleOptions: api.ensembleOptions,
    createEnsemble: api.createEnsemble,
  },
  describeApi: { models: api.models },
  llmApi: { debugRun: api.debugRun, explainRun: api.explainRun },
  dataSourcesApi: { recommendations: api.recommendations },
  pipelineSpecsApi: { recommendationDismissals: api.recommendationDismissals },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

import { TrainingChip } from './TrainingChip';
import { TrainingOverlay } from './TrainingOverlay';
import { TrainingChart } from './TrainingChart';
import { Leaderboard } from './Leaderboard';
import { PlotlyFigure } from './PlotlyFigure';
import { EventStream } from './EventStream';
import { EventLogDrawer } from './EventLogDrawer';
import { RunRunningCard } from './RunRunningCard';
import { FailureDebuggerCard } from './FailureDebuggerCard';
import { RunExplainerCard } from './RunExplainerCard';
import { AnomalyScoreCard } from './AnomalyScoreCard';
import { RecommendationsPanel } from './RecommendationsPanel';
import { EnsembleActionBar, EnsembleDialog } from './ensembles/EnsembleActions';
import { BlendDialog, EnsembleDialog as TrialEnsembleDialog, StackDialog, TuneDialog } from './TrialActionDialog';
import { TrialsCard } from './TrialsCard';

// ─── fake WebSocket (same shape as EventStream.test.tsx) ──────────────

type Handler = (ev: { data?: string; code?: number }) => void;
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: Handler | null = null;
  onmessage: Handler | null = null;
  onclose: Handler | null = null;
  onerror: Handler | null = null;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  _open() {
    this.onopen?.({});
  }
  _message(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
  close() {}
}
const realWS = globalThis.WebSocket;

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

const ADVICE = {
  provider: 'anthropic',
  model_name: 'claude-sonnet-4-5',
  latency_ms: 42,
  response_json: {
    suggested_config_json: { next_actions: ['tune_rf'] },
    suggested_action: 'Tune the random forest next.',
    reasoning_summary: 'Random forest won by a wide margin.',
    risk_flags: ['tiny_margin'],
  },
};

const trialRow = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1',
  model_id: id,
  name: id,
  rank: 1,
  metrics: { Accuracy: 0.9123 },
  is_best: false,
  is_baseline: false,
  status: 'succeeded',
  fitted_pipeline_id: 'fp',
  has_artifact: true,
  kind: 'compare',
  ...over,
});

const ENSEMBLE_OPTIONS = {
  supported: true,
  reason: null,
  task: 'classification',
  min_members: 2,
  blend_methods: [
    { id: 'soft', label: 'soft', description: 'proba' },
    { id: 'hard', label: 'hard', description: 'vote' },
  ],
  meta_learners: [{ id: 'lr', name: 'Logistic Regression' }],
  trials: [
    { id: 'a', supports_proba: true },
    { id: 'b', supports_proba: false },
  ],
} as unknown as EnsembleOptions;

/** Durations / sizes come from the shared formatters (unit abbreviations). */
// Numbers, durations and clock times (12 h clocks end in AM / PM).
const NUMERIC = /\d[\d.,:]*\s?(ms|s|m|h|AM|PM)?(\s\d+[smh])?/;

class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', FakeResizeObserver);
  Element.prototype.scrollIntoView = () => {};
  FakeWebSocket.instances = [];
  // @ts-expect-error test double
  globalThis.WebSocket = FakeWebSocket;
  useAuthStore.setState({ accessToken: 'tok', refreshToken: null, user: null });
});
afterEach(() => {
  vi.unstubAllGlobals();
  globalThis.WebSocket = realWS;
  vi.clearAllMocks();
});

describe('no raw literals: live training', () => {
  it('training overlay and chip, running', async () => {
    api.get.mockResolvedValue({ status: 'running', error: null });
    api.trials.mockResolvedValue({
      items: [
        { id: 'lr', model_id: 'lr', status: 'succeeded', duration_ms: 60000, is_baseline: false },
        { id: 'rf', model_id: 'rf', status: 'running', duration_ms: null, is_baseline: false },
      ],
    });
    renderPseudo(
      <>
        <TrainingOverlay runId="r1" onBackground={() => {}} onBackToAlgorithms={() => {}} />
        <TrainingChip runId="r1" onDismiss={() => {}} />
      </>,
      { wrapper },
    );
    await screen.findByText(pseudo('About 1 min left'));
    await screen.findByText(pseudo('Training · 2 of 2'));
    expectNoRawLiterals(document.body, { allow: ['· rf'] });
  });

  it('training overlay, failed', async () => {
    api.get.mockResolvedValue({ status: 'cancelled', error: null });
    api.trials.mockResolvedValue({ items: [] });
    renderPseudo(
      <TrainingOverlay runId="r1" onBackground={() => {}} onBackToAlgorithms={() => {}} />,
      { wrapper },
    );
    await screen.findByText(pseudo('The run was cancelled.'));
    expectNoRawLiterals();
  });

  it('running card with compare progress', async () => {
    api.events.mockResolvedValue([
      { kind: 'model.compare.started', payload: { n_candidates: 4 }, message: null },
      { kind: 'model.compared', payload: { status: 'succeeded' }, duration_ms: 1000, message: null },
      { kind: 'model.compared', payload: { status: 'failed' }, duration_ms: 1000, message: null },
    ]);
    renderPseudo(
      <RunRunningCard runId="r1" status="running" startedAt={new Date(Date.now() - 5000).toISOString()} />,
      { wrapper },
    );
    await screen.findByText(pseudo('(1 failed)'));
    // The stage line shows an unmapped event kind verbatim (engine identifier).
    expectNoRawLiterals(document.body, { allow: ['model.compared', NUMERIC] });
  });

  it('event stream and training chart, live', async () => {
    renderPseudo(
      <>
        <EventStream runId="r1" />
        <TrainingChart runId="r1" />
      </>,
      { wrapper },
    );
    act(() => {
      for (const ws of FakeWebSocket.instances) ws._open();
      FakeWebSocket.instances[0]._message({
        kind: 'experiment.started',
        message: 'Starting classification experiment',
        timestamp: 1_700_000_000,
        duration_ms: 3500,
      });
    });
    await screen.findByText(pseudo('1 event'));
    await screen.findByText(pseudo('Waiting for trial results…'));
    expectNoRawLiterals(document.body, {
      allow: ['EXPERIMENT STARTED', 'Starting classification experiment', NUMERIC],
    });
  });

  it('event log drawer with known and failed events', async () => {
    renderPseudo(<EventLogDrawer runId="r1" open onClose={() => {}} />, { wrapper });
    act(() => {
      FakeWebSocket.instances[0]._open();
      FakeWebSocket.instances[0]._message({
        kind: 'model.compared',
        payload: { status: 'failed' },
        message: 'lr failed',
        timestamp: 1_700_000_000,
        duration_ms: 120,
      });
    });
    await screen.findByText(pseudo('Model failed'));
    expectNoRawLiterals(document.body, { allow: ['lr failed', NUMERIC] });
  });
});

describe('no raw literals: results widgets', () => {
  it('leaderboard empty and plot placeholders', () => {
    renderPseudo(
      <>
        <Leaderboard rows={[]} />
        <PlotlyFigure figure={null} />
        <PlotlyFigure error={new Error('boom')} onRetry={() => {}} />
      </>,
    );
    expect(screen.getByText(pseudo('No data yet.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['boom'] });
  });

  it('AI cards after a response', async () => {
    api.debugRun.mockResolvedValue({
      ...ADVICE,
      response_json: { ...ADVICE.response_json, suggested_config_json: { a: 1 } },
    });
    api.explainRun.mockResolvedValue(ADVICE);
    renderPseudo(
      <>
        <FailureDebuggerCard runId="r1" />
        <RunExplainerCard runId="r1" />
      </>,
      { wrapper },
    );
    await userEvent.click(screen.getByRole('button', { name: pseudo('Diagnose') }));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Explain') }));
    await screen.findByText(pseudo('Suggested config'));
    await screen.findByText(pseudo('Ideas to try'));
    expectNoRawLiterals(document.body, {
      allow: [
        'Tune the random forest next.',
        'Random forest won by a wide margin.',
        'tiny_margin',
        'tune_rf',
        /anthropic · claude-sonnet-4-5 ·/,
        /\{\s*"a": 1\s*\}/,
      ],
    });
  });

  it('anomaly score card, empty and with a detector', async () => {
    api.trialPlot.mockResolvedValue({ figure: { data: [], layout: {} }, rows_scored: 50, rows_total: 200 });
    const { unmount } = renderPseudo(
      <AnomalyScoreCard runId="r1" trials={[]} nameOf={(t) => t.id} />,
      { wrapper },
    );
    expect(screen.getByText(pseudo('Anomaly score distribution'))).toBeInTheDocument();
    expectNoRawLiterals();
    unmount();
    renderPseudo(
      <AnomalyScoreCard
        runId="r1"
        trials={[
          { id: 'iforest', status: 'succeeded', has_artifact: true },
          { id: 'knn', status: 'succeeded', has_artifact: true },
        ]}
        nameOf={(t) => t.id}
      />,
      { wrapper },
    );
    await screen.findByText(pseudo('Scores of a random sample of 50 of 200 rows.'));
    expectNoRawLiterals(document.body, { allow: ['iforest', 'knn'] });
  });

  it('recommendations panel', async () => {
    api.recommendations.mockResolvedValue({
      target_column: 'churn',
      recommendations: [
        {
          rule: 'drop_constant',
          step: { id: 's1', type: 'drop_columns', columns: [], params: {}, enabled: true },
          reasoning: 'Column flag is constant.',
        },
      ],
    });
    api.recommendationDismissals.mockResolvedValue({
      spec_family_id: 'fam',
      data_source_id: 'src',
      rules: [],
    });
    const catalog = new Map<string, StepCard>([
      ['drop_columns', { id: 'drop_columns', name: 'Drop columns', category: 'structural' } as StepCard],
    ]);
    renderPseudo(
      <RecommendationsPanel
        dataSourceId="src"
        pipelineSpecId="spec"
        targetColumn="churn"
        catalogById={catalog}
        onAccept={() => {}}
        onEditColumns={() => {}}
      />,
      { wrapper },
    );
    await screen.findByText('Column flag is constant.');
    expectNoRawLiterals(document.body, {
      allow: ['Drop columns', 'drop_constant', 'Column flag is constant.', 'churn'],
    });
  });
});

describe('no raw literals: trials and ensembles', () => {
  it('trials card table, chart and selection bar', async () => {
    api.get.mockResolvedValue({ id: 'r1', status: 'succeeded', snapshot: { task: 'classification' } });
    api.models.mockResolvedValue([{ id: 'lr', name: 'Logistic Regression' }]);
    api.trials.mockResolvedValue({
      run_id: 'r1',
      items: [
        trialRow('dummy', { is_baseline: true, rank: null, has_artifact: false, fitted_pipeline_id: null }),
        trialRow('lr', { is_best: true }),
        trialRow('blend1', { kind: 'blended', parent_trial_ids: ['lr', 'dummy'], rank: 2 }),
      ],
    });
    renderPseudo(<TrialsCard runId="r1" workspaceId="w1" />, { wrapper });
    await screen.findByText('Logistic Regression');
    await userEvent.click(screen.getByLabelText(pseudo('Select lr')));
    const allow = ['dummy', 'lr', 'blend1', 'Logistic Regression', 'Accuracy', '★', '#'];
    expectNoRawLiterals(document.body, { allow });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Chart') }));
    expectNoRawLiterals(document.body, { allow });
  });

  it('tune, bagging, blend and stack dialogs', async () => {
    api.ensembleOptions.mockResolvedValue(ENSEMBLE_OPTIONS);
    const picks = [
      { id: 'a', model_id: 'lr', metrics: { AUC: 0.9 }, is_best: true, has_artifact: true },
      { id: 'b', model_id: 'rf', metrics: { AUC: 0.8 }, is_best: false, has_artifact: false },
    ];
    renderPseudo(
      <>
        <TuneDialog open onClose={() => {}} runId="r1" trialId="a" modelLabel="lr" task="classification" />
        <TrialEnsembleDialog open onClose={() => {}} runId="r1" trialId="a" modelLabel="lr" />
        <BlendDialog
          open
          onClose={() => {}}
          runId="r1"
          availableTrials={picks}
          nameOf={(id) => id}
          primaryMetric="AUC"
        />
        <StackDialog
          open
          onClose={() => {}}
          runId="r1"
          availableTrials={[]}
          nameOf={(id) => id}
          primaryMetric="AUC"
        />
      </>,
      { wrapper },
    );
    await screen.findByRole('option', { name: 'Logistic Regression' });
    expectNoRawLiterals(document.body, {
      allow: [
        'lr',
        'rf',
        '★',
        'n_estimators',
        'Logistic Regression',
        /AUC [\d.,]+/,
        ...['Accuracy', 'AUC', 'Recall', 'Precision', 'F1', 'Kappa', 'MCC'],
      ],
    });
  });

  it('ensemble bar and blend dialog with a soft-voting blocker', async () => {
    renderPseudo(
      <>
        <EnsembleActionBar count={2} onCombine={() => {}} onClear={() => {}} />
        <EnsembleDialog
          open
          kind="blend"
          runId="r1"
          options={ENSEMBLE_OPTIONS}
          members={[
            { id: 'a', name: 'Logistic Regression' },
            { id: 'b', name: 'Ridge' },
          ]}
          onClose={() => {}}
          onCreated={() => {}}
        />
      </>,
      { wrapper },
    );
    await waitFor(() =>
      expect(
        screen.getAllByText(pseudo("Soft voting needs class probabilities, which Ridge doesn't provide.")).length,
      ).toBeGreaterThan(0),
    );
    expectNoRawLiterals(document.body, {
      allow: ['Logistic Regression', 'Ridge', 'soft', 'hard', 'proba', 'vote'],
    });
  });
});

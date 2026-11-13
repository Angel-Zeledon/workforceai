/**
 * No-raw-literal coverage for monitoring: alert rules, the drift dashboard,
 * drift alerts, drift reports with the analysis modal, and scheduled
 * retraining (namespace `monitoring`).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { DriftAlert, DriftSettings, RetrainDecision, RetrainSettings } from '@/api/types';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  rules: vi.fn(),
  metrics: vi.fn(),
  reports: vi.fn(),
  alerts: vi.fn(),
}));

const DEPLOYMENT = { id: 'd1', workspace_id: 'ws-1', endpoint_slug: 'churn-prod' };

const RULE = {
  id: 'rule-1',
  workspace_id: 'ws-1',
  deployment_id: 'd1',
  name: 'Slow p95',
  metric: 'p95_latency_ms',
  comparator: 'gt',
  threshold: 500,
  window_seconds: 300,
  destination_kind: 'slack',
  destination_config: {},
  enabled: true,
  last_fired_at: '2026-11-10T08:00:00Z',
  last_status: 'fired',
  last_error: 'Slack returned 404',
  created_at: null,
  created_by: 'u',
};

const DRIFT_SETTINGS: DriftSettings = {
  deployment_id: 'd1',
  deployment_label: 'churn-prod',
  external: false,
  schedule_id: 's1',
  enabled: true,
  interval_seconds: 600,
  cron: null,
  psi_threshold: 0.2,
  default_psi_threshold: 0.2,
  feature_thresholds: { age: 0.3 },
  min_samples: 500,
  reference_rows: 500,
  window_rows: 500,
  resolve_ratio: 0.8,
  resolve_after: 2,
  live_since: '2026-11-01T00:00:00Z',
  min_rows: 1000,
  logs_since_live: 240,
  last_run_at: '2026-11-10T00:00:00Z',
  last_status: 'error',
  last_error: 'boom',
  latest_report_at: null,
  features: [{ name: 'age', psi: 0.4, insufficient: true }],
};

const ALERT: DriftAlert = {
  id: 'a-1',
  workspace_id: 'ws-1',
  deployment_id: 'd1',
  deployment_label: 'prod-eu',
  drift_report_id: 'r-1',
  status: 'open',
  psi_threshold: 0.2,
  breached_features: [{ feature: 'age', psi: 0.41, threshold: 0.2 }],
  max_psi: 0.41,
  occurrences: 3,
  first_seen_at: '2026-11-10T00:00:00Z',
  last_seen_at: '2026-11-11T00:00:00Z',
  acknowledged_at: null,
  acknowledged_by: null,
  resolved_at: '2026-11-12T00:00:00Z',
  notifications: { webhook: 'queued', email: 'not_configured' },
  created_at: '2026-11-10T00:00:00Z',
};

const RETRAIN_SETTINGS: RetrainSettings = {
  deployment_id: 'd1',
  schedule_id: 's-1',
  enabled: true,
  interval_seconds: 7 * 86400,
  cron: null,
  pipeline_spec_id: null,
  primary_metric: null,
  effective_primary_metric: 'RMSE',
  higher_is_better: false,
  margin: 0.05,
  margin_type: 'relative',
  timeout_hours: 6,
  current_pipeline: { id: 'p-1', name: 'churn-model', version: 3 },
  resolved_pipeline_spec: { id: 'ps-2', name: 'churn', version: 2 },
  resolved_dataset: { id: 'ds-2', name: null, version: 4 },
  current_metrics: { RMSE: 10, R2: 0.5 },
  problems: [],
  last_run_at: '2026-11-10T00:00:00Z',
  last_status: 'error',
  last_error: 'Worker timeout',
};

const DECISION: RetrainDecision = {
  id: 'dec-1',
  deployment_id: 'd1',
  schedule_id: 's-1',
  run_id: 'run-9',
  status: 'promoted',
  primary_metric: 'RMSE',
  higher_is_better: false,
  margin: 0.05,
  margin_type: 'relative',
  current_value: 10,
  candidate_value: 9,
  candidate_trial_id: 't-1',
  candidate_model_id: 'rf',
  previous_pipeline: { id: 'p-1', name: 'churn-model', version: 3 },
  new_pipeline: { id: 'p-2', name: 'churn-model', version: 4 },
  pipeline_spec_id: 'ps-2',
  pipeline_spec_version: 2,
  dataset_id: 'ds-2',
  dataset_version: 4,
  reason: 'Candidate RMSE 9.0000 beats current 10.0000 by 1.0000.',
  created_at: '2026-11-11T00:00:00Z',
  decided_at: '2026-11-11T00:10:00Z',
};

const REPORT = {
  id: 'r-high',
  deployment_id: 'd1',
  window_start: '2026-11-03T00:00:00Z',
  window_end: '2026-11-10T00:00:00Z',
  drift_score: 0.31,
  drift_status: 'moderate',
  sample_size: 400,
  feature_drift_json: { amount: { score: 0.5, kind: 'psi' }, b: { score: 0.4, kind: 'psi' }, c: { score: 0, kind: 'insufficient_data' } },
  prediction_drift_json: null,
  created_at: '2026-11-10T00:00:00Z',
};

vi.mock('@/api/endpoints', () => ({
  deploymentsApi: { list: () => Promise.resolve([DEPLOYMENT]) },
  monitoringApi: {
    listRules: () => m.rules(),
    patchRule: () => Promise.resolve({}),
    deleteRule: () => Promise.resolve(),
    metrics: () => m.metrics(),
    createRule: () => Promise.resolve({}),
  },
  driftApi: { list: () => m.reports(), create: () => Promise.resolve({}) },
  driftAlertsApi: {
    settings: () => Promise.resolve(DRIFT_SETTINGS),
    saveSettings: () => Promise.resolve(DRIFT_SETTINGS),
    checkNow: () => Promise.resolve({ report: null, alert: null, message: null }),
    list: () => m.alerts(),
    listForWorkspace: () => m.alerts(),
    acknowledge: () => Promise.resolve({}),
  },
  retrainApi: {
    settings: () => Promise.resolve(RETRAIN_SETTINGS),
    saveSettings: () => Promise.resolve(RETRAIN_SETTINGS),
    decisions: () =>
      Promise.resolve({ items: [DECISION, { ...DECISION, id: 'dec-2', status: 'kept', new_pipeline: null, current_value: null, candidate_value: null }], total: 2 }),
  },
  schedulesApi: { runNow: () => Promise.resolve({}) },
  llmApi: {
    analyzeDrift: () =>
      Promise.resolve({
        provider: 'anthropic',
        model_name: 'claude-sonnet-4-5',
        latency_ms: 120,
        response_json: {
          suggested_config_json: {},
          suggested_action: 'INVESTIGATE: amount shifted',
          reasoning_summary: 'Amount moved.',
          risk_flags: ['concentrated_drift'],
        },
      }),
  },
}));
vi.mock('@/components/BackButton', () => ({ BackButton: () => null }));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => null }));

import { Monitoring } from './Monitoring';
import { DriftDashboard } from './DriftDashboard';
import { DriftAlertsPanel } from '@/components/monitoring/DriftAlertsPanel';
import { RetrainingPanel } from '@/components/monitoring/RetrainingPanel';
import { DriftReportsCard } from '@/components/DriftReportsCard';

const DATE = /^[A-Z][a-z]{2} \d{1,2}, \d{4}(, \d{1,2}:\d{2}\s?[AP]M)?$/;

function at(path: string, route: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={route} element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}
const plain = at('/', '/');

beforeEach(() => {
  m.rules.mockResolvedValue([RULE, { ...RULE, id: 'rule-2', name: 'Errors anywhere', deployment_id: null, enabled: false, last_status: null, last_fired_at: null, last_error: null, metric: 'error_rate', comparator: 'gte', threshold: 0.1, window_seconds: 3600, destination_kind: 'email' }]);
  m.metrics.mockResolvedValue({ points: [] });
  m.reports.mockResolvedValue([REPORT]);
  m.alerts.mockResolvedValue({ items: [ALERT], total: 1 });
});

afterEach(async () => {
  await act(() => i18n.changeLanguage('en'));
});

describe('no raw literals', () => {
  it('monitoring: rules, metric chart and the new-rule dialog', async () => {
    const user = userEvent.setup();
    renderPseudo(<Monitoring />, { wrapper: at('/workspaces/ws-1/monitoring', '/workspaces/:wsId/monitoring') });
    expect(await screen.findByText('Slow p95')).toBeInTheDocument();
    expect(screen.getByText(pseudo('Fired'))).toBeInTheDocument();
    const allow = ['Slow p95', 'Errors anywhere', 'p95_latency_ms', 'error_rate', 'churn-prod', 'Slack returned 404'];
    expectNoRawLiterals(document.body, { allow });

    await user.selectOptions(screen.getByRole('combobox'), 'd1');
    expect(await screen.findByText(pseudo(`No ${pseudo('p95 latency')} data in the last hour.`))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow });

    await user.click(screen.getByRole('button', { name: pseudo('New rule') }));
    expect(await screen.findByText(pseudo('New alert rule'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...allow, /^\{"webhook_url"[\s\S]*\}$/] });
  });

  it('monitoring: no rules yet', async () => {
    m.rules.mockResolvedValue([]);
    renderPseudo(<Monitoring />, { wrapper: at('/workspaces/ws-1/monitoring', '/workspaces/:wsId/monitoring') });
    expect(
      await screen.findByText(pseudo('No rules yet. Use New rule to send a Slack, email or webhook message when a metric crosses a limit.')),
    ).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['churn-prod'] });
  });

  it('drift dashboard with workspace alerts and reports', async () => {
    renderPseudo(<DriftDashboard />, { wrapper: at('/workspaces/ws-1/drift', '/workspaces/:wsId/drift') });
    expect(await screen.findByText('prod-eu')).toBeInTheDocument();
    expect(await screen.findByRole('table')).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['churn-prod', 'prod-eu', /^age [\d.]+ > [\d.]+$/, DATE],
    });
  });

  it('drift dashboard: no reports and no alerts', async () => {
    m.reports.mockResolvedValue([]);
    m.alerts.mockResolvedValue({ items: [], total: 0 });
    renderPseudo(<DriftDashboard />, { wrapper: at('/workspaces/ws-1/drift', '/workspaces/:wsId/drift') });
    expect(await screen.findByText(pseudo('No drift alerts'))).toBeInTheDocument();
    expect(
      await screen.findByText(pseudo('No drift reports yet. They appear once a deployment has enough live predictions to compare.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('drift alerts panel: thresholds card and alert log', async () => {
    renderPseudo(<DriftAlertsPanel deploymentId="d1" />, { wrapper: plain });
    expect(await screen.findByText(pseudo('Drift thresholds'))).toBeInTheDocument();
    expect(await screen.findByText(/age 0\.410 > 0\.2/)).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [/^age [\d.]+ > [\d.]+$/, DATE] });
  });

  it('retraining panel: schedule, decision log and the confirm dialog', async () => {
    const user = userEvent.setup();
    renderPseudo(<RetrainingPanel deploymentId="d1" />, { wrapper: plain });
    expect(await screen.findByText(pseudo('Promoted'))).toBeInTheDocument();
    const allow = [
      'RMSE',
      'R2',
      'rf',
      '(rf)',
      /^RMSE [\d.,]+ · R2 [\d.,]+$/,
      'Candidate RMSE 9.0000 beats current 10.0000 by 1.0000.',
      DATE,
    ];
    expectNoRawLiterals(document.body, { allow });
    await user.click(screen.getByRole('button', { name: pseudo('Run now') }));
    expect(await screen.findByText(pseudo('Retrain now'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow });
  });

  it('drift reports card: list, record form and the analysis modal', async () => {
    const user = userEvent.setup();
    renderPseudo(<DriftReportsCard deploymentId="d1" />, { wrapper: plain });
    expect(await screen.findByText(pseudo('moderate'))).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: pseudo('Record snapshot') }));
    const allow = [/^\{[\s\S]*\}$/, DATE, /^[A-Z][a-z]{2} \d{1,2}, \d{4} → [A-Z][a-z]{2} \d{1,2}, \d{4}$/];
    expectNoRawLiterals(document.body, { allow });

    await user.click(screen.getByRole('button', { name: `✨ ${pseudo('Analyze')}` }));
    expect(await screen.findByText(/INVESTIGATE/)).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [...allow, 'amount', 'b', 'c', 'psi', 'insufficient_data', 'INVESTIGATE: amount shifted', 'Amount moved.', 'concentrated_drift'],
    });
  });

  it('drift reports card: empty', async () => {
    m.reports.mockResolvedValue([]);
    renderPseudo(<DriftReportsCard deploymentId="d1" />, { wrapper: plain });
    expect(await screen.findByText(/\/api\/v1\/deployments\/d1\/drift-reports/)).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the monitoring page renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(<Monitoring />, { wrapper: at('/workspaces/ws-1/monitoring', '/workspaces/:wsId/monitoring') });
    expect(await screen.findByRole('heading', { name: 'Monitoreo' })).toBeInTheDocument();
    expect(await screen.findByText('Disparada')).toBeInTheDocument();
  });
});

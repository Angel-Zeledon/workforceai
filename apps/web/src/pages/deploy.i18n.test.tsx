/**
 * No-raw-literal coverage for deployments: the list and detail pages, the
 * deploy dialogs, the tester, prediction logs, batch predict and the
 * deploy & export panel (namespace `deploy`).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { BatchJob } from '@/api/types';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  deployments: vi.fn(),
  pipelineVersions: vi.fn(),
  batchList: vi.fn(),
  batchGet: vi.fn(),
  logs: vi.fn(),
}));

const DEPLOYMENT = {
  id: 'd1',
  workspace_id: 'ws-1',
  endpoint_slug: 'churn-prod',
  status: 'active',
  auth_mode: 'api-key',
  pipeline_id: 'p1',
  inference_count: 1234,
  error_count: 2,
  p50_latency_ms: 4.25,
  p95_latency_ms: null,
  last_inference_at: '2026-11-10T08:00:00Z',
  created_at: '2026-01-01T00:00:00Z',
};

const LOGS = {
  items: [
    { id: 'l1', created_at: '2026-11-10T08:00:00Z', status: 'ok', n_rows: 3, latency_ms: 2.5, request_id: 'req-11112222', error: null },
    { id: 'l2', created_at: '2026-11-10T08:01:00Z', status: 'error', n_rows: 1, latency_ms: null, request_id: 'req-33334444', error: 'ValueError: bad input' },
  ],
  total: 2,
};

function job(over: Partial<BatchJob> = {}): BatchJob {
  return {
    id: 'b-1',
    workspace_id: 'ws-1',
    deployment_id: 'd1',
    job_id: 'j-1',
    status: 'succeeded',
    input_format: 'csv',
    input_filename: 'customers.csv',
    input_bytes: 20,
    output_filename: 'customers_predictions.csv',
    n_rows: 1200,
    options: {},
    error: null,
    error_details: null,
    warnings: [],
    started_at: null,
    finished_at: null,
    created_at: '2026-11-11T00:00:00Z',
    created_by: 'u-1',
    download_url: null,
    ...over,
  };
}

const FAILED = job({
  id: 'b-2',
  status: 'failed',
  input_filename: 'march.csv',
  n_rows: null,
  error: 'input does not match the model schema',
  error_details: { missing_columns: ['income'], extra_columns: ['notes'], expected_columns: ['age', 'income'] },
});

// INT22: comments (govern2) have their own tests.
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => null }));
vi.mock('@/api/endpoints', () => ({
  predSinkApi: {
    get: () => Promise.resolve({ configured: false, table_name: 'predictions_churn_prod', limits: {}, columns: [] }),
    health: () => Promise.resolve({ deployment_id: 'd1', days: 30, columns: [], rows: [], kpis: {} }),
    destinations: () => Promise.resolve({ items: [], kinds: [] }),
  },
  featureStoreApi: { lookups: () => Promise.resolve([]), list: () => Promise.resolve([]) },
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'Acme' }) },
  deploymentsApi: {
    list: () => m.deployments(),
    get: () => Promise.resolve(DEPLOYMENT),
    remove: () => Promise.resolve(),
    endpoint: () =>
      Promise.resolve({
        deployment_id: 'd1',
        endpoint_slug: 'churn-prod',
        status: 'active',
        url: 'https://studio.test/api/v1/deployments/churn-prod/predict',
        method: 'POST',
        auth_mode: 'api-key',
        auth_header: 'X-API-Key',
        required_scope: 'predict',
        cors: true,
        openapi_url: 'https://studio.test/api/v1/openapi.json',
        docs_url: 'https://studio.test/api/docs',
        columns: [{ name: 'age', dtype: 'int64' }],
        target: 'churn',
        example_request: { rows: [{ age: 41 }] },
      }),
    create: () => Promise.resolve({ id: 'd2' }),
    rollback: () => Promise.resolve({}),
    predict: () =>
      Promise.resolve({
        predictions: [{ index: 0, prediction: 'yes', probabilities: { no: 0.2, yes: 0.8 } }],
        latency_ms: 3.14,
        request_id: 'req-abcdefgh-9999',
      }),
    predictionLogs: () => m.logs(),
  },
  apiKeysApi: { create: () => Promise.resolve({ token: 'pck_test' }) },
  pipelinesApi: {
    get: () => Promise.resolve({ id: 'p1', name: 'churn-pipeline', registered_model_id: 'm1' }),
    versions: () => m.pipelineVersions(),
    inputSchema: () =>
      Promise.resolve({
        columns: [
          { name: 'age', dtype: 'int' },
          { name: 'income', dtype: 'float' },
        ],
        sample_row: { age: 41, income: 52000 },
        target: 'churn',
      }),
  },
  llmApi: {
    reviewDeployment: () =>
      Promise.resolve({
        provider: 'anthropic',
        model_name: 'claude-sonnet-4-5',
        latency_ms: 99,
        response_json: {
          suggested_config_json: { replicas: 2 },
          suggested_action: 'APPROVE WITH CAVEATS: small training sample',
          reasoning_summary: 'Only 150 rows.',
          risk_flags: ['small_training_sample'],
        },
      }),
  },
  batchPredictionsApi: {
    create: () => new Promise(() => {}),
    get: () => m.batchGet(),
    list: () => m.batchList(),
    download: () => Promise.resolve(),
  },
  runsApi: {
    trialExport: () => Promise.resolve(),
    trialKit: () => Promise.resolve(),
    trialPromote: () => Promise.resolve({ id: 'p9' }),
  },
  trialsApi: { get: () => Promise.resolve({ id: 't1', fitted_pipeline_id: null }) },
  externalDeploymentsApi: {
    list: () =>
      Promise.resolve([
        {
          id: 'e1',
          workspace_id: 'ws-1',
          deployment_id: 'd9',
          trial_id: 't1',
          name: 'prod-ecs',
          platform: 'aws-ecs',
          url: null,
          key_prefix: 'pcm_ab12',
          key_active: true,
          key_rotated_at: null,
          last_ingest_at: null,
          record_count: 3,
          created_at: null,
          monitor_url: 'https://studio.test/api/v1/external-deployments/e1/predictions',
        },
      ]),
    create: () => Promise.resolve({}),
    rotateKey: () => Promise.resolve({}),
    remove: () => Promise.resolve(),
  },
}));
// Owned by other page groups, or covered by their own tests below / in monitoring.i18n.test.tsx.
vi.mock('@/components/modelmonitor/ModelMonitorPanel', () => ({ ModelMonitorPanel: () => null }));
vi.mock('@/components/monitoring/DriftAlertsPanel', () => ({ DriftAlertsPanel: () => null }));
vi.mock('@/components/monitoring/OutcomesPanel', () => ({ OutcomesPanel: () => null }));
vi.mock('@/components/monitoring/RetrainingPanel', () => ({ RetrainingPanel: () => null }));
vi.mock('@/components/DriftReportsCard', () => ({ DriftReportsCard: () => null }));
vi.mock('@/components/deploy/PublicFormCard', () => ({ PublicFormCard: () => null }));

import { Deployments } from './Deployments';
import { DeploymentDetail } from './DeploymentDetail';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { DeploymentReviewModal } from '@/components/DeploymentReviewModal';
import { DeploymentVersionsCard } from '@/components/DeploymentVersionsCard';
import { PredictTester } from '@/components/PredictTester';
import { PredictionLogsCard } from '@/components/PredictionLogsCard';
import { BatchPredictPanel } from '@/components/deploy/BatchPredictPanel';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';

const DATE = /^[A-Z][a-z]{2} \d{1,2}, \d{4}(, \d{1,2}:\d{2}\s?[AP]M)?$/;
const KITS = ['Docker', 'AWS ECS', 'AWS SageMaker', 'Azure Container Apps', 'Google Cloud Run', 'Kubernetes'];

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
  m.deployments.mockResolvedValue([DEPLOYMENT]);
  m.pipelineVersions.mockResolvedValue({
    items: [
      { id: 'p1', version: 2, model_id: 'rf', created_at: '2026-11-02T00:00:00Z', sha256: 'abcdef0123456789' },
      { id: 'p0', version: 1, model_id: 'lr', created_at: '2026-11-01T00:00:00Z', sha256: null },
    ],
  });
  m.batchList.mockResolvedValue([job(), FAILED, job({ id: 'b-3', status: 'running', input_filename: 'april.csv', n_rows: null, created_at: new Date().toISOString() })]);
  m.batchGet.mockResolvedValue(FAILED);
  m.logs.mockResolvedValue(LOGS);
});

afterEach(async () => {
  await act(() => i18n.changeLanguage('en'));
});

describe('no raw literals', () => {
  it('deployments list', async () => {
    renderPseudo(<Deployments />, { wrapper: at('/workspaces/ws-1/deployments', '/workspaces/:wsId/deployments') });
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('link', { name: 'churn-prod' })).toBeInTheDocument();
    expect(within(table).getByText(pseudo('API key'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme', 'churn-prod', DATE] });
  });

  it('deployments: empty state', async () => {
    m.deployments.mockResolvedValue([]);
    renderPseudo(<Deployments />, { wrapper: at('/workspaces/ws-1/deployments', '/workspaces/:wsId/deployments') });
    expect(await screen.findByText(pseudo('No deployments yet'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Acme'] });
  });

  it('deployment detail with the test tab, tester response and versions tab', async () => {
    const user = userEvent.setup();
    renderPseudo(<DeploymentDetail />, { wrapper: at('/deployments/d1', '/deployments/:deploymentId') });
    expect(await screen.findByRole('link', { name: 'churn-pipeline' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: pseudo('Test') }));
    expect(await screen.findByText(pseudo('2 features expected · target churn excluded.'))).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: pseudo('Send request') }));
    expect(await screen.findByText(pseudo('Response'))).toBeInTheDocument();
    // The JSON payload in the request box and the request id are data.
    const allow = ['customer_id', 'region', 'https://studio.test/api/v1/deployments/churn-prod/predict', 'Acme', 'age', 'income', 'customers.csv', 'march.csv', 'april.csv', 'churn-prod', 'churn-pipeline', 'd1', 'ws-1', 'p1', 'yes', 'req-abcdefgh-9999', /^\[[\s\S]*\]$/, /^curl -X POST [\s\S]*/, DATE];
    expectNoRawLiterals(document.body, { allow });

    await user.click(screen.getByRole('tab', { name: pseudo('Versions') }));
    expect(await screen.findByText(pseudo('Rollback to v1'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...allow, 'rf', 'lr', 'abcdef012345…', 'abcdef0123456789'] });

    await user.click(screen.getByRole('tab', { name: pseudo('Overview') }));
    expect(await screen.findByText('ValueError: bad input')).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: [...allow, 'ValueError: bad input', 'req-1111…', 'req-3333…', 'req-11112222', 'req-33334444'],
    });
  });

  it('deployment versions: a single version', async () => {
    m.pipelineVersions.mockResolvedValue({ items: [{ id: 'p1', version: 1 }] });
    renderPseudo(<DeploymentVersionsCard deploymentId="d1" currentPipelineId="p1" />, { wrapper: plain });
    expect(
      await screen.findByText(pseudo('Only one version of this pipeline exists. Promote a newer run with the same name to enable rollback.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('prediction tester without a schema', async () => {
    renderPseudo(<PredictTester endpointSlug="iris-v1" />, { wrapper: plain });
    expect(screen.getByText(pseudo('Test a prediction'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [/^\[[\s\S]*\]$/] });
  });

  it('prediction logs: empty', async () => {
    m.logs.mockResolvedValue({ items: [], total: 0 });
    renderPseudo(<PredictionLogsCard deploymentId="d1" />, { wrapper: plain });
    expect(
      await screen.findByText(pseudo('No predictions yet for this deployment. Use the tester above to send one.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('deploy-from-pipeline dialog', async () => {
    renderPseudo(<DeployFromPipelineDialog open onClose={() => {}} pipelineId="p1" pipelineName="Churn Model" />, {
      wrapper: plain,
    });
    expect(screen.getByText(pseudo('Deploy Churn Model'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('pre-deploy risk review', async () => {
    renderPseudo(<DeploymentReviewModal pipelineId="p1" pipelineName="churn-pipeline" open onClose={() => {}} />, {
      wrapper: plain,
    });
    expect(await screen.findByText(pseudo('Verdict'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['APPROVE WITH CAVEATS: small training sample', 'Only 150 rows.', 'small_training_sample', /^\{[\s\S]*\}$/],
    });
  });

  it('batch predict: pick step, expected columns, recent jobs, a failed job', async () => {
    const user = userEvent.setup();
    renderPseudo(<BatchPredictPanel deploymentId="d1" active pipelineId="p1" pollMs={10} />, { wrapper: plain });
    expect(await screen.findByText(pseudo('Your file needs these 2 columns'))).toBeInTheDocument();
    expect(await screen.findByText('march.csv')).toBeInTheDocument();
    await user.upload(screen.getByLabelText(pseudo('File to predict')), new File(['a'], 'may.csv', { type: 'text/csv' }));
    const allow = ['age', 'income', 'customers.csv', 'march.csv', 'april.csv', 'may.csv', /^[\d.,]+ (B|KB|MB)$/, DATE];
    expectNoRawLiterals(document.body, { allow });

    await user.click(screen.getByRole('button', { name: pseudo('View job for march.csv') }));
    // The failed step (and the recent-jobs row) explain the column mismatch.
    expect(await screen.findAllByText(pseudo("The file's columns do not match the model"))).toHaveLength(2);
    expect(screen.getByText('notes')).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...allow, 'notes'] });
  });

  it('batch predict: inactive deployment and a generic failure', async () => {
    m.batchList.mockResolvedValue([job({ id: 'b-4', status: 'failed', error: 'prediction failed: ValueError: x', input_filename: 'june.csv' })]);
    renderPseudo(<BatchPredictPanel deploymentId="d1" active={false} pollMs={10} />, { wrapper: plain });
    expect(await screen.findByText('june.csv')).toBeInTheDocument();
    expect(screen.getByText(pseudo('This deployment is not active, so it cannot run predictions. Deploy the model again from Models to get an active endpoint.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['june.csv', DATE] });
  });

  it('deploy & export panel: download, deploy anywhere and monitor tabs', async () => {
    const user = userEvent.setup();
    const trials = [
      { id: 't1', model_id: 'rf', name: 'Random Forest', status: 'succeeded', has_artifact: true },
      { id: 't2', model_id: 'lr', name: 'Logistic', status: 'succeeded', has_artifact: true },
    ];
    renderPseudo(<DeployExportPanel runId="r1" workspaceId="ws-1" trials={trials} defaultTrialId="t1" />, {
      wrapper: plain,
    });
    expect(screen.getByText(pseudo('Download the trained model as a file and use it anywhere.'))).toBeInTheDocument();
    const allow = ['Random Forest', 'Logistic', 'joblib', 'pickle', 'ONNX'];
    expectNoRawLiterals(document.body, { allow });

    await user.click(screen.getByRole('tab', { name: pseudo('Deploy anywhere') }));
    await user.click(screen.getByRole('button', { name: pseudo('How to deploy on Docker') }));
    expect(screen.getByText(pseudo('Run the container and publish its port.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...allow, ...KITS] });

    await user.click(screen.getByRole('tab', { name: pseudo('Monitor it') }));
    expect(await screen.findByText('prod-ecs')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: pseudo('Connection details') }));
    expectNoRawLiterals(document.body, {
      // Copy fields hold the monitor URL, env vars and Python snippet verbatim.
      allow: [...allow, ...KITS, 'prod-ecs', 'aws-ecs', 'pcm_ab12...', /^https:\/\/\S+$/, /^PYCARET_MONITOR_URL=[\s\S]*$/, /^import os[\s\S]*$/],
    });
  });

  it('deploy & export panel: only a baseline', () => {
    renderPseudo(
      <DeployExportPanel
        runId="r1"
        workspaceId="ws-1"
        trials={[{ id: 'b', model_id: 'dummy', name: 'Baseline', status: 'succeeded', has_artifact: true, is_baseline: true }]}
      />,
      { wrapper: plain },
    );
    expect(
      screen.getByText(pseudo('Baseline models are reference points only and cannot be exported or deployed.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the deployments list renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(<Deployments />, { wrapper: at('/workspaces/ws-1/deployments', '/workspaces/:wsId/deployments') });
    expect(await screen.findByRole('heading', { name: 'Despliegues' })).toBeInTheDocument();
    expect(await screen.findByText('Clave de API')).toBeInTheDocument();
  });
});

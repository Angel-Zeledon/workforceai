import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineAssistantPanel } from './PipelineAssistantPanel';
import { applySuggestion, diffSteps, readSuggestion } from './PipelineAssistant.helpers';
import type {
  LLMConsultationRead,
  LLMProviderSettingRead,
  ModelSelection,
  PipelineSpecStep,
  StepCard,
} from '@/api/types';

const getSettings = vi.fn();
const suggestPipeline = vi.fn();
const recordDecision = vi.fn();

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    getSettings: (ws: string) => getSettings(ws),
    suggestPipeline: (body: unknown) => suggestPipeline(body),
    recordDecision: (id: string, d: string) => recordDecision(id, d),
  },
}));

const SETTINGS: LLMProviderSettingRead = {
  id: 'set-1',
  workspace_id: 'ws-1',
  provider: 'anthropic',
  base_url: null,
  model_name: 'claude-test',
  enabled: true,
  config: null,
  has_api_key: true,
  created_at: '2026-11-12T00:00:00Z',
  created_by: 'u-1',
};

const SCALER: PipelineSpecStep = {
  id: 'cur-scaler',
  type: 'standard_scaler',
  columns: ['income'],
  params: {},
  enabled: true,
};
const DROP: PipelineSpecStep = {
  id: 'cur-drop',
  type: 'drop_columns',
  columns: ['customer_id'],
  params: {},
  enabled: true,
};

function consultation(over: Partial<LLMConsultationRead> = {}): LLMConsultationRead {
  const cfg = {
    steps: [
      { id: 'sug-1', type: 'imputation', columns: ['age'], params: { strategy: 'median' }, enabled: true },
      { id: 'sug-2', type: 'standard_scaler', columns: ['income'], params: {}, enabled: true },
    ],
    algorithms: [
      { id: 'lr', mode: 'auto', params: {} },
      { id: 'rf', mode: 'manual', params: { max_depth: 5 } },
    ],
  };
  return {
    id: 'c-1',
    workspace_id: 'ws-1',
    project_id: 'p-1',
    experiment_id: null,
    run_id: null,
    type: 'pipeline_recommendation',
    provider: 'anthropic',
    model_name: 'claude-test',
    prompt: '{}',
    response_json: {
      suggested_config_json: cfg,
      suggested_action: 'Impute age, then compare lr and rf.',
      reasoning_summary: 'age has 14% missing values; income is skewed.',
      risk_flags: ['small_sample', 'unknown_step_kind_dropped: hyperdrive'],
    },
    generated_config_json: cfg,
    latency_ms: 12,
    error: null,
    created_at: '2026-11-12T00:00:00Z',
    created_by: 'u-1',
    ...over,
  };
}

const CATALOG = new Map<string, StepCard>([
  ['imputation', { id: 'imputation', name: 'Imputation', category: 'cleaning', description: '', applicable_dtypes: ['numeric'], param_schema: [], changes_columns: false }],
  ['standard_scaler', { id: 'standard_scaler', name: 'Standard scaler', category: 'scaling', description: '', applicable_dtypes: ['numeric'], param_schema: [], changes_columns: false }],
  ['drop_columns', { id: 'drop_columns', name: 'Drop columns', category: 'structural', description: '', applicable_dtypes: ['any'], param_schema: [], changes_columns: true }],
]);

const SELECTION: ModelSelection = { mode: 'single', model_id: 'lr' };

function wrap(props: Partial<Parameters<typeof PipelineAssistantPanel>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <PipelineAssistantPanel
        workspaceId="ws-1"
        pipelineSpecId="spec-1"
        steps={[SCALER, DROP]}
        modelSelection={SELECTION}
        catalogById={CATALOG}
        models={[
          { id: 'lr', name: 'Logistic Regression' },
          { id: 'rf', name: 'Random Forest' },
        ]}
        onApply={vi.fn()}
        {...props}
      />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getSettings.mockResolvedValue(SETTINGS);
  suggestPipeline.mockResolvedValue(consultation());
  recordDecision.mockResolvedValue(consultation());
});

describe('<PipelineAssistantPanel>', () => {
  it('is hidden when the workspace has no LLM provider', async () => {
    getSettings.mockResolvedValue(null);
    const { container } = render(wrap());
    await waitFor(() => expect(getSettings).toHaveBeenCalledWith('ws-1'));
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByRole('button', { name: /suggest a pipeline/i })).toBeNull();
  });

  it('is hidden when the provider is disabled or has no key', async () => {
    getSettings.mockResolvedValue({ ...SETTINGS, has_api_key: false });
    const { container } = render(wrap());
    await waitFor(() => expect(getSettings).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('suggests, shows the reasoning, risk flags and a diff, and never applies on its own', async () => {
    const onApply = vi.fn();
    render(wrap({ onApply }));
    await userEvent.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));

    expect(suggestPipeline).toHaveBeenCalledWith({ pipeline_spec_id: 'spec-1' });
    expect(await screen.findByText('age has 14% missing values; income is skewed.')).toBeInTheDocument();
    expect(screen.getByText('Impute age, then compare lr and rf.')).toBeInTheDocument();
    expect(screen.getByText('small_sample')).toBeInTheDocument();
    expect(screen.getByText('unknown_step_kind_dropped: hyperdrive')).toBeInTheDocument();

    const rows = Array.from(document.querySelectorAll('[data-diff]')).map(
      (n) => `${n.getAttribute('data-diff')}:${n.textContent}`,
    );
    expect(rows).toEqual([
      'added:Imputationagestrategy="median"',
      'kept:Standard scalerincome',
      'removed:Drop columnscustomer_id',
      'kept:Logistic Regressionlr',
      'added:Random Forestrf',
    ]);
    expect(onApply).not.toHaveBeenCalled();
    expect(recordDecision).not.toHaveBeenCalled();
  });

  it('Accept hands the suggestion up and records the decision', async () => {
    const onApply = vi.fn();
    render(wrap({ onApply }));
    await userEvent.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));
    await userEvent.click(await screen.findByRole('button', { name: 'Accept' }));

    expect(onApply).toHaveBeenCalledTimes(1);
    const next = onApply.mock.calls[0]![0];
    // The unchanged scaler keeps its block id; the new step keeps the server id.
    expect(next.steps.map((s: PipelineSpecStep) => s.id)).toEqual(['sug-1', 'cur-scaler']);
    expect(next.modelSelection).toEqual({
      mode: 'compare',
      models: [
        { id: 'lr', mode: 'auto', params: {} },
        { id: 'rf', mode: 'manual', params: { max_depth: 5 } },
      ],
    });
    await waitFor(() => expect(recordDecision).toHaveBeenCalledWith('c-1', 'accepted'));
    expect(screen.getByRole('status')).toHaveTextContent(/Save to keep it/);
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
  });

  it('Reject changes nothing and records the decision', async () => {
    const onApply = vi.fn();
    render(wrap({ onApply }));
    await userEvent.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));
    await userEvent.click(await screen.findByRole('button', { name: 'Reject' }));

    expect(onApply).not.toHaveBeenCalled();
    await waitFor(() => expect(recordDecision).toHaveBeenCalledWith('c-1', 'rejected'));
    expect(screen.getByRole('status')).toHaveTextContent(/Nothing was changed/);
  });

  it('shows the audited provider error with a retry', async () => {
    suggestPipeline.mockResolvedValue(
      consultation({ error: 'TimeoutError: provider down', generated_config_json: null }),
    );
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));
    expect(await screen.findByText(/provider down/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(suggestPipeline).toHaveBeenCalledTimes(2));
  });

  it('offers no Accept when every suggestion was dropped by validation', async () => {
    const c = consultation();
    c.response_json = { ...c.response_json, suggested_config_json: { steps: [], algorithms: [] } };
    suggestPipeline.mockResolvedValue(c);
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: /suggest a pipeline/i }));
    expect(await screen.findByText(/No usable suggestion/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
  });
});

describe('pipeline assistant helpers', () => {
  it('readSuggestion ignores malformed entries', () => {
    const c = consultation();
    c.response_json = {
      ...c.response_json,
      suggested_config_json: { steps: [null, { type: 'x' }, 3], algorithms: ['lr', { id: 7 }] },
    };
    expect(readSuggestion(c)).toEqual({ steps: [], algorithms: [] });
    expect(readSuggestion(null)).toEqual({ steps: [], algorithms: [] });
  });

  it('diffSteps compares kind, columns and params, not ids', () => {
    const same = { ...SCALER, id: 'other' };
    const tweaked = { ...SCALER, id: 'x', params: { with_mean: false } };
    expect(diffSteps([SCALER], [same]).map((r) => r.kind)).toEqual(['kept']);
    expect(diffSteps([SCALER], [tweaked]).map((r) => r.kind)).toEqual(['added', 'removed']);
  });

  it('applySuggestion keeps the selection when no algorithm is suggested', () => {
    const out = applySuggestion([SCALER], SELECTION, { steps: [], algorithms: [] });
    expect(out).toEqual({ steps: [], modelSelection: SELECTION });
  });
});

import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DeploymentReviewModal } from './DeploymentReviewModal';

const reviewMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    reviewDeployment: (body: unknown) => reviewMock(body),
  },
}));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe('<DeploymentReviewModal>', () => {
  it('is inert when closed', () => {
    const { container } = render(
      wrap(
        <DeploymentReviewModal
          pipelineId="p-1"
          pipelineName="iris-v1"
          open={false}
          onClose={() => {}}
        />,
      ),
    );
    expect(container.textContent).toBe('');
    expect(reviewMock).not.toHaveBeenCalled();
  });

  it('auto-fires on open and tone-codes the verdict', async () => {
    reviewMock.mockResolvedValue({
      id: 'c',
      workspace_id: 'ws',
      project_id: null,
      experiment_id: null,
      run_id: 'r',
      type: 'deployment_risk_review',
      provider: 'anthropic',
      model_name: 'claude-sonnet-4-5',
      prompt: '{}',
      response_json: {
        suggested_config_json: {},
        verdict: 'caveats',
        suggested_action: 'Approve with caveats: small training sample',
        reasoning_summary: 'Only 150 rows; leaderboard looks reasonable but validate on prod data.',
        risk_flags: ['small_training_sample'],
      },
      generated_config_json: null,
      latency_ms: 99,
      error: null,
      created_at: new Date().toISOString(),
      created_by: 'u',
    });

    render(
      wrap(
        <DeploymentReviewModal
          pipelineId="p-1"
          pipelineName="iris-v1"
          open
          onClose={() => {}}
        />,
      ),
    );

    await waitFor(() =>
      expect(reviewMock).toHaveBeenCalledWith({ pipeline_id: 'p-1' }),
    );
    // The label and colour come from the verdict code, not the prose.
    const verdict = await screen.findByText('Approve with caveats');
    expect(verdict).toHaveClass('text-warn-700');
    expect(screen.getByText(/small training sample$/)).toBeInTheDocument();
    expect(screen.getByText(/only 150 rows/i)).toBeInTheDocument();
    expect(screen.getByText('Small training sample')).toBeInTheDocument();
  });

  it('tone-codes from the verdict code even when the prose is in another language', async () => {
    reviewMock.mockResolvedValue({
      id: 'c',
      workspace_id: 'ws',
      project_id: null,
      experiment_id: null,
      run_id: 'r',
      type: 'deployment_risk_review',
      provider: 'anthropic',
      model_name: 'm',
      prompt: '{}',
      response_json: {
        suggested_config_json: {},
        verdict: 'block',
        suggested_action: 'No lo despliegues todavia',
        reasoning_summary: 'Hay sobreajuste.',
        risk_flags: [],
      },
      generated_config_json: null,
      latency_ms: 9,
      error: null,
      created_at: new Date().toISOString(),
      created_by: 'u',
    });
    render(
      wrap(<DeploymentReviewModal pipelineId="p-2" pipelineName="x" open onClose={() => {}} />),
    );
    expect(await screen.findByText('Do not deploy')).toHaveClass('text-danger-700');
  });

  it('falls back to the English prefix for consultations stored before verdict codes', async () => {
    reviewMock.mockResolvedValue({
      id: 'c',
      workspace_id: 'ws',
      project_id: null,
      experiment_id: null,
      run_id: 'r',
      type: 'deployment_risk_review',
      provider: 'anthropic',
      model_name: 'm',
      prompt: '{}',
      response_json: {
        suggested_config_json: {},
        suggested_action: 'DO NOT DEPLOY: leakage',
        reasoning_summary: 'r',
        risk_flags: [],
      },
      generated_config_json: null,
      latency_ms: 9,
      error: null,
      created_at: new Date().toISOString(),
      created_by: 'u',
    });
    render(
      wrap(<DeploymentReviewModal pipelineId="p-3" pipelineName="x" open onClose={() => {}} />),
    );
    expect(await screen.findByText('Do not deploy')).toHaveClass('text-danger-700');
  });
});

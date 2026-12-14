import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DeployJobDialog, EvaluateJobDialog, HubLookup } from './JobDialogs';

const deployJob = vi.fn();
const evaluateJob = vi.fn();
const lookup = vi.fn();

vi.mock('@/api/finetune', () => ({
  finetuneApi: {
    deployJob: (...a: unknown[]) => {
      deployJob(...a);
      return Promise.resolve({ endpoint: { name: 'tuned-ep' }, provider_id: 'p' });
    },
    evaluateJob: (...a: unknown[]) => {
      evaluateJob(...a);
      return Promise.resolve({ eval_run_id: 'r1', set_id: 's1', rows: 12 });
    },
    lookup: (...a: unknown[]) => {
      lookup(...a);
      return Promise.resolve({ license: 'cc-by-nc-4.0', commercial_use: 'no', non_commercial: true, gated: true, in_catalog: false });
    },
  },
}));
vi.mock('@/api/llmEndpoints', () => ({
  llmApi: {
    endpoints: () =>
      Promise.resolve([
        { id: 'e1', name: 'base-ep', primary_model: 'gpt-x', enabled: true },
        { id: 'e2', name: 'tuned-ep', primary_model: 'ft:gpt-x', enabled: true },
      ]),
  },
}));

const job = (over: Record<string, unknown>) =>
  ({ id: 'j1', name: 'chat-ft', mode: 'hosted', status: 'succeeded', base_model: 'gpt-x', ...over }) as never;

function wrap(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('fine-tune job dialogs', () => {
  it('deploys a hosted job with just the endpoint name', async () => {
    const user = userEvent.setup();
    wrap(<DeployJobDialog wsId="w1" job={job({})} onClose={() => {}} />);
    expect(screen.queryByLabelText('Server address')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Create endpoint' }));
    await waitFor(() => expect(deployJob).toHaveBeenCalledWith('j1', { endpoint_name: 'chat-ft' }));
    expect(await screen.findByText(/tuned-ep" created/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open LLM endpoints' })).toHaveAttribute('href', '/workspaces/w1/llm-endpoints');
  });

  it('needs the server address for a self-trained model', async () => {
    const user = userEvent.setup();
    wrap(<DeployJobDialog wsId="w1" job={job({ mode: 'llm_lora' })} onClose={() => {}} />);
    const go = screen.getByRole('button', { name: 'Create endpoint' });
    expect(go).toBeDisabled();
    await user.type(screen.getByLabelText('Server address'), 'https://m.example/v1');
    expect(go).toBeEnabled();
    await user.click(go);
    await waitFor(() =>
      expect(deployJob).toHaveBeenLastCalledWith('j1', {
        endpoint_name: 'chat-ft',
        base_url: 'https://m.example/v1',
        server_kind: 'vllm',
      }),
    );
  });

  it('starts an evaluation of two endpoints', async () => {
    const user = userEvent.setup();
    wrap(<EvaluateJobDialog wsId="w1" job={job({})} onClose={() => {}} />);
    await screen.findAllByRole('option', { name: /base-ep/ });
    await user.selectOptions(screen.getByLabelText('Base model endpoint'), 'base-ep');
    await user.selectOptions(screen.getByLabelText('Fine-tuned model endpoint'), 'tuned-ep');
    await user.click(screen.getByRole('button', { name: 'Start evaluation' }));
    await waitFor(() =>
      expect(evaluateJob).toHaveBeenCalledWith('j1', {
        base_endpoint: 'base-ep',
        tuned_endpoint: 'tuned-ep',
        checks: [{ type: 'exact' }],
      }),
    );
    expect(await screen.findByText(/12 rows/)).toBeInTheDocument();
  });

  it('shows the license facts of a hub model', async () => {
    const user = userEvent.setup();
    wrap(<HubLookup wsId="w1" />);
    await user.type(screen.getByLabelText('Check a model on the hub'), 'acme/model');
    await user.click(screen.getByRole('button', { name: 'Check' }));
    expect(await screen.findByText(/cc-by-nc-4.0/)).toBeInTheDocument();
    expect(lookup).toHaveBeenCalledWith('w1', 'acme/model');
    expect(screen.getByText(/Access request needed/)).toBeInTheDocument();
  });
});

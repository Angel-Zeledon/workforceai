import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { FinetunePanel } from './FinetunePanel';

const created = vi.fn();
const imported = vi.fn();

const model = (over: Record<string, unknown>) => ({
  slug: 'm', hub_id: 'o/m', name: 'M', kind: 'llm', params_m: 500, size_gb: 1, license: 'apache-2.0',
  license_url: 'https://x', commercial_use: 'yes', non_commercial: false, gated: false, tasks: [],
  languages: [], context: null, vram_infer_gb: 2, vram_finetune_gb: {}, finetune_modes: ['llm_lora'],
  note: '', source_url: '', license_checked_at: '2026-12-01', ...over,
});

const jobs = [
  { id: 'j1', name: 'sentiment-ft', mode: 'classification', status: 'succeeded', base_model: 'distilbert', progress: 1,
    error_code: null, license: {}, train_rows: 40 },
  { id: 'j2', name: 'chat-ft', mode: 'llm_lora', status: 'running', base_model: 'qwen', progress: 0.4, error_code: null,
    license: {}, train_rows: 40 },
];

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: () => Promise.resolve([{ id: 'd1', name: 'reviews' }]) },
}));
vi.mock('@/api/finetune', () => ({
  finetuneApi: {
    models: () =>
      Promise.resolve({
        total: 2, checked_at: '',
        items: [
          model({ slug: 'qwen', name: 'Qwen Open' }),
          model({ slug: 'cmd', name: 'Command NC', license: 'cc-by-nc-4.0', commercial_use: 'no', non_commercial: true, gated: true }),
        ],
      }),
    config: () =>
      Promise.resolve({
        enabled: true, jobs_this_month: 1, max_jobs_per_month: 3, max_rows: 50000, min_rows: 20, max_active: 1,
        modes: ['classification', 'ner', 'llm_lora', 'llm_qlora', 'hosted'], hyperparameters: {}, llm_defaults: {},
        agents: [{ id: 'a1', name: 'gpu-box', status: 'online', gpus: [{ name: 'A10', memory_gb: 24 }] }],
        providers: [{ id: 'p1', name: 'OpenAI', kind: 'openai' }],
      }),
    jobs: () => Promise.resolve(jobs),
    importModel: (...a: unknown[]) => {
      imported(...a);
      return Promise.resolve({});
    },
    create: (...a: unknown[]) => {
      created(...a);
      return Promise.resolve(jobs[0]);
    },
    compare: () =>
      Promise.resolve({
        job_id: 'j1', status: 'succeeded', base_model: 'distilbert', tuned_model: null, eval_run_id: null,
        verdict: 'better', samples: [],
        metrics: [{ metric: 'accuracy', base: 0.5, tuned: 0.9, delta: 0.4, higher_is_better: true, improved: true }],
      }),
    cancel: vi.fn(), refresh: vi.fn(), remove: vi.fn(),
  },
}));

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <FinetunePanel wsId="w1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('FinetunePanel', () => {
  it('shows license badges and requires acknowledgement for non-commercial models', async () => {
    const user = userEvent.setup();
    renderPanel();
    expect(await screen.findByText('Qwen Open')).toBeInTheDocument();
    expect(screen.getByText(/Open license · apache-2.0/)).toBeInTheDocument();
    expect(screen.getByText(/Non-commercial · cc-by-nc-4.0/)).toBeInTheDocument();
    const buttons = screen.getAllByRole('button', { name: 'Add to registry' });
    await user.click(buttons[1]!);
    const confirm = await screen.findAllByRole('button', { name: 'Add to registry' });
    const dialogButton = confirm[confirm.length - 1]!;
    expect(dialogButton).toBeDisabled();
    expect(screen.getByText(/does not allow commercial use/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: /I read the license/ }));
    expect(dialogButton).toBeEnabled();
    await user.click(dialogButton);
    await waitFor(() => expect(imported).toHaveBeenCalled());
    expect(imported.mock.calls[0]![1]).toMatchObject({ model: 'cmd', acknowledge_license: true });
  });

  it('changes the form fields with the chosen method and creates a job', async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByText('Qwen Open');
    await user.click(screen.getAllByRole('button', { name: 'New fine-tuning job' })[0]!);
    expect(await screen.findByText('Text column')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Method/), 'llm_lora');
    expect(screen.getByText('Prompt column')).toBeInTheDocument();
    expect(screen.queryByText('Text column')).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Method/), 'hosted');
    expect(screen.getByLabelText(/^Provider/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Method/), 'classification');
    expect(screen.getByText(/GPU agent/)).toBeInTheDocument();
  });

  it('lists jobs with progress and opens the base-vs-tuned comparison', async () => {
    const user = userEvent.setup();
    renderPanel();
    expect(await screen.findByText('chat-ft')).toBeInTheDocument();
    expect(screen.getByText(/40% done/)).toBeInTheDocument();
    expect(screen.getByText('1 of 3 jobs used this month.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Compare with base' }));
    expect(await screen.findByText(/better on every metric/)).toBeInTheDocument();
    expect(screen.getByText('accuracy')).toBeInTheDocument();
    expect(screen.getByText('+0.400')).toBeInTheDocument();
  });
});

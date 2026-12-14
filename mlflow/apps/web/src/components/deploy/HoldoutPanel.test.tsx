import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { HoldoutEvaluation } from '@/api/types';
import { HoldoutPanel } from './HoldoutPanel';

const list = vi.fn();
const create = vi.fn();

vi.mock('@/api/endpoints', () => ({
  evaluationsApi: {
    list: (id: string) => list(id),
    create: (id: string, f: File, target?: string) => create(id, f, target),
    remove: vi.fn(),
  },
}));

const ev: HoldoutEvaluation = {
  id: 'e-1',
  deployment_id: 'd-1',
  filename: 'november.csv',
  target: 'churned',
  task: 'classification',
  n_rows: 200,
  metrics: { accuracy: 0.9, baseline_accuracy: 0.6, macro_f1: 0.88 },
  verdict: 'better',
  created_at: '2026-12-07T10:00:00Z',
  details: { duplicate_rows: 3 },
};

function mount(active = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <HoldoutPanel deploymentId="d-1" active={active} canWrite />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  list.mockResolvedValue([]);
  create.mockResolvedValue(ev);
});

describe('HoldoutPanel', () => {
  it('scores a file and shows the verdict and the numbers', async () => {
    mount();
    const file = new File(['a,b\n1,2'], 'november.csv', { type: 'text/csv' });
    await userEvent.upload(await screen.findByLabelText(/File with the real results/), file);
    await userEvent.type(screen.getByLabelText('Column with the real result'), 'churned');
    await userEvent.click(screen.getByRole('button', { name: 'Evaluate' }));
    await waitFor(() => expect(create).toHaveBeenCalledWith('d-1', file, 'churned'));
    expect(await screen.findByText('Better than guessing')).toBeInTheDocument();
    expect(screen.getByText('90.0%')).toBeInTheDocument();
    expect(screen.getByText('3 rows are repeated inside the file.')).toBeInTheDocument();
  });

  it('asks to turn the endpoint on first when it is not live', async () => {
    mount(false);
    expect(await screen.findByText(/Turn this endpoint on first/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Evaluate' })).not.toBeInTheDocument();
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

vi.mock('@/api/endpoints', () => ({
  runsApi: { createEnsemble: vi.fn(), ensembleOptions: vi.fn() },
}));

import { runsApi } from '@/api/endpoints';
import { BlendDialog, StackDialog } from './TrialActionDialog';

const trials = [
  { id: 't1', model_id: 'lr', metrics: {}, is_best: true, has_artifact: true },
  { id: 't2', model_id: 'rf', metrics: {}, is_best: false, has_artifact: true },
];

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const common = {
  open: true,
  onClose: () => {},
  runId: 'r1',
  availableTrials: trials,
  initialSelectedIds: ['t1', 't2'],
  nameOf: (id: string) => id,
  primaryMetric: null,
};

describe('RunDetail blend / stack dialogs use the ensembles API', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(runsApi.createEnsemble).mockResolvedValue({ id: 'new' } as never);
    vi.mocked(runsApi.ensembleOptions).mockResolvedValue({
      meta_learners: [
        { id: 'lr', name: 'Logistic Regression' },
        { id: 'rf', name: 'Random Forest' },
      ],
    } as never);
  });

  it('blend: auto lets the server choose; hard is sent as-is', async () => {
    wrap(<BlendDialog {...common} />);
    await userEvent.click(screen.getByRole('button', { name: /start blending/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['t1', 't2'],
    });
    await userEvent.click(screen.getByRole('button', { name: /^hard$/i }));
    await userEvent.click(screen.getByRole('button', { name: /start blending/i }));
    expect(runsApi.createEnsemble).toHaveBeenLastCalledWith('r1', {
      kind: 'blend',
      trial_ids: ['t1', 't2'],
      method: 'hard',
    });
  });

  it('stack: offers the server meta-learners and sends meta_learner', async () => {
    wrap(<StackDialog {...common} />);
    await screen.findByRole('option', { name: 'Random Forest' });
    await userEvent.selectOptions(screen.getByRole('combobox'), 'rf');
    await userEvent.click(screen.getByRole('button', { name: /start stacking/i }));
    expect(runsApi.createEnsemble).toHaveBeenCalledWith('r1', {
      kind: 'stack',
      trial_ids: ['t1', 't2'],
      meta_learner: 'rf',
    });
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { automlApi, type AutomlLimits } from '@/api/automl';
import type { ModelSelection, TaskType } from '@/api/types';
import { AutoMLSettings } from './AutoMLSettings';

vi.mock('@/api/automl', () => ({ automlApi: { limits: vi.fn() } }));

const limits: AutomlLimits = {
  modes: ['quick', 'autopilot', 'comprehensive', 'manual'],
  max_models: { min: 1, max: 100, cap: 30 },
  max_minutes: { min: 1, max: 1440, cap: 20 },
  early_stopping: { patience_min: 2, patience_max: 20 },
  search: { autopilot_sample: 0.5, autopilot_top: 6, comprehensive_top: 5, min_sample_rows: 1000 },
  quick_folds: 3,
};

function Harness({ task = 'classification', onSel }: { task?: TaskType; onSel?: (s: ModelSelection) => void }) {
  const [sel, setSel] = useState<ModelSelection>({ mode: 'compare', models: [] });
  return (
    <AutoMLSettings
      task={task}
      selection={sel}
      workspaceId="w1"
      onChange={(s) => {
        setSel(s);
        onSel?.(s);
      }}
    />
  );
}

function renderIt(props: Parameters<typeof Harness>[0] = {}) {
  return render(<Harness {...props} />);
}

describe('AutoMLSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(automlApi.limits).mockResolvedValue(limits);
  });

  it('shows the four modes with the server search shape and Manual selected', async () => {
    renderIt();
    expect(screen.getAllByTestId(/^automl-mode-/)).toHaveLength(4);
    expect(screen.getByTestId('automl-mode-manual')).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByText(/on 50% of the rows/i)).toBeInTheDocument();
    expect(screen.getByText(/best 6 on all rows/i)).toBeInTheDocument();
    expect(automlApi.limits).toHaveBeenCalledWith({ workspaceId: 'w1' });
  });

  it('stores the chosen mode and budgets', async () => {
    const seen: ModelSelection[] = [];
    renderIt({ onSel: (s) => seen.push(s) });
    await userEvent.click(screen.getByTestId('automl-mode-autopilot'));
    expect(seen.at(-1)?.automl).toEqual({ mode: 'autopilot' });
    const models = screen.getByLabelText(/^most models$/i);
    await userEvent.type(models, '12');
    await userEvent.tab();
    expect(seen.at(-1)?.automl).toEqual({ mode: 'autopilot', max_models: 12 });
    await userEvent.click(screen.getByTestId('automl-mode-manual'));
    expect(seen.at(-1)?.automl).toEqual({ mode: 'manual', max_models: 12 });
  });

  it('says a budget above the account cap will be cut', async () => {
    renderIt();
    await screen.findByText(/on 50% of the rows/i);
    await userEvent.type(screen.getByLabelText(/^most models$/i), '80');
    await userEvent.tab();
    expect(screen.getByTestId('cap-models')).toHaveTextContent(/allows 30/i);
    expect(screen.queryByTestId('cap-minutes')).toBeInTheDocument();
  });

  it('rejects a budget outside the range', async () => {
    const seen: ModelSelection[] = [];
    renderIt({ onSel: (s) => seen.push(s) });
    await userEvent.type(screen.getByLabelText(/^most minutes$/i), '5000');
    await userEvent.tab();
    expect(await screen.findByRole('alert')).toHaveTextContent(/whole number/i);
    expect(seen).toHaveLength(0);
  });

  it('turns early stopping on with a default patience', async () => {
    const seen: ModelSelection[] = [];
    renderIt({ onSel: (s) => seen.push(s) });
    await userEvent.click(screen.getByRole('switch', { name: /stop early/i }));
    expect(seen.at(-1)?.automl).toEqual({ mode: 'manual', early_stopping: { patience: 5, min_delta: 0 } });
  });

  it('offers class balancing for classification only', async () => {
    const { unmount } = renderIt({ task: 'classification' });
    await userEvent.selectOptions(screen.getByLabelText(/^rare class$/i), 'smote');
    unmount();
    renderIt({ task: 'regression' });
    expect(screen.queryByLabelText(/^rare class$/i)).toBeNull();
  });

  it('explains one-stage tasks', async () => {
    renderIt({ task: 'time_series' });
    expect(screen.getByTestId('automl-mode-autopilot')).toHaveTextContent(/single stage/i);
  });
});

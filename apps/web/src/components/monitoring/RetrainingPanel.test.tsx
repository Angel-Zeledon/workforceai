import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { RetrainDecision, RetrainSettings } from '@/api/types';
import { i18n } from '@/i18n';
import { RetrainingPanel } from './RetrainingPanel';
import { formatInterval, formatMargin, frequencyOptions } from './monitoring.helpers';

const settingsMock = vi.fn();
const saveMock = vi.fn();
const decisionsMock = vi.fn();
const runNowMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  retrainApi: {
    settings: (id: string) => settingsMock(id),
    saveSettings: (id: string, body: unknown) => saveMock(id, body),
    decisions: (id: string, params: unknown) => decisionsMock(id, params),
  },
  schedulesApi: { runNow: (id: string) => runNowMock(id) },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>
  );
}

const SETTINGS: RetrainSettings = {
  deployment_id: 'd-1',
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
  last_run_at: null,
  last_status: null,
  last_error: null,
};

const PROMOTED: RetrainDecision = {
  id: 'dec-1',
  deployment_id: 'd-1',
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

beforeEach(() => {
  vi.clearAllMocks();
  settingsMock.mockResolvedValue(SETTINGS);
  decisionsMock.mockResolvedValue({ items: [], total: 0 });
});

describe('<RetrainingPanel>', () => {
  it('shows what is retrained and saves metric + relative margin as a fraction', async () => {
    saveMock.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    render(wrap(<RetrainingPanel deploymentId="d-1" />));

    expect(await screen.findByText('churn-model v3')).toBeInTheDocument();
    expect(screen.getByText('churn v2 on dataset version 4')).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Automatic (RMSE)' })).toBeInTheDocument();

    const margin = screen.getByLabelText('Required improvement');
    expect(margin).toHaveValue('5');
    await user.clear(margin);
    await user.type(margin, '10');
    await user.selectOptions(screen.getByLabelText('Primary metric'), 'R2');
    await user.click(screen.getByRole('button', { name: /save schedule/i }));

    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith('d-1', {
        enabled: true,
        pipeline_spec_id: null,
        primary_metric: 'R2',
        margin: 0.1,
        margin_type: 'relative',
        timeout_hours: 6,
        exclude_acted: true,
        interval_seconds: 7 * 86400,
      }),
    );
  });

  it('an empty margin asks for the default; 0 typed on purpose is sent as 0', async () => {
    saveMock.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    const margin = await screen.findByLabelText('Required improvement');
    await user.clear(margin);
    await user.click(screen.getByRole('button', { name: /save schedule/i }));
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(1));
    expect(saveMock.mock.calls[0][1]).not.toHaveProperty('margin');
    expect(saveMock.mock.calls[0][1]).not.toHaveProperty('margin_type');

    const again = screen.getByLabelText('Required improvement');
    await user.clear(again);
    await user.type(again, '0');
    await user.click(screen.getByRole('button', { name: /save schedule/i }));
    await waitFor(() => expect(saveMock).toHaveBeenCalledTimes(2));
    expect(saveMock.mock.calls[1][1]).toMatchObject({ margin: 0, margin_type: 'relative' });
  });

  it('confirms before running now', async () => {
    runNowMock.mockResolvedValue({});
    const user = userEvent.setup();
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    await user.click(await screen.findByRole('button', { name: /run now/i }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: /start retrain/i }));
    await waitFor(() => expect(runNowMock).toHaveBeenCalledWith('s-1'));
  });

  it('disables run now and lists problems when the deployment cannot be retrained', async () => {
    settingsMock.mockResolvedValue({
      ...SETTINGS,
      problems: ['The deployed model has no recorded metrics to compare against.'],
    });
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    expect(await screen.findByText(/no recorded metrics/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /run now/i })).toBeDisabled();
  });

  it('renders the decision log with the numbers behind each decision', async () => {
    decisionsMock.mockResolvedValue({
      items: [
        PROMOTED,
        {
          ...PROMOTED,
          id: 'dec-2',
          status: 'kept',
          new_pipeline: null,
          reason: 'RMSE is not recorded for the current model; kept the current model.',
          current_value: null,
          candidate_value: null,
        },
      ],
      total: 2,
    });
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    const promoted = (await screen.findByText('Promoted')).closest('li')!;
    expect(within(promoted).getByText('10.0000')).toBeInTheDocument();
    expect(within(promoted).getByText('9.0000')).toBeInTheDocument();
    expect(within(promoted).getByText(/lower is better · margin 5%/)).toBeInTheDocument();
    expect(within(promoted).getByText(/replaced by v4/)).toBeInTheDocument();
    expect(within(promoted).getByRole('link', { name: /view run/i })).toHaveAttribute(
      'href',
      '/runs/run-9',
    );
    const kept = screen.getByText('Kept current').closest('li')!;
    expect(within(kept).getByText(/not recorded for the current model/)).toBeInTheDocument();
  });

  it('shows a translated reason for a coded decision and keeps the English text as a tooltip', async () => {
    decisionsMock.mockResolvedValue({
      items: [
        {
          ...PROMOTED,
          status: 'skipped',
          reason: 'raw english text from the server',
          reason_code: 'retrain_in_flight',
          reason_params: { run_id: 'run-3' },
        },
      ],
      total: 1,
    });
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    const text = await screen.findByText('A previous retrain (run run-3) is still running.');
    expect(text).toHaveAttribute('title', 'raw english text from the server');
    expect(screen.queryByText('raw english text from the server')).not.toBeInTheDocument();
  });

  it('hides Save and Run now for non-admins', async () => {
    render(wrap(<RetrainingPanel deploymentId="d-1" canAdmin={false} />));
    await screen.findByText('churn-model v3');
    expect(screen.queryByRole('button', { name: /save schedule/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /run now/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Only workspace admins can save retraining/)).toBeInTheDocument();
  });

  it('shows the empty state with no decisions', async () => {
    render(wrap(<RetrainingPanel deploymentId="d-1" />));
    expect(await screen.findByText('No retrains yet')).toBeInTheDocument();
  });
});

describe('monitoring helpers', () => {
  const t = i18n.getFixedT('en', 'monitoring');

  it('formats intervals and margins', () => {
    expect(formatInterval(t, 3600)).toBe('Every hour');
    expect(formatInterval(t, 6 * 3600)).toBe('Every 6 hours');
    expect(formatInterval(t, 2 * 86400)).toBe('Every 2 days');
    expect(formatInterval(t, 600)).toBe('Every 10 minutes');
    expect(formatMargin(0.05, 'relative')).toBe('5%');
    expect(formatMargin(0.02, 'absolute')).toBe('0.02');
  });

  it('keeps a non-preset schedule as an option', () => {
    const presets = [{ value: '3600', label: 'Every hour' }];
    expect(frequencyOptions(t, presets, 600, null).map((o) => o.label)).toEqual([
      'Every hour',
      'Every 10 minutes',
    ]);
    expect(frequencyOptions(t, presets, null, '0 * * * *').at(-1)?.value).toBe('cron:0 * * * *');
  });
});

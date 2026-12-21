import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { buildTriggerConfig, triggerFormValid, TriggersPanel } from './TriggersPanel';

const triggers = vi.fn();
const createTrigger = vi.fn();
vi.mock('@/api/endpoints', () => ({
  orchestrationApi: {
    triggers: (id: string) => triggers(id),
    createTrigger: (id: string, b: unknown) => createTrigger(id, b),
    patchTrigger: vi.fn(),
    removeTrigger: vi.fn(),
    rotateSecret: vi.fn(),
  },
}));

const form = { cron: '', intervalMinutes: '60', dataSourceId: '', deploymentId: '', repoId: '', branches: 'main, dev' };

describe('buildTriggerConfig', () => {
  it('builds the config of each kind', () => {
    expect(buildTriggerConfig('schedule', { ...form, cron: '0 6 * * 1' })).toEqual({ cron: '0 6 * * 1' });
    expect(buildTriggerConfig('schedule', { ...form, intervalMinutes: '90' })).toEqual({ interval_seconds: 5400 });
    expect(buildTriggerConfig('data_arrival', { ...form, dataSourceId: ' ds1 ' })).toEqual({ data_source_id: 'ds1' });
    expect(buildTriggerConfig('drift_alert', form)).toEqual({});
    expect(buildTriggerConfig('drift_alert', { ...form, deploymentId: 'd1' })).toEqual({ deployment_id: 'd1' });
    expect(buildTriggerConfig('git_push', { ...form, repoId: 'r1' })).toEqual({ repo_id: 'r1', branches: ['main', 'dev'] });
    expect(buildTriggerConfig('webhook', form)).toEqual({});
    // ops-fleet: on breach run a pipeline.
    expect(buildTriggerConfig('slo_breach', form)).toEqual({});
    expect(buildTriggerConfig('slo_breach', { ...form, deploymentId: 'd1' })).toEqual({ deployment_id: 'd1' });
    expect(buildTriggerConfig('monitor_alert', { ...form, deploymentId: 'd1', ruleId: ' r1 ' })).toEqual({
      deployment_id: 'd1',
      rule_id: 'r1',
    });
  });
  it('never turns an empty or unreadable interval into a trigger that fires every second', () => {
    for (const intervalMinutes of ['', '0', '-5', 'abc']) {
      const config = buildTriggerConfig('schedule', { ...form, cron: '', intervalMinutes });
      expect(config).toEqual({});
      expect(triggerFormValid('schedule', config)).toBe(false);
    }
    expect(buildTriggerConfig('schedule', { ...form, cron: '', intervalMinutes: '1,5' })).toEqual({ interval_seconds: 90 });
  });
  it('knows which kinds need a field', () => {
    expect(triggerFormValid('data_arrival', {})).toBe(false);
    expect(triggerFormValid('git_push', { repo_id: 'r' })).toBe(true);
    expect(triggerFormValid('webhook', {})).toBe(true);
  });
});

describe('<TriggersPanel>', () => {
  beforeEach(() => {
    triggers.mockReset();
    createTrigger.mockReset();
  });
  it('creates a webhook trigger and shows its secret once', async () => {
    triggers.mockResolvedValue({ items: [] });
    createTrigger.mockResolvedValue({
      id: 't1', pipeline_id: 'p', kind: 'webhook', config: {}, params: {}, enabled: true, min_interval_seconds: 60,
      last_fired_at: null, last_status: null, secret: 's3cr3t-value', hook_url: 'https://x/hooks/t1',
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TriggersPanel pipelineId="p" canWrite />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/No triggers/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Kind'), 'webhook');
    await userEvent.click(screen.getByRole('button', { name: 'Add trigger' }));
    await waitFor(() => expect(createTrigger).toHaveBeenCalledWith('p', { kind: 'webhook', config: {} }));
    expect(await screen.findByTestId('trigger-secret')).toHaveTextContent('s3cr3t-value');
    expect(screen.getByText('https://x/hooks/t1')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'I copied it' }));
    expect(screen.queryByTestId('trigger-secret')).toBeNull();
  });

  it('hides the form from a read-only member', async () => {
    triggers.mockResolvedValue({ items: [] });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TriggersPanel pipelineId="p" canWrite={false} />
      </QueryClientProvider>,
    );
    await screen.findByText(/No triggers/);
    expect(screen.queryByRole('button', { name: 'Add trigger' })).toBeNull();
  });
});

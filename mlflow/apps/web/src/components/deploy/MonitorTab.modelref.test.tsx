import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MonitorTab } from './MonitorTab';
import { parseColumns } from './deployExport.helpers';

const m = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn() }));

vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true }) }));
vi.mock('@/api/endpoints', () => ({
  externalDeploymentsApi: { list: m.list, create: m.create, rotateKey: vi.fn(), remove: vi.fn() },
}));
vi.mock('@/components/monitoring/DriftAlertsPanel', () => ({ DriftAlertsPanel: () => null }));

const base = {
  workspace_id: 'ws1',
  deployment_id: 'd1',
  trial_id: '',
  platform: 'azure-ml',
  url: null,
  key_prefix: 'pcm_',
  key_active: true,
  key_rotated_at: null,
  last_ingest_at: null,
  record_count: 0,
  created_at: null,
  monitor_url: 'https://studio.test/api/v1/external-deployments/e9/predictions',
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <MonitorTab workspaceId="ws1" trialId="t1" defaultName="Random Forest" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  m.list.mockReset();
  m.create.mockReset();
  m.list.mockResolvedValue([]);
});

describe('parseColumns', () => {
  it('reads name:dtype lines and rejects the rest', () => {
    expect(parseColumns('age:int\n\nplan: str ')).toEqual([
      { name: 'age', dtype: 'int' },
      { name: 'plan', dtype: 'str' },
    ]);
    expect(parseColumns('age')).toBeNull();
    expect(parseColumns('age:')).toBeNull();
  });
});

describe('MonitorTab model reference', () => {
  it('registers a model reference instead of a trial', async () => {
    m.create.mockResolvedValue({ ...base, id: 'e9', name: 'Random Forest', key: 'pcm_KEY', model_ref: { name: 'Random Forest' }, source: 'reference' });
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByLabelText('A model reference'));
    await user.type(screen.getByLabelText('Version'), '3');
    await user.type(screen.getByLabelText('Model URI'), 'azureml://models/rf/3');
    await user.type(screen.getByLabelText(/Input columns/), 'age:int{enter}plan:str');
    await user.selectOptions(screen.getByLabelText('Platform'), 'azure-ml');
    await user.click(screen.getByRole('button', { name: 'Register deployment' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create).toHaveBeenCalledWith('ws1', {
      name: 'Random Forest',
      platform: 'azure-ml',
      model_ref: {
        name: 'Random Forest',
        version: '3',
        uri: 'azureml://models/rf/3',
        framework: undefined,
        task: undefined,
        target: undefined,
        columns: [
          { name: 'age', dtype: 'int' },
          { name: 'plan', dtype: 'str' },
        ],
      },
    });
  });

  it('blocks registering while a column line is malformed', async () => {
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByLabelText('A model reference'));
    await user.type(screen.getByLabelText(/Input columns/), 'age');
    expect(screen.getByRole('alert')).toHaveTextContent('name:dtype');
    expect(screen.getByRole('button', { name: 'Register deployment' })).toBeDisabled();
  });

  it('marks where each registration came from', async () => {
    m.list.mockResolvedValue([
      { ...base, id: 'e9', name: 'from-ref', source: 'reference', model_ref: { name: 'x' } },
      { ...base, id: 'e1', name: 'from-trial', trial_id: 't1', platform: 'docker', source: 'trial' },
    ]);
    mount();
    expect(await screen.findByText('from-ref')).toBeInTheDocument();
    expect(screen.getByText('Model reference', { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText('From a trial')).toBeInTheDocument();
  });
});

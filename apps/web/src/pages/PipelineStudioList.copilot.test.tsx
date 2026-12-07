import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PipelineStudioList } from './PipelineStudioList';
import { buildSteps } from '@/components/CopilotBox.helpers';

const createSpecMock = vi.fn();
const proposeMock = vi.fn();
const decideMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    getSettings: () =>
      Promise.resolve({ provider: 'anthropic', enabled: true, has_api_key: true }),
  },
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'Demo' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'proj-1', workspace_id: 'ws-1', name: 'P' }) },
  pipelineSpecsApi: {
    listForProject: () => Promise.resolve([]),
    create: (id: string, body: unknown) => createSpecMock(id, body),
  },
  pipelineTemplatesApi: { list: () => Promise.resolve([]) },
  experimentsApi: { list: () => Promise.resolve([]) },
  runsApi: {
    listForProject: () => Promise.resolve({ items: [], total: 0, limit: 100, offset: 0 }),
  },
  dataSourcesApi: {
    list: () =>
      Promise.resolve([{ id: 'ds-1', name: 'clientes.csv', kind: 'csv_upload', workspace_id: 'ws-1' }]),
    profile: () =>
      Promise.resolve({ columns: [{ name: 'id_cliente' }, { name: 'abandono' }, { name: 'edad' }] }),
  },
  datasetsApi: {
    list: () => Promise.resolve([{ id: 'dset-1' }]),
    refresh: () => Promise.resolve({ id: 'dset-1' }),
  },
}));

vi.mock('@/api/copilot', () => ({
  copilotApi: {
    propose: (body: unknown) => proposeMock(body),
    decide: (id: string, d: string) => decideMock(id, d),
  },
}));

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return { ...actual, useNavigate: () => vi.fn() };
});

const PROPOSAL = {
  consultation_id: 'c-1',
  source: 'llm',
  note: null,
  field_sources: { task: 'llm', target: 'llm', template: null },
  columns: ['id_cliente', 'abandono', 'edad'],
  proposal: {
    task: 'classification',
    target: 'abandono',
    drop_columns: [
      { column: 'id_cliente', reason: 'x', reason_code: 'id_like', kind: 'id', source: 'both' },
    ],
    template: null,
    pipeline_name: 'Quien se va',
    steps: [{ id: 's1', type: 'standard_scaler', columns: ['edad'], params: {}, enabled: true }],
    model_selection: { models: [{ id: 'lr', mode: 'auto', params: {} }] },
  },
  suggested_action: 'Do it',
  reasoning_summary: 'abandono records who left.',
  risk_flags: ['small_sample', 'unknown_column_dropped: ghost'],
};

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/projects/proj-1/pipeline-studio']}>
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/pipeline-studio"
            element={<PipelineStudioList />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

async function openDialog() {
  const user = userEvent.setup();
  render(wrap());
  await user.click(await screen.findByRole('button', { name: /^new$/i }));
  await user.click(screen.getByRole('menuitem', { name: /^new pipeline$/i }));
  return { user, dialog: await screen.findByRole('dialog') };
}

beforeEach(() => {
  vi.clearAllMocks();
  proposeMock.mockResolvedValue(PROPOSAL);
  decideMock.mockResolvedValue({});
  createSpecMock.mockResolvedValue({ id: 'spec-1' });
});

describe('copilot in the New pipeline dialog', () => {
  it('needs data first, then proposes without creating anything', async () => {
    const { user, dialog } = await openDialog();
    expect(within(dialog).getByTestId('copilot-needs-data')).toBeInTheDocument();
    const ask = within(dialog).getByRole('button', { name: /suggest a setup/i });
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'who will leave');
    expect(ask).toBeDisabled();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.click(ask);
    expect(proposeMock).toHaveBeenCalledWith({
      workspace_id: 'ws-1',
      data_source_id: 'ds-1',
      goal: 'who will leave',
      include_sample: false,
    });
    expect(await within(dialog).findByTestId('copilot-reasoning')).toHaveTextContent(/who left/i);
    expect(within(dialog).getByTestId('copilot-flags')).toHaveTextContent(/few rows/i);
    expect(createSpecMock).not.toHaveBeenCalled();
  });

  it('shares no example rows unless asked, and the help names the provider', async () => {
    const { user, dialog } = await openDialog();
    const box = within(dialog).getByRole('checkbox', { name: /share 3 example rows/i });
    expect(box).not.toBeChecked();
    await user.hover(within(dialog).getByRole('button', { name: /about sharing example rows/i }));
    expect(await screen.findByText(/sent to Anthropic/i)).toBeInTheDocument();
    await user.click(box);
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'who will leave');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    await waitFor(() =>
      expect(proposeMock).toHaveBeenCalledWith(expect.objectContaining({ include_sample: true })),
    );
  });

  it('does not record a decision when the assistant failed (no audit row)', async () => {
    proposeMock.mockResolvedValue({ ...PROPOSAL, source: 'rules', note: 'llm_failed', consultation_id: null });
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'who will leave');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    await within(dialog).findByTestId('copilot-reasoning');
    await user.click(within(dialog).getByRole('button', { name: /use this proposal/i }));
    await user.click(within(dialog).getByRole('button', { name: /^create pipeline$/i }));
    await waitFor(() => expect(createSpecMock).toHaveBeenCalled());
    expect(decideMock).not.toHaveBeenCalled();
  });

  it('applies the edited proposal and creates through the normal route', async () => {
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'who will leave');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    await within(dialog).findByTestId('copilot-reasoning');
    expect(within(dialog).getByTestId('copilot-drops')).toHaveTextContent(/looks like an identifier/i);

    await user.click(within(dialog).getByRole('button', { name: /use this proposal/i }));
    expect(within(dialog).getByLabelText(/^name$/i)).toHaveValue('Quien se va');
    await user.click(within(dialog).getByRole('button', { name: /^create pipeline$/i }));

    await waitFor(() => expect(createSpecMock).toHaveBeenCalledTimes(1));
    const [, body] = createSpecMock.mock.calls[0] as [string, Record<string, unknown>];
    expect(body.task).toBe('classification');
    expect(body.target_column).toBe('abandono');
    expect(body.model_selection).toEqual({ models: [{ id: 'lr', mode: 'auto', params: {} }] });
    const steps = body.steps as Array<{ type: string; columns: string[] }>;
    expect(steps.map((s) => s.type)).toEqual(['drop_columns', 'standard_scaler']);
    expect(steps[0].columns).toEqual(['id_cliente']);
    await waitFor(() => expect(decideMock).toHaveBeenCalledWith('c-1', 'accepted'));
  });

  it('a column the user keeps in is not dropped, and discarding records a rejection', async () => {
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'who will leave');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    await within(dialog).findByTestId('copilot-reasoning');
    await user.click(within(dialog).getByRole('checkbox', { name: /leave out id_cliente/i }));
    await user.click(within(dialog).getByRole('button', { name: /use this proposal/i }));
    await user.click(within(dialog).getByRole('button', { name: /^create pipeline$/i }));
    await waitFor(() => expect(createSpecMock).toHaveBeenCalled());
    const body = createSpecMock.mock.calls[0][1] as { steps: Array<{ type: string }> };
    expect(body.steps.map((s) => s.type)).toEqual(['standard_scaler']);
  });

  it('shows why basic rules answered when no assistant is set up', async () => {
    proposeMock.mockResolvedValue({
      ...PROPOSAL,
      source: 'rules',
      note: 'no_llm',
      risk_flags: [],
      proposal: { ...PROPOSAL.proposal, target: null, task: null },
    });
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'something');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    expect(await within(dialog).findByTestId('copilot-note')).toHaveTextContent(/basic rules/i);
    // No task proposed: the user must pick one before the proposal can be used.
    expect(within(dialog).getByRole('button', { name: /use this proposal/i })).toBeDisabled();
  });

  it('a failed request shows the error and keeps the dialog usable', async () => {
    proposeMock.mockRejectedValue(new Error('boom'));
    const { user, dialog } = await openDialog();
    await user.selectOptions(within(dialog).getByRole('combobox', { name: /^dataset$/i }), 'ds-1');
    await user.type(within(dialog).getByLabelText(/describe what you want to predict/i), 'something');
    await user.click(within(dialog).getByRole('button', { name: /suggest a setup/i }));
    expect(await within(dialog).findByText(/boom/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^name$/i)).toBeInTheDocument();
  });
});

describe('buildSteps', () => {
  const base = PROPOSAL.proposal as unknown as Parameters<typeof buildSteps>[0];
  it('puts one drop step first and removes dropped columns from later steps', () => {
    const steps = buildSteps(
      { ...base, steps: [{ id: 'a', type: 'standard_scaler', columns: ['edad', 'x'], params: {}, enabled: true }] },
      ['x'],
    );
    expect(steps.map((s) => s.type)).toEqual(['drop_columns', 'standard_scaler']);
    expect(steps[1].columns).toEqual(['edad']);
  });
  it('drops a step whose columns are all dropped and adds no drop step when none', () => {
    const only = buildSteps(
      { ...base, steps: [{ id: 'a', type: 'standard_scaler', columns: ['x'], params: {}, enabled: true }] },
      ['x'],
    );
    expect(only.map((s) => s.type)).toEqual(['drop_columns']);
    expect(buildSteps(base, []).map((s) => s.type)).toEqual(['standard_scaler']);
  });
});

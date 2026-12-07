/** Unsaved pipeline edits survive leaving and coming back, and never hide a newer version. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, configure, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecRead } from '@/api/types';
import { resetPlaces } from '@/nav/pipelinePlaces';
import { useAuthStore } from '@/state/auth';
import { runBeforeSignOut } from '@/state/beforeSignOut';
import { clearUserStorage } from '@/state/session';
import { PipelineStudio } from './PipelineStudio';
import { saveVersion, unsavedState } from './versionsMenu.testHelpers';

vi.setConfig({ testTimeout: 40_000 });
configure({ asyncUtilTimeout: 10000 });
const keptDrafts = () => Object.keys(localStorage).filter((k) => k.startsWith('mlflow.draft.'));

const api = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn() }));
const state = vi.hoisted(() => ({ list: vi.fn(), put: vi.fn(), remove: vi.fn(), get: vi.fn() }));
vi.mock('@/api/projectState', () => ({ projectStateApi: state }));
vi.mock('@/api/endpoints', () => ({
  autofeApi: {},
  pipelineSpecsApi: {
    get: api.get,
    update: api.update,
    previewStep: () => Promise.resolve({ status: 'unavailable' }),
    versions: (family: string) => Promise.resolve(Object.values(SPECS).filter((s) => s.family_id === family)),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
  },
  projectMembersApi: { access: () => Promise.resolve({ can_edit: true, can_manage: true }) },
  experimentsApi: { get: () => Promise.resolve({ id: 'exp', task: 'classification', target: 'y' }) },
  pipelineStepsApi: { catalog: () => Promise.resolve(CATALOG) },
  describeApi: { models: () => Promise.resolve([]), metrics: () => Promise.resolve([]) },
  dataSourcesApi: {
    profile: () => Promise.resolve(PROFILE),
    recommendations: () => Promise.resolve({ recommendations: [] }),
  },
  runsApi: { listForExperiment: () => Promise.resolve([]) },
  llmApi: { getSettings: () => Promise.resolve(null) },
}));

const CATALOG = ['standard_scaler', 'minmax_scaler'].map((id) => ({
  id,
  name: id,
  category: 'scaling',
  description: '',
  applicable_dtypes: ['numeric'],
  param_schema: [],
  changes_columns: false,
}));
const PROFILE = {
  name: 'd.csv',
  shape: { rows: 10, cols: 2 },
  missing_pct: 0,
  columns: ['age', 'fare'].map((name) => ({
    name,
    dtype: 'float64',
    kind: 'numeric',
    missing: 0,
    missing_pct: 0,
    unique: 9,
    cardinality_pct: 0.1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [1],
  })),
};

let SPECS: Record<string, PipelineSpecRead> = {};
const spec = (id: string, version: number): PipelineSpecRead => ({
  id,
  experiment_id: 'exp',
  dataset_id: 'd',
  data_source_id: 'src',
  name: 'My pipeline',
  family_id: 'fam',
  version,
  steps: [],
  model_selection: { mode: 'single' },
  created_at: '',
  created_by: 'u',
});
const scaler = (id: string, column: string) => ({
  id,
  type: 'standard_scaler',
  columns: [column],
  params: {},
  enabled: true,
});
const remoteDraft = (specId: string, version: number, at: number) => ({
  key: `draft:fam:${specId}`,
  updated_at: null,
  value: {
    v: 1,
    specId,
    version,
    steps: [scaler('r1', 'fare')],
    modelSelection: { mode: 'single' },
    open: {},
    at,
  },
});

const BASE = '/workspaces/w/projects/p/pipeline-studio';
function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}
function open(id: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`${BASE}/${id}`]}>
        <Where />
        <Link to="/elsewhere">elsewhere</Link>
        <Link to={`${BASE}/${id}`}>back to editor</Link>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
          <Route path="/elsewhere" element={<p>another page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), view };
}
const choose = async (user: ReturnType<typeof userEvent.setup>, column: string) => {
  await user.click(await screen.findByRole('button', { name: `Choose a transformation for ${column}` }));
  const picker = within(screen.getByTestId('operation-picker'));
  await user.click(picker.getByRole('button', { name: /^Standardise/ }));
};
const unsaved = unsavedState;

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  resetPlaces();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  SPECS = { v3: spec('v3', 3) };
  api.get.mockImplementation((id: string) => Promise.resolve(SPECS[id]));
  state.list.mockResolvedValue([]);
  state.put.mockResolvedValue({});
  state.remove.mockResolvedValue(undefined);
});

describe('pipeline drafts', () => {
  it('leaving does not ask, and coming back restores the edits with Discard', async () => {
    const { user } = open('v3');
    await choose(user, 'age');
    await waitFor(() => expect(unsaved()).toBeInTheDocument());
    await user.click(screen.getByText('elsewhere'));
    expect(await screen.findByText('another page')).toBeInTheDocument();
    // Leaving sends it to the server without waiting.
    expect(state.put).toHaveBeenCalledWith('p', 'draft:fam:v3', expect.objectContaining({ specId: 'v3' }));

    await user.click(screen.getByText('back to editor'));
    const banner = await screen.findByTestId('draft-restored');
    expect(banner).toHaveTextContent('we brought back your unsaved changes');
    expect(unsaved()).toBeInTheDocument();

    await user.click(within(banner).getByRole('button', { name: 'Discard' }));
    await waitFor(() => expect(unsaved()).not.toBeInTheDocument());
    expect(screen.queryByTestId('draft-restored')).not.toBeInTheDocument();
    expect(state.remove).toHaveBeenCalledWith('p', 'draft:fam:v3');
    expect(keptDrafts()).toEqual([]);
    // ...and Discard can be undone.
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(unsaved()).toBeInTheDocument());
  });

  it('survives a reload of the browser', async () => {
    const first = open('v3');
    await choose(first.user, 'age');
    await waitFor(() => expect(unsaved()).toBeInTheDocument());
    first.view.unmount();
    open('v3');
    expect(await screen.findByTestId('draft-restored')).toBeInTheDocument();
    expect(unsaved()).toBeInTheDocument();
  });

  it('brings the draft from another device', async () => {
    state.list.mockResolvedValue([remoteDraft('v3', 3, 5)]);
    open('v3');
    expect(await screen.findByTestId('draft-restored', {}, { timeout: 10000 })).toBeInTheDocument();
    await waitFor(() => expect(unsaved()).toBeInTheDocument(), { timeout: 10000 });
  });

  it('a draft of an older version never replaces the newer one: it is offered', async () => {
    SPECS.v4 = { ...spec('v4', 4), steps: [scaler('s', 'age')] };
    state.list.mockResolvedValue([remoteDraft('v3', 3, 5)]);
    const { user } = open('v4');
    const banner = await screen.findByTestId('draft-other');
    expect(banner).toHaveTextContent('You have unsaved changes made on version 3');
    expect(unsaved()).not.toBeInTheDocument();
    await user.click(within(banner).getByRole('button', { name: 'Open them' }));
    expect(screen.getByTestId('where')).toHaveTextContent(`${BASE}/v3`);
    const restored = await screen.findByTestId('draft-restored');
    expect(restored).toHaveTextContent('version 4 was saved later');
  });

  it('forgets the draft once it is saved', async () => {
    api.update.mockImplementation((id: string, body: Partial<PipelineSpecRead>) => {
      const saved = { ...SPECS[id]!, ...body, id: 'v5', version: 5 } as PipelineSpecRead;
      SPECS.v5 = saved;
      return Promise.resolve(saved);
    });
    const { user } = open('v3');
    await choose(user, 'age');
    await saveVersion(user);
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(`${BASE}/v5`));
    await waitFor(() => expect(unsaved()).not.toBeInTheDocument());
    expect(keptDrafts()).toEqual([]);
    expect(screen.queryByTestId('draft-restored')).not.toBeInTheDocument();
  });

  const draftKey = 'mlflow.draft.v1:u1:fam:v3';
  /** What another tab of the same browser does to the draft. */
  const otherTabWrites = (at: number) => {
    localStorage.setItem(draftKey, JSON.stringify({ ...remoteDraft('v3', 3, at).value }));
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: draftKey }));
    });
  };

  it('two tabs: once another tab writes the draft, leaving asks again until this tab keeps its own', async () => {
    const { user } = open('v3');
    await choose(user, 'age');
    await waitFor(() => expect(unsaved()).toBeInTheDocument());
    otherTabWrites(Date.now() + 1000);
    await user.click(screen.getByText('elsewhere'));
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByText('another page')).not.toBeInTheDocument();
    await choose(user, 'fare');
    await waitFor(() => expect(localStorage.getItem(draftKey)).toContain('"age"'));
    await user.click(screen.getByText('elsewhere'));
    expect(await screen.findByText('another page')).toBeInTheDocument();
  });

  it('two tabs: discarding here keeps what another tab wrote later', async () => {
    const first = open('v3');
    await choose(first.user, 'age');
    await waitFor(() => expect(keptDrafts()).toHaveLength(1));
    first.view.unmount();
    const { user } = open('v3');
    const banner = await screen.findByTestId('draft-restored');
    otherTabWrites(Date.now() + 1000);
    state.remove.mockClear();
    await user.click(within(banner).getByRole('button', { name: 'Discard' }));
    await waitFor(() => expect(unsaved()).not.toBeInTheDocument());
    expect(localStorage.getItem(draftKey)).toContain('"fare"');
    expect(state.remove).not.toHaveBeenCalled();
  });

  it('Discard keeps the step one is on', async () => {
    state.list.mockResolvedValue([remoteDraft('v3', 3, 5)]);
    const { user } = open('v3?step=models');
    const banner = await screen.findByTestId('draft-restored', {}, { timeout: 10000 });
    await user.click(within(banner).getByRole('button', { name: 'Discard' }));
    await waitFor(() => expect(unsaved()).not.toBeInTheDocument(), { timeout: 10000 });
    expect(await screen.findByTestId('stage-models', {}, { timeout: 10000 })).toHaveAttribute('aria-current', 'page');
  });

  it('signing out sends what is waiting and then wipes this browser', async () => {
    const { user, view } = open('v3');
    await choose(user, 'age');
    await waitFor(() => expect(keptDrafts()).toHaveLength(1));
    await runBeforeSignOut();
    expect(state.put).toHaveBeenCalledWith('p', 'draft:fam:v3', expect.objectContaining({ specId: 'v3' }));
    view.unmount();
    clearUserStorage();
    expect(Object.keys(localStorage).filter((k) => /^mymlflow\.(draft|pipelines)/.test(k))).toEqual([]);
  });

  it('a broken stored draft is ignored', async () => {
    localStorage.setItem('mlflow.draft.v1:u1:fam:v3', '{"v":1,"steps":"nope"}');
    open('v3');
    await screen.findByRole('button', { name: 'Choose a transformation for age' });
    expect(screen.queryByTestId('draft-restored')).not.toBeInTheDocument();
    expect(unsaved()).not.toBeInTheDocument();
  });
});

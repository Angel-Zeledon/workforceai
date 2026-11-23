/**
 * The pipeline editor with real navigation: Back after a save, moving between
 * versions, and leaving with unsaved work.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecRead } from '@/api/types';
import { PipelineStudio } from './PipelineStudio';

vi.setConfig({ testTimeout: 30_000 });

const api = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), validate: vi.fn(), profile: vi.fn() }));
vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: {
    get: api.get,
    update: api.update,
    validate: api.validate,
    previewStep: () => Promise.resolve({ status: 'unavailable' }),
    versions: (family: string) =>
      Promise.resolve(Object.values(SPECS).filter((s) => s.family_id === family)),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
  },
  experimentsApi: { get: () => Promise.resolve({ id: 'exp', task: 'classification', target: 'y' }) },
  pipelineStepsApi: { catalog: () => Promise.resolve(CATALOG) },
  describeApi: { models: () => Promise.resolve([]), metrics: () => Promise.resolve([]) },
  dataSourcesApi: { profile: api.profile, recommendations: () => Promise.resolve({ recommendations: [] }) },
  runsApi: { listForExperiment: () => Promise.resolve([]) },
  llmApi: { getSettings: () => Promise.resolve(null) },
}));

const card = (id: string, over = {}) => ({
  id,
  name: id,
  category: 'scaling',
  description: '',
  applicable_dtypes: ['numeric'],
  param_schema: [],
  changes_columns: false,
  ...over,
});
const CATALOG = [card('standard_scaler'), card('minmax_scaler'), card('log_transform')];
const column = (name: string) => ({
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
});

let SPECS: Record<string, PipelineSpecRead> = {};
let next = 0;
function spec(id: string, version: number, family: string, type: string | null): PipelineSpecRead {
  return {
    id,
    experiment_id: 'exp',
    dataset_id: 'd',
    data_source_id: 'src',
    name: 'My pipeline',
    family_id: family,
    version,
    steps: type ? [{ id: 's1', type, columns: ['age'], params: {}, enabled: true }] : [],
    model_selection: { mode: 'single' },
    created_at: '',
    created_by: 'u',
  };
}

const BASE = '/workspaces/w/projects/p/pipeline-studio';

function Shell() {
  const { pathname, search } = useLocation();
  const nav = useNavigate();
  return (
    <>
      <output data-testid="where">{`${pathname.replace(`${BASE}/`, '')}${search}`}</output>
      <button type="button" onClick={() => nav(-1)}>
        browser back
      </button>
      <Link to="/elsewhere">elsewhere</Link>
    </>
  );
}

function open(id: string, qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } })) {
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`${BASE}/${id}`]}>
        <Shell />
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
          <Route path="/elsewhere" element={<p>another page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { qc, user: userEvent.setup() };
}

const where = () => screen.getByTestId('where').textContent;
const chooseOn = async (user: ReturnType<typeof userEvent.setup>, column: string, name: RegExp) => {
  await user.click(await screen.findByRole('button', { name: `Choose a transformation for ${column}` }));
  await user.click(within(screen.getByTestId('operation-picker')).getByRole('button', { name }));
};

beforeEach(() => {
  vi.clearAllMocks();
  next += 1;
  const family = `fam-${next}`;
  SPECS = {
    [`a${next}`]: spec(`a${next}`, 1, family, null),
    [`b${next}`]: spec(`b${next}`, 2, family, 'log_transform'),
  };
  api.get.mockImplementation((id: string) => Promise.resolve(SPECS[id]));
  api.update.mockImplementation((id: string, body: Partial<PipelineSpecRead>) => {
    const saved = { ...SPECS[id]!, ...body, id: `${id}-saved`, version: 9 } as PipelineSpecRead;
    SPECS[saved.id] = saved;
    return Promise.resolve(saved);
  });
  api.profile.mockResolvedValue({
    name: 'd.csv',
    shape: { rows: 10, cols: 3 },
    missing_pct: 0,
    columns: ['age', 'fare', 'y'].map(column),
  });
});

describe('pipeline editor history', () => {
  it('Back after a save stays on the saved version, with the edits', async () => {
    const id = `a${next}`;
    const { user } = open(id);
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByTestId('stage-models'));
    await user.click(screen.getByTestId('stage-review'));
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved?stage=review`));
    await user.click(screen.getByRole('button', { name: 'browser back' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved?stage=models`));
    await user.click(screen.getByRole('button', { name: 'browser back' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved`));
    expect(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ })).toBeInTheDocument();
    expect(screen.getByText('All changes saved')).toBeInTheDocument();
  });

  it('Back keeps edits made after the save, without asking', async () => {
    const id = `a${next}`;
    const { user } = open(id);
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByTestId('stage-models'));
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved?stage=models`));
    await user.click(screen.getByRole('button', { name: /^Step 1/ }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'What this step does' }), 'Logarithm');
    await user.click(screen.getByRole('button', { name: 'Save step' }));
    for (let i = 0; i < 4 && where() !== `${id}-saved`; i += 1) {
      await user.click(screen.getByRole('button', { name: 'browser back' }));
    }
    expect(screen.queryByRole('dialog')).toBeNull();
    await waitFor(() => expect(where()).toBe(`${id}-saved`));
    expect(screen.getByRole('button', { name: /Logarithm, step 1: change it for age/ })).toBeInTheDocument();
  });

  it('an old version opened on purpose still opens', async () => {
    const id = `a${next}`;
    const { user } = open(id);
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved`));
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Version' }), id);
    await waitFor(() => expect(where()).toBe(id));
    expect(await screen.findByText(/No steps yet/)).toBeInTheDocument();
  });

  it('the version picker asks about unsaved edits, even onto a version this tab saved over', async () => {
    const id = `a${next}`;
    const { user } = open(id);
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(where()).toBe(`${id}-saved`));
    await chooseOn(user, 'fare', /^Logarithm/);
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Version' }), id);
    expect(await screen.findByRole('dialog', { name: 'Leave without saving?' })).toBeInTheDocument();
    expect(where()).toBe(`${id}-saved`);
  });

  it('a step edited in one version never ends in another', async () => {
    const b = `b${next}`;
    const { user, qc } = open(b);
    // Both versions are in the cache, so the other one shows at once.
    qc.setQueryData(['pipeline-specs', `a${next}`], SPECS[`a${next}`]);
    await user.click(await screen.findByRole('button', { name: /^Step 1: Logarithm/ }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'What this step does' }), 'Scale from 0 to 1');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Version' }), `a${next}`);
    await user.click(await screen.findByRole('button', { name: 'Leave without saving' }));
    await waitFor(() => expect(where()).toBe(`a${next}`));
    expect(await screen.findByText(/No steps yet/)).toBeInTheDocument();
    expect(screen.getByText('All changes saved')).toBeInTheDocument();
  });

  it('saving keeps the editor on screen: search, ticked rows, and the result of a check', async () => {
    const { user } = open(`a${next}`);
    api.validate.mockResolvedValue({ valid: true, errors: [], remaining_columns: ['age', 'fare'] });
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByRole('checkbox', { name: 'Select fare' }));
    await user.type(screen.getByRole('searchbox', { name: 'Find a column' }), 'a');
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(screen.getByText('All changes saved')).toBeInTheDocument());
    expect(screen.getByRole('searchbox', { name: 'Find a column' })).toHaveValue('a');
    expect(screen.getByRole('checkbox', { name: 'Select fare' })).toBeChecked();
    await chooseOn(user, 'fare', /^Logarithm/);
    await user.click(screen.getByTestId('stage-review'));
    await user.click(screen.getByRole('button', { name: 'Check without running' }));
    expect(await screen.findByText('All good: 2 columns reach the models.')).toBeInTheDocument();
  });
});

describe('leaving with unsaved work', () => {
  it('asks on a link out; staying keeps the edits, leaving goes', async () => {
    const { user } = open(`a${next}`);
    await chooseOn(user, 'age', /^Standardise/);
    await user.click(screen.getByRole('link', { name: 'elsewhere' }));
    const dialog = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: /Standardise, step 1/ })).toBeInTheDocument();
    // The profile link asks too.
    await user.click(screen.getByRole('link', { name: 'Explore the data' }));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }),
    );
    await user.click(screen.getByRole('link', { name: 'elsewhere' }));
    await user.click(await screen.findByRole('button', { name: 'Leave without saving' }));
    expect(await screen.findByText('another page')).toBeInTheDocument();
  });

  it('asks the browser before the tab closes, only while there is something to lose', async () => {
    const { user } = open(`a${next}`);
    await screen.findByText('d.csv');
    const closing = () => {
      const e = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(closing()).toBe(false);
    await chooseOn(user, 'age', /^Standardise/);
    expect(closing()).toBe(true);
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(closing()).toBe(false));
  });

  it('a failed background refresh keeps the editor and its edits, and leaving still asks', async () => {
    const id = `a${next}`;
    const { qc, user } = open(id);
    await chooseOn(user, 'age', /^Standardise/);
    api.get.mockRejectedValue(new Error('network down'));
    await qc.refetchQueries({ queryKey: ['pipeline-spec'] }).catch(() => undefined);
    await qc.refetchQueries();
    expect(screen.queryByText('network down')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Choose a transformation for fare' })).toBeInTheDocument();
    await user.click(screen.getByRole('link', { name: 'elsewhere' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(where()).toBe(id);
  });

  it('does not ask when nothing changed', async () => {
    const { user } = open(`a${next}`);
    await screen.findByText('d.csv');
    await user.click(screen.getByRole('link', { name: 'elsewhere' }));
    expect(await screen.findByText('another page')).toBeInTheDocument();
  });

  it('turning a step off keeps what was being changed in it', async () => {
    const { user } = open(`b${next}`);
    await user.click(await screen.findByRole('button', { name: /^Step 1: Logarithm/ }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'What this step does' }), 'Scale from 0 to 1');
    await user.click(screen.getByRole('button', { name: 'Options for step 1' }));
    await user.click(screen.getByRole('menuitem', { name: 'Turn off' }));
    expect(screen.getByRole('combobox', { name: 'What this step does' })).toHaveDisplayValue('Scale from 0 to 1');
    expect(screen.getByTestId('step-editor')).toHaveTextContent('This step is turned off.');
  });
});

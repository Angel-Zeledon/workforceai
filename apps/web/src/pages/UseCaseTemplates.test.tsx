import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { UseCaseTemplates } from './UseCaseTemplates';
import { useAuthStore } from '@/state/auth';

const listMock = vi.fn();
const useMock = vi.fn();
const usageMock = vi.fn();
const downloadMock = vi.fn();
const membersMock = vi.fn();
const imagesOn = vi.hoisted(() => ({ value: false }));
vi.mock('@/hooks/useImageCapabilities', () => ({
  useImageCapabilities: () => ({ available: imagesOn.value, caps: undefined, isLoading: false, isError: false }),
}));

vi.mock('@/api/endpoints', () => ({
  membersApi: { list: () => membersMock() },
  useCaseTemplatesApi: {
    list: (lang?: string) => listMock(lang),
    usage: (ws: string) => usageMock(ws),
    downloadTemplate: (id: string, fmt: string, lang?: string) => downloadMock(id, fmt, lang),
    use: (ws: string, id: string, names?: unknown) => useMock(ws, id, names),
  },
}));
vi.mock('@/api/client', () => ({
  errorMessage: (e: unknown) => (e instanceof Error ? e.message : String(e)),
}));

const TEMPLATE = {
  id: 'churn-prediction',
  version: 2,
  title: 'Customer churn',
  description: 'Find the customers most likely to cancel.',
  task: 'classification',
  sample_dataset: 'caso_abandono',
  target: 'abandono',
  algorithms: ['lr', 'rf'],
  preprocessing: [{ id: 's', type: 'one_hot_encoding', columns: ['plan'] }],
  icon: 'user-minus',
  minutes: 3,
  problem: 'Some customers cancel without warning.',
  who: 'Retention teams.',
  metric_why: 'AUC ranks leavers above stayers.',
  models_why: 'Logistic regression is a simple baseline.',
  own_data: 'One row per customer.',
  result_use: 'Call the customers at the top of the list.',
  expected: { metric: 'AUC', low: 0.65, high: 0.8 },
  columns: [
    { name: 'id_cliente', role: 'id', kind: 'text', meaning: 'Customer code.' },
    { name: 'plan', role: 'feature', kind: 'categorical', meaning: 'Plan tier.' },
    { name: 'abandono', role: 'target', kind: 'binary', meaning: '1 if cancelled.' },
  ],
  steps: [
    { id: 's', type: 'one_hot_encoding', columns: ['plan'], why: 'Turns categories into 0/1.' },
  ],
  forecast: null,
};

function Where() {
  const l = useLocation();
  return <div data-testid="where">{l.pathname + l.search}</div>;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/use-cases']}>
        <Routes>
          <Route path="/workspaces/:wsId/use-cases" element={<UseCaseTemplates />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('UseCaseTemplates', () => {
  beforeEach(() => {
    listMock.mockReset();
    useMock.mockReset();
    usageMock.mockReset();
    downloadMock.mockReset();
    membersMock.mockReset();
    membersMock.mockResolvedValue([]);
    usageMock.mockResolvedValue({});
    imagesOn.value = false;
    useAuthStore.setState({ user: null });
  });

  it('shows a card with the problem, who uses it and the time, and opens Train after Try it', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    useMock.mockResolvedValue({ project_id: 'p1', pipeline_spec_id: 's1' });
    renderPage();
    expect(await screen.findByText('Customer churn')).toBeInTheDocument();
    expect(screen.getByText('Find the customers most likely to cancel.')).toBeInTheDocument();
    expect(screen.getByText('Retention teams.')).toBeInTheDocument();
    expect(screen.getByText('About 3 min')).toBeInTheDocument();
    expect(screen.getByText('Classification')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try it: Customer churn' }));
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent(
        '/workspaces/w1/projects/p1/pipeline-studio/s1?step=train',
      ),
    );
    expect(useMock).toHaveBeenCalledWith('w1', 'churn-prediction', expect.anything());
  });

  it('asks the API for the interface language', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    renderPage();
    await screen.findByText('Customer churn');
    expect(listMock).toHaveBeenCalledWith('en');
  });

  it('sends the names from the API text, not a hard-coded copy', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    useMock.mockResolvedValue({ project_id: 'p1', pipeline_spec_id: 's1' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Try it: Customer churn' }));
    await waitFor(() => expect(useMock).toHaveBeenCalled());
    expect(useMock.mock.calls[0][2]).toEqual({
      project_name: 'Customer churn',
      pipeline_name: 'Customer churn',
      description:
        'Created from the Customer churn use case: Find the customers most likely to cancel.',
    });
  });

  it('offers to open the existing project or create another when the case was used', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    usageMock.mockResolvedValue({
      'churn-prediction': { project_id: 'p9', project_name: 'Customer churn', pipeline_spec_id: 's9' },
    });
    useMock.mockResolvedValue({ project_id: 'p2', pipeline_spec_id: 's2' });
    renderPage();
    expect(await screen.findByText('Already started')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Try it/ })).not.toBeInTheDocument();
    // One row of actions, the way in first.
    const open = screen.getByRole('button', { name: /Open my project/ });
    const row = open.parentElement!;
    expect(within(row).getAllByRole('button')).toHaveLength(3);
    expect(row.firstElementChild).toBe(open);
    await userEvent.click(screen.getByRole('button', { name: 'Create another project: Customer churn' }));
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent('/projects/p2/pipeline-studio/s2'),
    );
    expect(useMock).toHaveBeenCalledTimes(1);
  });

  it('opens the existing project without creating anything', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    usageMock.mockResolvedValue({
      'churn-prediction': { project_id: 'p9', project_name: 'Customer churn', pipeline_spec_id: 's9' },
    });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open my project: Customer churn' }));
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent(
        '/workspaces/w1/projects/p9/pipeline-studio/s9?step=train',
      ),
    );
    expect(useMock).not.toHaveBeenCalled();
  });

  it('still shows the gallery when the usage lookup fails', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    usageMock.mockRejectedValue(new Error('nope'));
    renderPage();
    expect(await screen.findByRole('button', { name: 'Try it: Customer churn' })).toBeEnabled();
  });

  it('shows the detail panel with data, steps, models, metric and own-data help', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'See details: Customer churn' }));
    const panel = await screen.findByRole('article');
    expect(within(panel).getByRole('heading', { level: 2, name: 'Customer churn' })).toHaveFocus();
    expect(within(panel).getByText('Some customers cancel without warning.')).toBeInTheDocument();
    const table = within(panel).getByRole('table', { name: 'Columns of the sample data' });
    expect(within(table).getByText('id_cliente')).toBeInTheDocument();
    expect(within(table).getByText('1 if cancelled.')).toBeInTheDocument();
    expect(within(panel).getByText('Turns categories into 0/1.')).toBeInTheDocument();
    expect(within(panel).getByText('Logistic regression, Random forest')).toBeInTheDocument();
    expect(within(panel).getByText('AUC ranks leavers above stayers.')).toBeInTheDocument();
    expect(
      within(panel).getByText('Expected on the sample: AUC between 0.65 and 0.8.'),
    ).toBeInTheDocument();
    // The identifier is not a column you have to bring a value for as an input.
    expect(within(panel).getByText('plan, abandono')).toBeInTheDocument();
    expect(within(panel).getByText(/Your target column is abandono/)).toBeInTheDocument();
    // Help tips for the metric and terms.
    expect(within(panel).getAllByRole('button', { name: /About/ }).length).toBeGreaterThan(1);
    await userEvent.click(screen.getByRole('button', { name: 'All use cases' }));
    expect(await screen.findByRole('button', { name: 'See details: Customer churn' })).toBeInTheDocument();
  });

  it('downloads the CSV and Excel templates, and reports a failed download', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    downloadMock.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('x'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'See details: Customer churn' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Download CSV template' }));
    expect(downloadMock).toHaveBeenCalledWith('churn-prediction', 'csv', 'en');
    await userEvent.click(screen.getByRole('button', { name: 'Download Excel template' }));
    expect(downloadMock).toHaveBeenLastCalledWith('churn-prediction', 'xlsx', 'en');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not download the template.');
  });

  it('shows the error when creating fails', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    useMock.mockRejectedValue(new Error('your workspace role cannot create projects'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Try it: Customer churn' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot create projects');
  });

  it('shows the error when the list fails', async () => {
    listMock.mockRejectedValue(new Error('boom'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
  });

  it('shows an empty state when there are no templates', async () => {
    listMock.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
  });

  it('disables the button for a read-only role', async () => {
    useAuthStore.setState({ user: { id: 'u1', is_superuser: false } as never });
    membersMock.mockResolvedValue([{ user_id: 'u1', role: 'viewer' }]);
    listMock.mockResolvedValue([TEMPLATE]);
    renderPage();
    expect(await screen.findByText(/read-only/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try it: Customer churn' })).toBeDisabled();
  });

  it('adds the photo use case beside the templates only when images are available', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    imagesOn.value = true;
    renderPage();
    await screen.findByText('Customer churn');
    expect(screen.getByTestId('image-use-case')).toHaveTextContent('Classify product photos');
  });

  it('hides the photo use case when the server cannot classify images', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    renderPage();
    await screen.findByText('Customer churn');
    expect(screen.queryByTestId('image-use-case')).not.toBeInTheDocument();
  });
});

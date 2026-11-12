import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { UseCaseTemplates } from './UseCaseTemplates';

const listMock = vi.fn();
const useMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  useCaseTemplatesApi: {
    list: () => listMock(),
    use: (ws: string, id: string) => useMock(ws, id),
  },
}));
vi.mock('@/api/client', () => ({
  errorMessage: (e: unknown) => (e instanceof Error ? e.message : String(e)),
}));

const TEMPLATE = {
  id: 'churn-prediction',
  version: 1,
  title: 'Churn prediction',
  description: 'Predict who leaves.',
  task: 'classification',
  sample_dataset: 'employee',
  target: 'left',
  algorithms: ['lr', 'rf'],
  preprocessing: [{ id: 's', type: 'one_hot_encoding', columns: ['department'] }],
};

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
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
  });

  it('lists templates and opens the new pipeline in the Studio', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    useMock.mockResolvedValue({ project_id: 'p1', pipeline_spec_id: 's1' });
    renderPage();
    expect(await screen.findByText('Churn prediction')).toBeInTheDocument();
    expect(screen.getByText('Classification')).toBeInTheDocument();
    expect(screen.getByText('employee')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Use this template' }));
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent(
        '/workspaces/w1/projects/p1/pipeline-studio/s1',
      ),
    );
    expect(useMock).toHaveBeenCalledWith('w1', 'churn-prediction');
  });

  it('shows the error when creating fails', async () => {
    listMock.mockResolvedValue([TEMPLATE]);
    useMock.mockRejectedValue(new Error('your workspace role cannot create projects'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Use this template' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot create projects');
  });

  it('shows an empty state when there are no templates', async () => {
    listMock.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
  });
});

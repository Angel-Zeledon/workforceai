import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  next: vi.fn(),
  answer: vi.fn(),
  members: vi.fn(),
  activeLearning: vi.fn(),
  exportLabels: vi.fn(),
  progress: vi.fn(),
}));

vi.mock('@/api/labeling', async (orig) => ({
  ...(await orig<typeof import('@/api/labeling')>()),
  labelingApi: m,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  membersApi: { list: vi.fn().mockResolvedValue([]) },
}));

import { LabelingProject } from './LabelingProject';

const project = {
  id: 'p1',
  workspace_id: 'ws1',
  name: 'Reviews',
  modality: 'text',
  task: 'classification',
  schema: { labels: [{ name: 'positive' }, { name: 'negative' }], instructions: '' },
  show_suggestions: false,
  status: 'active',
  item_count: 16,
  labeled: 5,
  my_role: 'manager',
  prelabel: null,
  exports: [],
};
const item = { id: 'i1', ordinal: 0, payload: { text: 'Great' }, suggestion: null, my_label: null, status: 'pending' };

async function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/labeling/p1']}>
        <Routes>
          <Route path="/labeling/:projectId" element={<LabelingProject />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return screen.findByRole('button', { name: /^positive/ });
}

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(project);
  m.next.mockResolvedValue({ item, assigned_left: 3, done_by_me: 0 });
  m.answer.mockResolvedValue({});
  m.members.mockResolvedValue([]);
  m.activeLearning.mockResolvedValue({ enabled: false, every: 20, measure: 'margin', labeled: 5 });
  m.progress.mockResolvedValue({ total: 16, labeled: 5 });
  m.exportLabels.mockResolvedValue({ rows: 16, version: 2, columns: [] });
});

describe('labeling with the keyboard', () => {
  it('Enter on Skip skips and does not save the chosen label', async () => {
    const user = userEvent.setup();
    await user.click(await open());
    screen.getByRole('button', { name: /Skip/ }).focus();
    await user.keyboard('{Enter}');
    await waitFor(() => expect(m.answer).toHaveBeenCalled());
    expect(m.answer.mock.calls.map((c) => c[2])).toEqual([{ skip: true }]);
  });

  it('Enter on Save sends the label once', async () => {
    const user = userEvent.setup();
    m.answer.mockReturnValue(new Promise(() => {}));
    await user.click(await open());
    screen.getByRole('button', { name: /Enter$/ }).focus();
    await user.keyboard('{Enter}');
    await waitFor(() => expect(m.answer).toHaveBeenCalled());
    expect(m.answer).toHaveBeenCalledTimes(1);
  });

  it('clicking a label and pressing Enter saves it', async () => {
    const user = userEvent.setup();
    await user.click(await open());
    await user.keyboard('{Enter}');
    await waitFor(() => expect(m.answer).toHaveBeenCalledTimes(1));
    expect(m.answer.mock.calls[0]![2]).toMatchObject({ label: 'positive' });
  });

  it('Enter on another label chooses it instead of saving the earlier one', async () => {
    const user = userEvent.setup();
    await user.click(await open());
    const other = screen.getByRole('button', { name: /^negative/ });
    other.focus();
    await user.keyboard('{Enter}');
    expect(other).toHaveAttribute('aria-pressed', 'true');
    expect(m.answer).not.toHaveBeenCalled();
  });

  it('Ctrl+S does not skip', async () => {
    await open();
    fireEvent.keyDown(document.body, { key: 's', ctrlKey: true });
    fireEvent.keyDown(document.body, { key: 's', metaKey: true });
    await Promise.resolve();
    expect(m.answer).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: 's' });
    await waitFor(() => expect(m.answer).toHaveBeenCalledTimes(1));
  });
});

describe('exporting labels', () => {
  it('says how many rows are left out and lets the person keep them', async () => {
    const user = userEvent.setup();
    await open();
    await user.click(screen.getByRole('tab', { name: /Settings|Setup/ }));
    expect(await screen.findByText(/11 rows without a label/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: /Keep the rows without a label/ }));
    expect(screen.queryByText(/11 rows without a label/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Export labels' }));
    await waitFor(() => expect(m.exportLabels).toHaveBeenCalledWith('p1', { column: 'label', only_labeled: false }));
  });
});

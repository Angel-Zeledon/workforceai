import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ComplianceState } from '@/api/types';
import { OptOutCard } from './OptOutCard';

const addMock = vi.fn();
const columnsMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  complianceApi: {
    addOptOuts: (...a: unknown[]) => addMock(...a),
    saveOptOutColumns: (...a: unknown[]) => columnsMock(...a),
  },
}));

const state = (over: Partial<ComplianceState> = {}): ComplianceState =>
  ({
    deployment_id: 'd-1',
    workspace_id: 'w-1',
    opt_out: { count: 3, excluded_rows: 12, columns: ['email'] },
    can_edit: true,
    can_admin: true,
    ...over,
  }) as ComplianceState;

function mount(s: ComplianceState) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <OptOutCard state={s} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  addMock.mockResolvedValue({ count: 5, excluded_rows: 12, added: 2, ignored: 0 });
  columnsMock.mockResolvedValue({ count: 3, excluded_rows: 12, columns: ['mail', 'cid'] });
});

describe('OptOutCard', () => {
  it('shows the list size and the rows left out', () => {
    mount(state());
    expect(screen.getByTestId('optout-counts').textContent).toMatch(/3/);
    expect(screen.getByTestId('optout-counts').textContent).toMatch(/12/);
  });

  it('sends the pasted emails split on commas and lines', async () => {
    mount(state());
    await userEvent.type(screen.getAllByRole('textbox')[0], 'a@x.com, b@x.com{enter}c-9');
    await userEvent.click(screen.getByTestId('optout-add'));
    await waitFor(() => expect(addMock).toHaveBeenCalledWith('w-1', ['a@x.com', 'b@x.com', 'c-9']));
  });

  it('saves the identity columns', async () => {
    mount(state());
    const input = screen.getAllByRole('textbox')[1];
    await userEvent.clear(input);
    await userEvent.type(input, 'mail, cid');
    await userEvent.click(screen.getByTestId('optout-columns-save'));
    await waitFor(() => expect(columnsMock).toHaveBeenCalledWith('w-1', ['mail', 'cid']));
  });

  it('is read only for viewers and hidden without a workspace', () => {
    const { unmount } = mount(state({ can_edit: false }));
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    unmount();
    mount(state({ workspace_id: undefined }));
    expect(screen.queryByTestId('optout-card')).toBeNull();
  });
});

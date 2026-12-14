import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { ResponsiveTable } from '@/components/ui/ResponsiveTable';

interface Row {
  id: string;
  name: string;
  status: string;
}
const rows: Row[] = [
  { id: '1', name: 'alpha', status: 'ok' },
  { id: '2', name: 'beta', status: 'failed' },
];
const columns = [
  { key: 'name', header: 'Name', cell: (r: Row) => r.name, primary: true },
  { key: 'status', header: 'Status', cell: (r: Row) => r.status },
];

describe('ResponsiveTable', () => {
  it('renders a real table with headers and an actions column on desktop', () => {
    render(
      <ResponsiveTable
        label="Things"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        mode="table"
        actions={(r) => <button type="button">Open {r.name}</button>}
        actionsLabel="Actions"
      />,
    );
    const table = screen.getByRole('table', { name: 'Things' });
    expect(within(table).getAllByRole('columnheader')).toHaveLength(3);
    expect(within(table).getAllByRole('row')).toHaveLength(3);
    expect(screen.getByRole('button', { name: 'Open beta' })).toBeInTheDocument();
  });

  it('renders one card per row on phones: title, label/value pairs and actions', () => {
    render(
      <ResponsiveTable
        label="Things"
        rows={rows}
        rowKey={(r) => r.id}
        columns={columns}
        mode="cards"
        actions={(r) => <button type="button">Open {r.name}</button>}
      />,
    );
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'Things' });
    const cards = within(list).getAllByRole('listitem');
    expect(cards).toHaveLength(2);
    expect(within(cards[1]!).getByText('beta')).toBeInTheDocument();
    expect(within(cards[1]!).getByText('Status')).toBeInTheDocument();
    expect(within(cards[1]!).getByText('failed')).toBeInTheDocument();
    expect(within(cards[1]!).getByRole('button', { name: 'Open beta' })).toBeInTheDocument();
  });

  it('leaves hideOnCard columns out of the card and uses cardLabel for the label', () => {
    render(
      <ResponsiveTable
        label="Things"
        rows={rows}
        rowKey={(r) => r.id}
        mode="cards"
        columns={[
          ...columns,
          { key: 'id', header: 'ID', cell: (r: Row) => r.id, hideOnCard: true },
          { key: 'x', header: <span>Fancy</span>, cardLabel: 'Plain label', cell: () => 'x' },
        ]}
      />,
    );
    expect(screen.queryByText('ID')).not.toBeInTheDocument();
    expect(screen.getAllByText('Plain label')).toHaveLength(2);
  });

  it('uses the table in jsdom (no matchMedia) in auto mode', () => {
    render(<ResponsiveTable label="Things" rows={rows} rowKey={(r) => r.id} columns={columns} />);
    expect(screen.getByRole('table')).toBeInTheDocument();
  });
});

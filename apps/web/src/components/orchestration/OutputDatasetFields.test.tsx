import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { OutputDatasetFields } from './OutputDatasetFields';

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: {
    list: vi.fn().mockResolvedValue([
      { id: 'd1', name: 'Clean orders', kind: 'derived' },
      { id: 'd2', name: 'Raw', kind: 'csv_upload' },
    ]),
  },
}));

function wrap(ui: React.ReactElement) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('OutputDatasetFields', () => {
  it('edits the file and clears the param when empty', () => {
    const onChange = vi.fn();
    wrap(<OutputDatasetFields value={undefined} onChange={onChange} />);
    const file = screen.getByPlaceholderText('outputs/clean.parquet');
    fireEvent.change(file, { target: { value: 'out/a.csv' } });
    expect(onChange).toHaveBeenCalledWith({ file: 'out/a.csv' });
  });

  it('removes the value when the file is emptied', () => {
    const onChange = vi.fn();
    wrap(<OutputDatasetFields value={{ file: 'x.csv' }} onChange={onChange} />);
    fireEvent.change(screen.getByDisplayValue('x.csv'), { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith(undefined);
  });
});

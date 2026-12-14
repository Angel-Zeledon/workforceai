import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { DatasetColumn } from '@/api/endpoints';
import { ContractCheckCard } from './ContractCheckCard';
import { buildContract, dtypeOf, formProblem, newRow, seedFromColumns } from './contract.helpers';

const check = vi.fn();
vi.mock('@/api/dataContracts', () => ({ dataContractsApi: { check: (...a: unknown[]) => check(...a) } }));

const col = (name: string, dtype: string, missing = 0): DatasetColumn =>
  ({ name, dtype, kind: 'numeric', missing, missing_pct: 0, unique: 3, cardinality_pct: 1, is_constant: false, is_id_like: false, stats: null, histogram: [], top_values: [], sample_values: [] }) as DatasetColumn;

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ContractCheckCard dataSourceId="ds1" columns={[col('age', 'int64'), col('plan', 'object', 4)]} />
    </QueryClientProvider>,
  );
}

describe('ContractCheckCard', () => {
  beforeEach(() => {
    check.mockReset();
  });
  it('starts from the dataset, checks it and lists broken rules with errors first', async () => {
    check.mockResolvedValue({
      data_source_id: 'ds1',
      ok: false,
      rows: 120000,
      rows_checked: 100000,
      sampled: true,
      violations: [
        { code: 'contract_stale_data', column: 'created', severity: 'warn', count: 0, message: 'The newest date is too old.', message_es: 'La fecha más reciente es muy antigua.' },
        { code: 'contract_null_not_allowed', column: 'age', severity: 'error', count: 3, message: 'Age has empty cells.', message_es: 'Age tiene celdas vacías.' },
      ],
    });
    setup();
    await userEvent.click(screen.getByRole('button', { name: 'Start from this dataset' }));
    expect(screen.getByLabelText('Column name, row 1')).toHaveValue('age');
    expect(screen.getByLabelText('Type, row 2')).toHaveValue('str');
    await userEvent.click(screen.getByRole('button', { name: 'Check the data' }));
    const result = await screen.findByTestId('contract-result');
    expect(result).toHaveTextContent('Breaks the contract');
    expect(result).toHaveTextContent('100,000 of 120,000 rows checked');
    const items = screen.getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('Age has empty cells.');
    expect(items[0]).toHaveTextContent('3 rows');
    expect(items[1]).toHaveTextContent('Warning');
    expect(check).toHaveBeenCalledWith('ds1', {
      columns: [
        { name: 'age', dtype: 'int', nullable: false },
        { name: 'plan', dtype: 'str', nullable: true },
      ],
    });
  });

  it('does not send an empty contract', async () => {
    setup();
    await userEvent.click(screen.getByRole('button', { name: 'Check the data' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Add a column/);
    await waitFor(() => expect(check).not.toHaveBeenCalled());
  });
});

describe('contract helpers', () => {
  it('maps pandas dtypes', () => {
    expect(['int64', 'Float64', 'bool', 'datetime64[ns]', 'object'].map(dtypeOf)).toEqual(['int', 'float', 'bool', 'datetime', 'str']);
  });
  it('seeds rows from the profile', () => {
    expect(seedFromColumns([col('a', 'float64', 2)]).map((r) => [r.name, r.dtype, r.nullable])).toEqual([['a', 'float', true]]);
  });
  it('builds the contract document', () => {
    const rows = [newRow({ name: 'score', dtype: 'float', nullable: false, min: '0', max: '1' }), newRow({ name: 'tier', allowed: 'a, b', regex: '^[ab]$' })];
    expect(buildContract({ rows, minRows: '10', maxAgeHours: '24', dateColumn: 'created' })).toEqual({
      columns: [
        { name: 'score', dtype: 'float', nullable: false, min: 0, max: 1 },
        { name: 'tier', dtype: 'str', nullable: true, allowed_values: ['a', 'b'], regex: '^[ab]$' },
      ],
      min_rows: 10,
      max_age_hours: 24,
      date_column: 'created',
    });
  });
  it('names the first problem', () => {
    const f = { rows: [newRow({ name: 'a' }), newRow({ name: 'a' })], minRows: '', maxAgeHours: '', dateColumn: '' };
    expect(formProblem(f)).toBe('duplicate');
    expect(formProblem({ ...f, rows: [newRow({ name: 'a', regex: '(' })] })).toBe('badRegex');
    expect(formProblem({ ...f, rows: [newRow({ name: 'a' })], maxAgeHours: '5' })).toBe('ageNeedsDate');
    expect(formProblem({ ...f, rows: [newRow({ name: 'a', min: 'x' })] })).toBe('badNumber');
    expect(formProblem({ ...f, rows: [newRow({ name: '' })] })).toBe('noName');
  });
});

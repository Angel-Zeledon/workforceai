import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Suite } from '@/api/dataval';
import { addRuleTemplate } from './DataValidationPanel';
import { QuarantinePanel } from './QuarantinePanel';
import { ValidationImportPanel } from './ValidationImportDialog';

const quarantineMock = vi.fn();
const resolveMock = vi.fn();
const cleanMock = vi.fn();
const importMock = vi.fn();

vi.mock('@/api/dataval', async (orig) => {
  const actual = await orig<typeof import('@/api/dataval')>();
  return {
    ...actual,
    datavalApi: {
      ...actual.datavalApi,
      quarantine: (...a: unknown[]) => quarantineMock(...a),
      resolveQuarantine: (...a: unknown[]) => resolveMock(...a),
      cleanCopy: (...a: unknown[]) => cleanMock(...a),
      importSuite: (...a: unknown[]) => importMock(...a),
    },
  };
});

const SUITE = { id: 'su1', workspace_id: 'w1', quarantine_enabled: true } as unknown as Suite;

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe('addRuleTemplate', () => {
  it('appends a formula or aggregate rule and leaves broken JSON alone', () => {
    const out = JSON.parse(addRuleTemplate('[]', 'expression')) as { type: string }[];
    expect(out[0]!.type).toBe('expression');
    expect(JSON.parse(addRuleTemplate(JSON.stringify(out), 'aggregate'))).toHaveLength(2);
    expect(addRuleTemplate('{oops', 'aggregate')).toBe('{oops');
  });
});

describe('<QuarantinePanel>', () => {
  it('lists open rows, releases one and saves a clean copy', async () => {
    quarantineMock.mockResolvedValue({
      items: [{ id: 'r1', suite_id: 'su1', origin: 'suite', row: { price: -1 }, reasons: [{ rule_id: 'a', type: 'range', code: 'out_of_range' }], status: 'open' }],
      total: 1,
      counts: { open: 1, released: 0, discarded: 0 },
      cap: 20000,
      open_in_workspace: 1,
    });
    resolveMock.mockResolvedValue({ resolved: 1, status: 'released' });
    cleanMock.mockResolvedValue({ data_source_id: 'd2', name: 'sales (clean)', rows: 99, removed: 1 });
    const user = userEvent.setup();
    mount(<QuarantinePanel suite={SUITE} canWrite workspaceId="w1" />);
    expect(await screen.findByText(/"price":-1/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Release' }));
    await waitFor(() => expect(resolveMock).toHaveBeenCalledWith('su1', 'released', ['r1']));
    await user.click(screen.getByRole('button', { name: 'Save a clean copy' }));
    expect(await screen.findByText(/Saved sales \(clean\) with 99 rows \(1 removed\)/)).toBeInTheDocument();
  });
});

describe('<ValidationImportPanel>', () => {
  it('previews first, lists skipped items, then creates the suite', async () => {
    importMock.mockResolvedValueOnce({ format: 'great_expectations', name: 'x', rules: [{}], skipped: [{ source: 'expect_foo', code: 'unsupported_expectation', detail: '' }], total: 2, imported: 1, suite: null });
    importMock.mockResolvedValueOnce({ format: 'great_expectations', name: 'x', rules: [{}], skipped: [], total: 2, imported: 1, suite: { id: 'new' } });
    const onImported = vi.fn();
    const user = userEvent.setup();
    mount(<ValidationImportPanel dataSourceId="d1" onImported={onImported} />);
    await user.click(screen.getByLabelText('Suite text'));
    await user.paste('{"expectations": []}');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByTestId('import-preview')).toHaveTextContent('1 of 2 expectations');
    expect(screen.getByText(/expect_foo/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Create the suite' }));
    await waitFor(() => expect(onImported).toHaveBeenCalled());
    expect(importMock.mock.calls[1]![1]).toMatchObject({ create: true });
  });
});

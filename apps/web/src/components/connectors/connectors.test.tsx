import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import fixture from '@/api/connectorCatalog.fixture.json';
import type { ConnectorCatalog, ConnectorSpec } from '@/api/connectorsApi';
import { ConnectorGallery } from './ConnectorGallery';
import { ConnectorForm } from './ConnectorForm';
import { SchemaBrowser } from './SchemaBrowser';
import { ImportOptions } from './ImportOptions';
import { FilePreview, FileReadingSettings } from './FileReadingSettings';
import { buildImportOptions, buildSpecConfig, missingSpecFields } from './connectors.helpers';

const m = vi.hoisted(() => ({ describe: vi.fn(), secretsList: vi.fn() }));

vi.mock('@/api/connectorsApi', async (orig) => ({
  ...(await orig<typeof import('@/api/connectorsApi')>()),
  connectorsApi: { describe: m.describe, catalog: vi.fn() },
}));
vi.mock('@/api/endpoints', () => ({
  secretsApi: { list: m.secretsList },
  connectionsApi: { kinds: vi.fn() },
}));

const catalog = fixture as unknown as ConnectorCatalog;
const spec = (kind: string) => catalog.connectors.find((c) => c.kind === kind) as ConnectorSpec;

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  m.secretsList.mockResolvedValue([]);
});

describe('ConnectorGallery', () => {
  it('groups sources, lists a kind with also_in in each group, and shows the gaps', () => {
    wrap(<ConnectorGallery catalog={catalog} selected="" onSelect={vi.fn()} />);
    const nosql = screen.getByRole('region', { name: /NoSQL/ });
    expect(within(nosql).getByRole('button', { name: /MongoDB/ })).toBeInTheDocument();
    expect(within(nosql).getByRole('button', { name: /DynamoDB/ })).toBeInTheDocument();
    const aws = screen.getByRole('region', { name: /AWS/ });
    expect(within(aws).getByRole('button', { name: /DynamoDB/ })).toBeInTheDocument();
    expect(screen.getByText('SFTP')).toBeInTheDocument();
    expect(screen.getByText(/Use instead: Copy the file to a bucket/)).toBeInTheDocument();
  });

  it('filters by label, short code and group name', async () => {
    const user = userEvent.setup();
    wrap(<ConnectorGallery catalog={catalog} selected="" onSelect={vi.fn()} />);
    const box = screen.getByLabelText('Search sources');
    await user.type(box, 'ddb');
    expect(screen.getAllByRole('button', { name: /DynamoDB/ }).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /PostgreSQL/ })).not.toBeInTheDocument();
    await user.clear(box);
    await user.type(box, 'nosql');
    expect(screen.getByRole('button', { name: /MongoDB/ })).toBeInTheDocument();
    await user.clear(box);
    await user.type(box, 'zzzz');
    expect(screen.getByText(/No source matches/)).toBeInTheDocument();
  });

  it('disables a source whose client is not installed and names the package', () => {
    const onSelect = vi.fn();
    wrap(<ConnectorGallery catalog={catalog} selected="" onSelect={onSelect} />);
    const mongo = screen.getByRole('button', { name: /MongoDB/ });
    expect(mongo).toBeDisabled();
    expect(mongo).toHaveTextContent('Not installed on this server: pymongo');
    expect(screen.getByRole('button', { name: /PostgreSQL/ })).toBeEnabled();
  });

  it('selects a source on click', async () => {
    const onSelect = vi.fn();
    wrap(<ConnectorGallery catalog={catalog} selected="" onSelect={onSelect} />);
    await userEvent.click(screen.getByRole('button', { name: /SQLite/ }));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ kind: 'sqlite' }));
  });
});

function Form({ s, onFile }: { s: ConnectorSpec; onFile?: (f: File | null) => void }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [secret, setSecret] = useState('');
  const [pw, setPw] = useState('');
  return (
    <ConnectorForm
      wsId="ws-1"
      spec={s}
      values={values}
      onValuesChange={setValues}
      secretId={secret}
      onSecretIdChange={setSecret}
      newPassword={pw}
      onNewPasswordChange={setPw}
      onDatabaseFileChange={onFile}
    />
  );
}

describe('ConnectorForm', () => {
  it('puts a "?" next to every field and the credentials, advanced ones inside the section', async () => {
    const s = spec('rds_postgres');
    wrap(<Form s={s} />);
    await userEvent.click(screen.getByRole('button', { name: /Advanced settings/ }));
    // one tip per field + the saved-secret picker + the credential box
    expect(screen.getAllByRole('button', { name: /^About / })).toHaveLength(s.fields.length + 2);
    expect(screen.getByLabelText('Host')).toBeRequired();
    expect(screen.getByText('Aurora works the same way.')).toBeInTheDocument();
  });

  it('renders a file picker for a database file and reports the chosen file', async () => {
    const onFile = vi.fn();
    wrap(<Form s={spec('sqlite')} onFile={onFile} />);
    const input = screen.getByLabelText('Database file') as HTMLInputElement;
    expect(input.type).toBe('file');
    await userEvent.upload(input, new File(['x'], 'a.sqlite'));
    expect(onFile).toHaveBeenCalledWith(expect.objectContaining({ name: 'a.sqlite' }));
    expect(screen.getByText('This source needs no credentials.')).toBeInTheDocument();
  });

  it('shows the hand-written form with "?" tips for a legacy kind', () => {
    wrap(<Form s={spec('postgres')} />);
    expect(screen.getByLabelText('Host')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'About Host' })).toBeInTheDocument();
  });

  it('builds typed config and finds missing required fields', () => {
    const s = spec('rds_postgres');
    expect(missingSpecFields(s, { host: 'h' })).toEqual(['database']);
    expect(buildSpecConfig(s, { host: 'h', database: 'd', iam_auth: 'true', user: '' })).toEqual({
      host: 'h',
      port: 5432,
      database: 'd',
      iam_auth: true,
    });
  });
});

describe('SchemaBrowser', () => {
  it('opens a table to its columns with type and nullability', async () => {
    m.describe.mockResolvedValue({
      columns: [
        { name: 'id', dtype: 'int64', nullable: false },
        { name: 'address.city', dtype: 'object', nullable: true },
      ],
    });
    const onPick = vi.fn();
    wrap(
      <SchemaBrowser
        workspaceId="ws-1"
        connectionId="c-1"
        tables={['orders', 'users']}
        collection
        selected=""
        onPick={onPick}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show columns: orders' }));
    expect(await screen.findByText('address.city')).toBeInTheDocument();
    expect(m.describe).toHaveBeenCalledWith('ws-1', 'c-1', 'orders');
    expect(screen.getByText(/inferred from a sample/)).toBeInTheDocument();
    expect(screen.getAllByRole('columnheader')).toHaveLength(3);
    await userEvent.click(screen.getByRole('button', { name: 'users' }));
    expect(onPick).toHaveBeenCalledWith('users');
  });

  it('says so when there is nothing to read', () => {
    wrap(
      <SchemaBrowser
        workspaceId="ws-1"
        connectionId="c-1"
        tables={[]}
        collection={false}
        selected=""
        onPick={vi.fn()}
      />,
    );
    expect(screen.getByText(/Nothing to read here/)).toBeInTheDocument();
  });
});

describe('ImportOptions', () => {
  function Opts({ s }: { s: ConnectorSpec }) {
    const [v, setV] = useState<Record<string, string>>({});
    return (
      <>
        <ImportOptions spec={s} values={v} onChange={setV} />
        <output data-testid="built">{JSON.stringify(buildImportOptions(s, v) ?? null)}</output>
      </>
    );
  }

  it('offers filter, sample size and the incremental key for a collection kind', async () => {
    const user = userEvent.setup();
    const s = spec('dynamodb');
    render(<Opts s={s} />);
    expect(screen.getByLabelText('Filter')).toBeInTheDocument();
    expect(screen.getByLabelText('Sample size')).toBeInTheDocument();
    expect(screen.queryByLabelText('Unique key for updates')).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Incremental key'), 'updated_at');
    expect(screen.getByLabelText('Unique key for updates')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Row limit'), '50');
    expect(screen.getByTestId('built')).toHaveTextContent('{"incremental_key":"updated_at","limit":50}');
  });

  it('sends nothing for an untouched form and hides itself for kinds without options', () => {
    render(<Opts s={spec('rds_postgres')} />);
    expect(screen.getByTestId('built')).toHaveTextContent('null');
    const bare = { ...spec('rds_postgres'), capabilities: ['sql' as const], options: [] };
    const { container } = render(<ImportOptions spec={bare} values={{}} onChange={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('file reading settings', () => {
  it('shows what was detected, lets the person change it, and previews rows', async () => {
    const onChange = vi.fn();
    const info = {
      format: 'csv',
      detected: { delimiter: ';', encoding: 'cp1252', decimal: ',', header_row: 1 },
      columns: [{ name: 'a' }, { name: 'b' }],
      sample_rows: [{ a: 1, b: 'x' }],
    };
    render(<FileReadingSettings format="csv" info={info} options={{}} onChange={onChange} />);
    expect(screen.getByText(/Detected: delimiter ;, encoding cp1252, decimal ,/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Delimiter'), ';');
    expect(onChange).toHaveBeenCalledWith({ delimiter: ';' });
    render(<FilePreview info={info} />);
    expect(screen.getByText('x')).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole('button', { name: /^About / }).length).toBeGreaterThan(4));
  });

  it('asks for the zip member only when there are several', () => {
    const info = { format: 'zip', members: ['a.csv', 'b.csv'], columns: [], sample_rows: [] };
    render(<FileReadingSettings format="zip" info={info} options={{}} onChange={vi.fn()} />);
    expect(screen.getByLabelText('File inside the archive')).toBeInTheDocument();
  });
});

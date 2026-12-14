import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingEnvironment } from '@/pages/__fixtures__/training';
import { EnvironmentPicker } from './EnvironmentPicker';

const createMock = vi.fn();
const listMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingEnvironmentsApi: {
    list: (ws: string, archived?: boolean) => listMock(ws, archived),
    create: (ws: string, body: unknown) => createMock(ws, body),
  },
}));

function Harness({ initial = '' }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <EnvironmentPicker wsId="ws-1" id="env" value={value} onChange={setValue} emptyLabel="Nothing" />
      <output data-testid="value">{value}</output>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  createMock.mockReset();
  listMock.mockReset();
  listMock.mockResolvedValue([
    trainingEnvironment({ id: 'e1', name: 'torch-gpu', version: 2 }),
    trainingEnvironment({ id: 'e0', name: 'torch-gpu', version: 1, archived_at: '2026-01-01T00:00:00Z' }),
  ]);
});

describe('<EnvironmentPicker>', () => {
  it('lists active versions and shows archived ones read-only', async () => {
    render(<Harness />);
    const active = await screen.findByRole('option', { name: /torch-gpu v2/ });
    expect(active).not.toBeDisabled();
    expect(screen.getByRole('option', { name: /torch-gpu v1/ })).toBeDisabled();
    expect(listMock).toHaveBeenCalledWith('ws-1', true);
  });

  it('explains an archived choice', async () => {
    render(<Harness initial="e0" />);
    // The harness's <output> is also a status: look at the note under the box.
    expect(await screen.findByText(/torch-gpu v1/, { selector: 'p[role="status"]' })).toBeInTheDocument();
  });

  it('asks for a name and a spec before saving', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await screen.findByRole('option', { name: /torch-gpu v2/ });
    await user.click(screen.getByRole('button', { name: 'New environment' }));
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    expect(createMock).not.toHaveBeenCalled();
    expect(screen.getByText('Give the environment a name.')).toBeInTheDocument();
  });

  it('creates a version and selects it', async () => {
    createMock.mockResolvedValue(trainingEnvironment({ id: 'e9', name: 'new-env', version: 1 }));
    const user = userEvent.setup();
    render(<Harness />);
    await screen.findByRole('option', { name: /torch-gpu v2/ });
    await user.click(screen.getByRole('button', { name: 'New environment' }));
    await user.type(screen.getByLabelText('Name'), 'new-env');
    await user.type(screen.getByLabelText('requirements.txt'), 'numpy');
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(screen.getByTestId('value')).toHaveTextContent('e9'));
    expect(createMock).toHaveBeenCalledWith(
      'ws-1',
      expect.objectContaining({ name: 'new-env', kind: 'pip', spec: 'numpy', gpu: false }),
    );
  });
});

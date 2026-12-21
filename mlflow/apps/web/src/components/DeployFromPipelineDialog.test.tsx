import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AxiosError, type AxiosResponse } from 'axios';
import { DeployFromPipelineDialog } from './DeployFromPipelineDialog';

const createMock = vi.fn();
const suggestionMock = vi.fn();
const access = vi.hoisted(() => ({ isAdmin: false }));

vi.mock('@/api/endpoints', () => ({
  deploymentsApi: {
    create: (id: string, body: unknown) => createMock(id, body),
    suggestion: (id: string) => suggestionMock(id),
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ isAdmin: access.isAdmin, canWrite: true }),
}));

function conflict(slug: string) {
  const res = {
    status: 409,
    data: { code: 'endpoint_slug_slug_already_in_use', detail: 'x', params: { slug } },
  } as AxiosResponse;
  return new AxiosError('conflict', 'ERR_BAD_REQUEST', undefined, undefined, res);
}

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DeployFromPipelineDialog open onClose={() => {}} pipelineId="p-1" pipelineName="iris" workspaceId="w-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  access.isAdmin = false;
  suggestionMock.mockRejectedValue(new Error('none'));
});

describe('<DeployFromPipelineDialog>', () => {
  it('says why a typed name cannot be used, and keeps Deploy disabled', async () => {
    open();
    const input = screen.getByRole('textbox');
    await userEvent.clear(input);
    await userEvent.type(input, 'ab$');
    expect(screen.getByRole('alert')).toHaveTextContent(/lowercase letters, digits and dashes/i);
    expect(screen.getByRole('button', { name: /^deploy$/i })).toBeDisabled();
  });

  it('turns underscores and spaces into dashes while typing', async () => {
    open();
    const input = screen.getByRole('textbox') as HTMLInputElement;
    await userEvent.clear(input);
    await userEvent.type(input, 'my model_v1');
    expect(input.value).toBe('my-model-v1');
  });

  it('says that a public deployment needs no sign-in before it is created', async () => {
    access.isAdmin = true;
    open();
    const mode = document.querySelector('option[value="public"]')!.closest('select')!;
    expect(screen.queryByText(/without signing in and without a key/i)).not.toBeInTheDocument();
    expect(mode).not.toHaveTextContent(/signed-in user/i);
    await userEvent.selectOptions(mode, 'public');
    expect(screen.getByText(/without signing in and without a key/i)).toBeInTheDocument();
  });

  it('offers a free name when the slug is already taken', async () => {
    createMock.mockRejectedValueOnce(conflict('iris'));
    open();
    await userEvent.click(screen.getByRole('button', { name: /^deploy$/i }));
    expect(await screen.findByText(/already used by another deployment/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /use "iris-2" instead/i }));
    expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('iris-2');
    await waitFor(() => expect(screen.queryByText(/already used/i)).not.toBeInTheDocument());
  });

  it('proposes a slug that names the algorithm and recipe, and shows what it serves', async () => {
    suggestionMock.mockResolvedValue({
      endpoint_slug: 'iris-lr-auto',
      model: {
        name: 'iris-lr-auto',
        version: 1,
        algorithm: { id: 'lr', name: 'Logistic Regression' },
        recipe: { mode: 'auto', variant_id: null, name: 'Auto' },
        trial_id: 't1',
        run_id: 'r1',
      },
    });
    open();
    await waitFor(() =>
      expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('iris-lr-auto'),
    );
    expect(screen.getByTestId('deploy-model')).toHaveTextContent('Logistic Regression');
    expect(screen.getByTestId('deploy-model')).toHaveTextContent('Auto');
  });
});

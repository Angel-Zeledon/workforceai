import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { EnvironmentBuilds } from './EnvironmentBuilds';

const buildsMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingEnvironmentsApi: { builds: (id: string) => buildsMock(id) },
}));

const DIGEST = `sha256:${'ab'.repeat(32)}`;

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <EnvironmentBuilds environmentId="e1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  buildsMock.mockReset();
});

describe('<EnvironmentBuilds>', () => {
  it('lists the images with their digest, source and uses', async () => {
    buildsMock.mockResolvedValue([
      {
        id: 'b1',
        environment_id: 'e1',
        agent_id: 'a1',
        image_ref: 'mymlflow-env:0123456789abcdef0123',
        image_digest: DIGEST,
        source: 'built',
        base_image: 'python:3.12-slim',
        build_seconds: 41.4,
        size_bytes: 123456789,
        use_count: 3,
        created_at: null,
        last_used_at: null,
      },
    ]);
    renderIt();
    expect(await screen.findByDisplayValue(DIGEST)).toBeInTheDocument();
    expect(buildsMock).toHaveBeenCalledWith('e1');
    expect(screen.getByText('mymlflow-env:0123456789abcdef0123')).toBeInTheDocument();
    expect(screen.getByText('Built')).toBeInTheDocument();
    expect(screen.getByText('Jobs: 3')).toBeInTheDocument();
    expect(screen.getByText('41 s to build')).toBeInTheDocument();
  });

  it('says so when no image exists yet', async () => {
    buildsMock.mockResolvedValue([]);
    renderIt();
    expect(await screen.findByText(/No image has been built or pulled/)).toBeInTheDocument();
  });

  it('shows the error when the list cannot be read', async () => {
    // A rejection created inside the call (mockRejectedValue builds it up front,
    // which vitest reports as unhandled before the query catches it).
    buildsMock.mockImplementation(() => Promise.reject(new Error('boom')));
    renderIt();
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
  });
});

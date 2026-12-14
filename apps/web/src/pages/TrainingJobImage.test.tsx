import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingJob } from '@/pages/__fixtures__/training';
import { TrainingJobDetail } from './TrainingJobDetail';

const getMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingJobsApi: {
    get: (id: string) => getMock(id),
    cancel: vi.fn(),
    retry: vi.fn(),
    logs: () => Promise.resolve({ lines: [], next: 0, done: true }),
  },
}));
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'editor', isLoading: false, isAdmin: false, canWrite: true }),
}));

const DIGEST = `sha256:${'cd'.repeat(32)}`;

function renderAt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/projects/p1/training-jobs/j1']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/:jobId" element={<TrainingJobDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  getMock.mockReset();
});

describe('<TrainingJobDetail> image', () => {
  it('shows the digest of the image the job ran in, with a copy field', async () => {
    getMock.mockResolvedValue(
      trainingJob({ image: { digest: DIGEST, ref: 'mymlflow-env:abc', source: 'pulled' } }),
    );
    renderAt();
    expect(await screen.findByTestId('job-image')).toHaveTextContent('mymlflow-env:abc');
    expect(screen.getByDisplayValue(DIGEST)).toBeInTheDocument();
    expect(screen.getByText('Pulled')).toBeInTheDocument();
  });

  it('says when the job ran in a plain Python', async () => {
    getMock.mockResolvedValue(trainingJob({ image: null }));
    renderAt();
    expect(await screen.findByText(/No container image/)).toBeInTheDocument();
  });
});

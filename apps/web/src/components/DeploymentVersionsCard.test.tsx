import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { DeploymentVersionsCard } from './DeploymentVersionsCard';

const versionsMock = vi.fn();
const rollbackMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  pipelinesApi: { versions: (id: string) => versionsMock(id) },
  deploymentsApi: { rollback: (id: string, body: unknown) => rollbackMock(id, body) },
  describeApi: { models: vi.fn().mockResolvedValue([{ id: 'lr', name: 'Logistic Regression' }]) },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

const pipeline = (id: string, version: number) => ({
  id,
  name: 'churn',
  version,
  model_id: 'lr',
  sha256: 'abcdef0123456789',
  created_at: '2026-11-01T00:00:00Z',
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe('<DeploymentVersionsCard>', () => {
  it('shows the single-version note (not a spinner) when the deployment has no pipeline', () => {
    render(wrap(<DeploymentVersionsCard deploymentId="d-1" currentPipelineId={null} />));
    expect(screen.getByText(/only one version of this pipeline exists/i)).toBeInTheDocument();
    expect(screen.queryByText(/loading versions/i)).not.toBeInTheDocument();
    expect(versionsMock).not.toHaveBeenCalled();
  });

  it('shows a retry card when the versions request fails', async () => {
    versionsMock.mockRejectedValue(new Error('boom'));
    render(wrap(<DeploymentVersionsCard deploymentId="d-1" currentPipelineId="p-2" />));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('confirms a rollback in a dialog, not a native confirm, and names the model', async () => {
    versionsMock.mockResolvedValue({ family_id: 'f', items: [pipeline('p-1', 1), pipeline('p-2', 2)] });
    rollbackMock.mockResolvedValue({});
    const nativeConfirm = vi.spyOn(window, 'confirm');
    const user = userEvent.setup();
    render(wrap(<DeploymentVersionsCard deploymentId="d-1" currentPipelineId="p-2" />));

    expect(await screen.findAllByText('Logistic Regression')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: 'Rollback to v1' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/roll back this deployment/i);
    expect(rollbackMock).not.toHaveBeenCalled();
    await user.click(
      screen.getAllByRole('button', { name: 'Rollback to v1' }).find((b) => dialog.contains(b))!,
    );
    await waitFor(() => expect(rollbackMock).toHaveBeenCalledWith('d-1', { pipeline_id: 'p-1' }));
    expect(nativeConfirm).not.toHaveBeenCalled();
  });

  it('hides rollback for read-only roles', async () => {
    versionsMock.mockResolvedValue({ family_id: 'f', items: [pipeline('p-1', 1), pipeline('p-2', 2)] });
    render(wrap(<DeploymentVersionsCard deploymentId="d-1" currentPipelineId="p-2" canWrite={false} />));
    await screen.findAllByText('Logistic Regression');
    expect(screen.queryByRole('button', { name: /rollback/i })).not.toBeInTheDocument();
  });
});

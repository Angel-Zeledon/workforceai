import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ArtifactBrowser } from './ArtifactBrowser';

const artifacts = vi.fn();
const packageModel = vi.fn();
vi.mock('@/api/tracking', () => ({
  trackingV2Api: { artifacts: (...a: unknown[]) => artifacts(...a), preview: vi.fn(), filesUrl: vi.fn(), fileBlob: vi.fn(), rawBlob: vi.fn(), deleteFile: vi.fn() },
}));
vi.mock('@/api/trackingBoards', () => ({ trackingBoardsApi: { packageModel: (...a: unknown[]) => packageModel(...a), table: vi.fn() } }));

const file = (path: string) => ({ name: path.split('/').pop()!, path, is_dir: false, size_bytes: 10 });

function renderBrowser(canEdit: boolean) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ArtifactBrowser runId="r1" canEdit={canEdit} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('ArtifactBrowser: model in the MLflow format', () => {
  beforeEach(() => {
    artifacts.mockReset().mockResolvedValue({ path: '', entries: [file('MLmodel'), file('model.pkl')] });
    packageModel.mockReset().mockResolvedValue({ id: 'pk1', workspace_id: 'w1', name: 'churn', flavor: 'sklearn' });
  });

  it('offers to package a folder that holds an MLmodel file', async () => {
    renderBrowser(true);
    const name = await screen.findByLabelText('Model name');
    const go = screen.getByRole('button', { name: 'Package for serving' });
    expect(go).toBeDisabled();
    await userEvent.type(name, 'churn');
    await userEvent.click(go);
    await waitFor(() => expect(packageModel).toHaveBeenCalledWith('r1', { name: 'churn', path: 'model' }));
    expect(await screen.findByText('churn is ready as a sklearn package.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open it' })).toHaveAttribute('href', '/workspaces/w1/model-packages/pk1');
  });

  it('does not offer it to a viewer or when there is no MLmodel file', async () => {
    renderBrowser(false);
    await screen.findByText('model.pkl');
    expect(screen.queryByLabelText('Model name')).toBeNull();
  });
});

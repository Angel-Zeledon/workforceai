import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AgentArtifactsCard } from './AgentArtifactsCard';

const list = vi.fn();
const dl = vi.fn();
const save = vi.fn();
vi.mock('@/api/trialInsights', () => ({
  trialInsightsApi: {
    agentArtifacts: (...a: unknown[]) => list(...a),
    downloadArtifact: (...a: unknown[]) => {
      dl(...a);
      return Promise.resolve(new Blob(['x']));
    },
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: (...a: unknown[]) => save(...a) }));

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AgentArtifactsCard runId="r1" trialId="t1234567890" />
    </QueryClientProvider>,
  );
}

describe('AgentArtifactsCard', () => {
  it('hides itself without files', async () => {
    list.mockResolvedValue([]);
    const { container } = renderCard();
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('offers a download only for a verified ONNX file', async () => {
    const user = userEvent.setup();
    list.mockResolvedValue([
      { id: 'a1', kind: 'model', status: 'quarantined', size_bytes: 2048, sha256: 'abc', detail: null, created_at: null },
      { id: 'a2', kind: 'onnx', status: 'verified', size_bytes: 1024, sha256: 'def', detail: null, created_at: null },
      { id: 'a3', kind: 'onnx', status: 'rejected', size_bytes: 1024, sha256: 'ghi', detail: null, created_at: null },
    ]);
    renderCard();
    expect(await screen.findByText('Quarantined')).toBeInTheDocument();
    expect(screen.getByText('Rejected')).toBeInTheDocument();
    const buttons = screen.getAllByRole('button', { name: 'Download ONNX' });
    expect(buttons).toHaveLength(1);
    await user.click(buttons[0]!);
    await waitFor(() => expect(dl).toHaveBeenCalledWith('r1', 't1234567890', 'a2'));
    expect(save).toHaveBeenCalled();
  });
});

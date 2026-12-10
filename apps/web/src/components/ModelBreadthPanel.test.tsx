import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ModelBreadthPanel } from './ModelBreadthPanel';

vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: {
    metrics: async () => [
      { id: 'm1', name: 'cost', kind: 'expression', expression: 'fp() * 5', entrypoint: null, greater_is_better: false, task: 'any', version: 1, last_check: null },
    ],
    neural: async () => ({ available: false, torch: false, keras: false, gpu_image: false }),
    estimators: async () => [],
    visionModels: async () => [
      { slug: 'a', task: 'classification', name: 'ResNet-50', license: 'apache-2.0', weights_license: 'apache-2.0', commercial_use: 'yes', requires_ack: false, license_url: '' },
      { slug: 'b', task: 'detection', name: 'Faster R-CNN', license: 'BSD-3-Clause', weights_license: 'x', commercial_use: 'conditions', requires_ack: true, license_url: '' },
    ],
    createMetric: vi.fn(),
    archiveMetric: vi.fn(),
  },
}));

describe('ModelBreadthPanel', () => {
  it('lists metrics, hides neural networks when absent, flags weights that need a terms check', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ModelBreadthPanel wsId="ws1" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('cost')).toBeTruthy();
    expect(await screen.findByText(/not installed on this server/i)).toBeTruthy();
    expect(await screen.findByText('Check terms')).toBeTruthy();
    expect(screen.getByText('Permissive')).toBeTruthy();
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { guessInputs, parseSampleRows } from '@/api/featPlatform';
import type { FeatureView } from './featstoreTypes';
import { OnlineStorePanel, StreamsPanel, TransformsCard } from './FeaturePlatformPanels';

const backendsMock = vi.fn();
const benchMock = vi.fn();
const streamsMock = vi.fn();
const patchStreamMock = vi.fn();
const transformsMock = vi.fn();
const previewMock = vi.fn();

vi.mock('@/api/featPlatform', async (orig) => {
  const actual = await orig<typeof import('@/api/featPlatform')>();
  return {
    ...actual,
    featPlatformApi: {
      ...actual.featPlatformApi,
      backends: (...a: unknown[]) => backendsMock(...a),
      benchmark: (...a: unknown[]) => benchMock(...a),
      streams: (...a: unknown[]) => streamsMock(...a),
      patchStream: (...a: unknown[]) => patchStreamMock(...a),
      transforms: (...a: unknown[]) => transformsMock(...a),
      previewTransform: (...a: unknown[]) => previewMock(...a),
    },
  };
});
vi.mock('@/api/endpoints', () => ({ featureStoreApi: { update: vi.fn() } }));

const VIEW = { id: 'v1', workspace_id: 'w1', online_store: 'db', online_row_count: 10 } as unknown as FeatureView;

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => vi.clearAllMocks());

describe('helpers', () => {
  it('finds the fields a set of formulas reads, skipping earlier outputs and functions', () => {
    const inputs = guessInputs([
      { name: 'ratio', expr: 'amount / (1 + [item count])' },
      { name: 'big', expr: 'if(ratio > 2, "yes", "no")' },
    ]);
    expect([...inputs].sort()).toEqual(['amount', 'item count']);
  });

  it('parses sample rows as JSON lines or an array and refuses the rest', () => {
    expect(parseSampleRows('{"a":1}\n{"a":2}')).toHaveLength(2);
    expect(parseSampleRows('[{"a":1}]')).toHaveLength(1);
    expect(parseSampleRows('not json')).toBeNull();
    expect(parseSampleRows('[1,2]')).toBeNull();
    expect(parseSampleRows('')).toBeNull();
  });
});

describe('<OnlineStorePanel>', () => {
  it('disables Redis when the server has none and shows the latency result', async () => {
    backendsMock.mockResolvedValue({ db: { available: true }, redis: { available: false }, cache: { seconds: 5, max_entries: 1 }, kafka_available: false, platform_streams_available: false });
    benchMock.mockResolvedValue({ feature_view_id: 'v1', store: 'db', samples: 200, p50_ms: 1.5, p95_ms: 3.25, p99_ms: 4 });
    const user = userEvent.setup();
    mount(<OnlineStorePanel view={VIEW} editable />);
    expect(await screen.findByText(/Redis is not available on this server/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Measure read latency' }));
    expect(await screen.findByTestId('benchmark-result')).toHaveTextContent('3.25 ms');
  });
});

describe('<StreamsPanel>', () => {
  it('lists streams with counts and stops a running one', async () => {
    streamsMock.mockResolvedValue({
      items: [
        { id: 's1', feature_view_id: 'v1', name: 'clicks', kind: 'redis_streams', enabled: true, state: 'running', processed_rows: 12, rejected_rows: 2, recent_rejects: [{ at: '2026-12-09T10:00:00Z', code: 'feature_row_missing_key', message: 'no key' }], last_error: null, last_message_at: null },
      ],
      limits: { max_feature_stream_ingests: 2, streams: 1 },
      platform_available: false,
      kafka_available: false,
    });
    patchStreamMock.mockResolvedValue({});
    const user = userEvent.setup();
    mount(<StreamsPanel view={VIEW} editable />);
    expect(await screen.findByText('clicks')).toBeInTheDocument();
    expect(screen.getByText(/12 rows written, 2 rejected/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(patchStreamMock).toHaveBeenCalledWith('s1', { enabled: false }));
  });
});

describe('<TransformsCard>', () => {
  it('previews formulas over sample rows', async () => {
    transformsMock.mockResolvedValue({ items: [], limits: { max_feature_transforms: 20 }, max_rows_per_request: 1000 });
    previewMock.mockResolvedValue({ rows: [{ ratio: 10 }], errors: {} });
    const user = userEvent.setup();
    mount(<TransformsCard workspaceId="w1" canWrite />);
    await user.click(await screen.findByRole('button', { name: 'New transform set' }));
    await user.type(screen.getByLabelText('New feature'), 'ratio');
    await user.type(screen.getByLabelText('Formula'), 'amount / items');
    const sample = screen.getByLabelText(/Sample rows/);
    await user.click(sample);
    await user.paste('{"amount": 40, "items": 4}');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(previewMock).toHaveBeenCalled());
    const [ws, body] = previewMock.mock.calls[0]!;
    expect(ws).toBe('w1');
    expect(body.inputs.map((i: { name: string }) => i.name)).toEqual(['amount', 'items']);
    expect(await screen.findByTestId('transform-preview')).toHaveTextContent('"ratio": 10');
  });
});

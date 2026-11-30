import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { checkPicked, ImagePredictTester, topProbabilities } from './ImagePredictTester';

const m = vi.hoisted(() => ({ predict: vi.fn() }));
vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imagePredictApi: { predict: m.predict },
}));

const LIMITS = { max_images: 2, max_image_mb: 1 };
const img = (name: string, type = 'image/jpeg', size = 10) => new File([new Uint8Array(size)], name, { type });

function renderTester(active = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ImagePredictTester endpointSlug="shoes" limits={LIMITS} active={active} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  let n = 0;
  URL.createObjectURL = vi.fn(() => `blob:${n++}`);
  URL.revokeObjectURL = vi.fn();
});

describe('checkPicked', () => {
  it('keeps good photos and reports type, size and count problems', () => {
    const r = checkPicked(
      [img('a.jpg'), img('b.gif', 'image/gif'), img('big.png', 'image/png', 2 * 1024 * 1024), img('c.webp', 'image/webp'), img('d.jpg')],
      [],
      LIMITS,
    );
    expect(r.files.map((f) => f.name)).toEqual(['a.jpg', 'c.webp']);
    expect(r.problems.map((p) => p.key)).toEqual(['notImage', 'tooBig', 'tooMany']);
  });
  it('accepts by extension when the browser gives no type', () => {
    expect(checkPicked([img('x.JPG', '')], [], LIMITS).files).toHaveLength(1);
  });
});

describe('topProbabilities', () => {
  it('sorts and keeps five', () => {
    const p = { a: 0.1, b: 0.5, c: 0.2, d: 0.05, e: 0.03, f: 0.12 };
    expect(topProbabilities(p).map(([k]) => k)).toEqual(['b', 'c', 'f', 'a', 'd']);
    expect(topProbabilities(undefined)).toEqual([]);
  });
});

describe('ImagePredictTester', () => {
  it('previews the photo, sends it and shows the label with sorted probabilities', async () => {
    m.predict.mockResolvedValue({
      predictions: [{ index: 0, prediction: 'red', probabilities: { blue: 0.2, red: 0.8 } }],
      latency_ms: 12.34,
      input_kind: 'image',
      request_id: 'abcdef123456',
      model: null,
    });
    renderTester();
    expect(screen.getByRole('button', { name: 'Classify 0 photos' })).toBeDisabled();
    const file = img('shoe.jpg');
    fireEvent.change(screen.getByLabelText('Photos to classify'), { target: { files: [file] } });
    expect(await screen.findByRole('img', { name: 'shoe.jpg' })).toHaveAttribute('src', 'blob:0');
    await userEvent.click(screen.getByRole('button', { name: 'Classify 1 photo' }));
    await waitFor(() => expect(m.predict).toHaveBeenCalledWith('shoes', [file]));
    const results = await screen.findByTestId('image-results');
    expect(results).toHaveTextContent('red');
    const items = screen.getAllByRole('listitem').filter((li) => /%/.test(li.textContent ?? ''));
    expect(items[0]).toHaveTextContent('red');
    expect(items[0]).toHaveTextContent('80.0%');
  });

  it('rejects a wrong file client-side and shows API errors localised', async () => {
    m.predict.mockRejectedValue({ response: { status: 429, data: { code: 'image_predict_busy' } } });
    renderTester();
    fireEvent.change(screen.getByLabelText('Photos to classify'), {
      target: { files: [img('doc.pdf', 'application/pdf'), img('ok.png', 'image/png')] },
    });
    expect(await screen.findByText('"doc.pdf" is not a jpg, png or webp photo.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Classify 1 photo' }));
    expect(await screen.findByText(/busy classifying other images/)).toBeInTheDocument();
  });

  it('cannot send while the deployment is not serving', () => {
    renderTester(false);
    fireEvent.change(screen.getByLabelText('Photos to classify'), { target: { files: [img('a.jpg')] } });
    expect(screen.getByRole('button', { name: 'Classify 1 photo' })).toBeDisabled();
  });
});

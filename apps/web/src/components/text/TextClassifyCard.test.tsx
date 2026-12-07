import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { DatasetColumn } from '@/api/endpoints';
import type { TextPrep } from '@/api/textEndpoints';
import { TextClassifyCard } from './TextClassifyCard';

const m = vi.hoisted(() => ({ caps: vi.fn(), get: vi.fn(), start: vi.fn(), train: vi.fn(), canWrite: { v: true } }));
vi.mock('@/api/textEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/textEndpoints')>()),
  textFeaturesApi: { capabilities: m.caps, get: m.get, start: m.start, train: m.train },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.v, isAdmin: true }),
}));

const CAPS = {
  enabled: true, model_available: true, max_rows: 5000, max_chars: 2000, max_tokens: 128, max_classes: 50,
  embed_minutes: 15, algorithms: ['lr', 'knn'], predict: { max_rows: 32, max_chars: 2000 }, languages: ['es', 'en'], model: null,
};
const col = (over: Partial<DatasetColumn>): DatasetColumn => ({
  name: 'c', dtype: 'object', kind: 'categorical', missing: 0, missing_pct: 0, unique: 3, cardinality_pct: 1,
  is_constant: false, is_id_like: false, stats: null, histogram: [], top_values: [], sample_values: [], ...over,
});
const PROFILE = {
  shape: { rows: 300, cols: 3 },
  columns: [col({ name: 'ticket', kind: 'text', unique: 290 }), col({ name: 'category', unique: 3 }), col({ name: 'owner', unique: 4 })],
};
const prep = (over: Partial<TextPrep>): TextPrep => ({ status: 'queued', job_id: 'j', text_column: 'ticket', target: 'category', done: 0, total: 0, ...over });

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}
function renderCard(profile = PROFILE) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/x']}>
        <Routes>
          <Route path="/x" element={<TextClassifyCard wsId="w1" sourceId="s1" profile={profile} />} />
          <Route path="/runs/:id" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.v = true;
  m.caps.mockResolvedValue(CAPS);
  m.get.mockResolvedValue(null);
});

describe('TextClassifyCard', () => {
  it('stays out of the way when the file has no text column', async () => {
    renderCard({ ...PROFILE, columns: [col({ name: 'category' })] });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId('text-card-title')).toBeNull();
  });

  it('explains in plain words, offers the columns and starts the preparation', async () => {
    m.start.mockResolvedValue({ job_id: 'j', text_features: prep({}) });
    renderCard();
    expect(await screen.findByText(/free text/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Text to classify')).toBeInTheDocument();
    expect(await screen.findByText(/Up to 5.?000 rows/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Prepare text' }));
    await waitFor(() => expect(m.start).toHaveBeenCalledWith('s1', { text_column: 'ticket', target_column: 'category' }));
  });

  it('shows progress, with an estimate only when the speed is known', async () => {
    m.get.mockResolvedValue(prep({ status: 'running', done: 50, total: 200, texts_per_s: 1 }));
    renderCard();
    expect(await screen.findByRole('progressbar')).toHaveAttribute('aria-valuenow', '25');
    expect(screen.getByTestId('text-progress-count')).toHaveTextContent('50 of 200 texts read');
    expect(screen.getByText(/3 minutes left/)).toBeInTheDocument();
  });

  it('lists what was cut before training, then trains and opens the run', async () => {
    m.get.mockResolvedValue(
      prep({ status: 'ready', rows: 290, seconds: 4, classes: { a: 100, b: 190 }, chars_truncated: 2, tokens_truncated: 5, max_chars: 2000, dropped_classes: 1 }),
    );
    m.train.mockResolvedValue({ run_id: 'run9' });
    renderCard();
    const notes = await screen.findByTestId('text-notes');
    expect(notes).toHaveTextContent('2 texts were longer than 2000 characters and were cut.');
    expect(notes).toHaveTextContent('5 texts were too long for the model to read in full');
    expect(notes).toHaveTextContent('1 class with fewer than 5 texts was left out.');
    await userEvent.click(screen.getByRole('button', { name: 'Train' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/runs/run9'));
  });

  it('shows a plain failure and allows trying again', async () => {
    m.get.mockResolvedValue(prep({ status: 'failed', error: { code: 'text_need_two_classes', min_per_class: 5 } }));
    renderCard();
    expect(await screen.findByRole('alert')).toHaveTextContent(/at least two classes/);
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled();
  });

  it('viewers see no action buttons', async () => {
    m.canWrite.v = false;
    renderCard();
    expect(await screen.findByText(/Only editors can prepare or train/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Prepare text' })).toBeNull();
  });

  it('says so when the server has no text model', async () => {
    m.caps.mockResolvedValue({ ...CAPS, model_available: false });
    renderCard();
    expect(await screen.findByText(/not installed on this server/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prepare text' })).toBeDisabled();
  });

  it('shows the error of a refused start', async () => {
    m.start.mockRejectedValue({ isAxiosError: true, response: { status: 429, data: { code: 'text_embed_busy' } } });
    renderCard();
    await userEvent.click(await screen.findByRole('button', { name: 'Prepare text' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

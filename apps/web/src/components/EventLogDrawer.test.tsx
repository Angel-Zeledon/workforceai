import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { i18n } from '@/i18n';
import { useAuthStore } from '@/state/auth';

vi.mock('@/api/endpoints', () => ({
  describeApi: {
    models: vi.fn().mockResolvedValue([
      { id: 'lr', name: 'Logistic Regression' },
      { id: 'rf', name: 'Random Forest' },
    ]),
  },
}));

import { EventLogDrawer } from './EventLogDrawer';

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: ((e: unknown) => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose = null;
  onerror = null;
  constructor() {
    FakeWebSocket.instances.push(this);
  }
  close() {}
  send(ev: unknown) {
    this.onmessage?.({ data: JSON.stringify(ev) });
  }
}

const realWS = globalThis.WebSocket;

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <EventLogDrawer runId="r1" open onClose={() => {}} />
    </QueryClientProvider>,
  );
}

const ev = (kind: string, payload: Record<string, unknown>, message: string, ts: number) => ({
  kind,
  payload,
  message,
  timestamp: ts,
  duration_ms: null,
  experiment_id: null,
});

describe('EventLogDrawer', () => {
  beforeEach(async () => {
    FakeWebSocket.instances = [];
    // jsdom has no layout, so no scrollIntoView.
    Element.prototype.scrollIntoView = vi.fn();
    // @ts-expect-error test double
    globalThis.WebSocket = FakeWebSocket;
    useAuthStore.setState({ accessToken: 'tok', refreshToken: null, user: null });
    await i18n.changeLanguage('es');
  });
  afterEach(async () => {
    globalThis.WebSocket = realWS;
    await i18n.changeLanguage('en');
  });

  it('shows Spanish sentences built from kind + payload; engine English only under details', async () => {
    mount();
    act(() => {
      const ws = FakeWebSocket.instances[0]!;
      ws.send(ev('model.compare.started', { n_candidates: 12 }, 'Comparing 12 models (sort by Accuracy)', 1));
      ws.send(
        ev(
          'model.compared',
          { model_id: 'rf', rank_index: 2, n_candidates: 12, status: 'succeeded' },
          '✓ rf (3/12) — Accuracy 0.9100',
          2,
        ),
      );
      ws.send(
        ev(
          'model.compared',
          { model_id: 'lr', rank_index: 3, n_candidates: 12, status: 'failed', error: 'ValueError: boom' },
          '✗ lr failed (4/12): ValueError',
          3,
        ),
      );
      ws.send(ev('some.future.kind', {}, 'Raw engine text', 4));
    });
    expect(await screen.findByText('Comparando 12 modelos')).toBeInTheDocument();
    expect(await screen.findByText('Random Forest entrenado (3/12)')).toBeInTheDocument();
    expect(await screen.findByText('Logistic Regression falló (4/12)')).toBeInTheDocument();
    // Unknown kind: the raw message is all there is.
    expect(screen.getByText('Raw engine text')).toBeInTheDocument();
    // The failure's Python text lives in the collapsed technical details.
    const row = screen.getByText('Logistic Regression falló (4/12)').closest('li')!;
    expect(within(row).getByText('Detalles técnicos')).toBeInTheDocument();
    expect(within(row).getByText(/ValueError: boom/)).toBeInTheDocument();
    // The engine's English text is only inside the collapsed details of its row.
    const compareRow = screen.getByText('Comparando 12 modelos').closest('li')!;
    expect(within(compareRow).getByText('Comparing 12 models (sort by Accuracy)').closest('details')).not.toBeNull();
  });

  it('filters by text and keeps aria-live off the event list', async () => {
    const user = userEvent.setup();
    mount();
    act(() => {
      const ws = FakeWebSocket.instances[0]!;
      ws.send(ev('model.created', { model_id: 'rf' }, 'Trained rf', 1));
      ws.send(ev('model.created', { model_id: 'lr' }, 'Trained lr', 2));
    });
    await screen.findByText('Random Forest entrenado');
    await user.type(screen.getByRole('searchbox', { name: 'Filtrar eventos' }), 'logistic');
    expect(screen.queryByText('Random Forest entrenado')).toBeNull();
    expect(screen.getByText('Logistic Regression entrenado')).toBeInTheDocument();
    await user.clear(screen.getByRole('searchbox'));
    await user.type(screen.getByRole('searchbox'), 'zzz');
    expect(screen.getByText('Ningún evento coincide con tu búsqueda.')).toBeInTheDocument();

    const list = screen.getByRole('list');
    expect(list).not.toHaveAttribute('aria-live');
    expect(screen.getByRole('status')).toHaveTextContent(/Registro de eventos/);
  });

  it('says so when it drops events past the cap', async () => {
    mount();
    act(() => {
      const ws = FakeWebSocket.instances[0]!;
      for (let i = 0; i < 1003; i++) ws.send(ev('model.saved', {}, `saved ${i}`, i));
    });
    expect(
      await screen.findByText(/Mostrando los últimos 1[.,]?000 eventos; se descartaron 3 anteriores\./, undefined, {
        timeout: 20000,
      }),
    ).toBeInTheDocument();
  }, 40000);
});

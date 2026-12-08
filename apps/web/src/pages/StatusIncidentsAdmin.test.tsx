import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { StatusIncident } from '@/api/types';
import { StatusIncidentsPanel } from './StatusIncidentsAdmin';

const list = vi.fn();
const create = vi.fn();
const update = vi.fn();
vi.mock('@/api/endpoints', () => ({
  statusAdminApi: {
    list: () => list(),
    create: (b: unknown) => create(b),
    update: (id: string, b: unknown) => update(id, b),
  },
}));

const open: StatusIncident = {
  id: 'i1',
  title: { en: 'Slow predictions', es: 'Predicciones lentas' },
  impact: 'minor',
  status: 'investigating',
  components: ['predictions'],
  created_at: '2026-12-07T08:00:00Z',
  resolved_at: null,
  updates: [],
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <StatusIncidentsPanel />
    </QueryClientProvider>,
  );
}

describe('StatusIncidentsPanel', () => {
  it('needs both languages before publishing, then posts the incident', async () => {
    list.mockResolvedValue([]);
    create.mockResolvedValue(open);
    const user = userEvent.setup();
    mount();
    const publish = await screen.findByRole('button', { name: 'Publish' });
    expect(publish).toBeDisabled();
    await user.type(screen.getByLabelText('Title (English)'), 'Slow predictions');
    await user.type(screen.getByLabelText('Title (Spanish)'), 'Predicciones lentas');
    await user.type(screen.getByLabelText('Message (English)'), 'Looking into it');
    expect(publish).toBeDisabled();
    await user.type(screen.getByLabelText('Message (Spanish)'), 'Investigando');
    await user.click(screen.getByLabelText('Predictions'));
    await user.click(publish);
    expect(create).toHaveBeenCalledWith({
      title_en: 'Slow predictions',
      title_es: 'Predicciones lentas',
      message_en: 'Looking into it',
      message_es: 'Investigando',
      impact: 'minor',
      components: ['predictions'],
    });
  });

  it('resolves an open incident with a message in both languages', async () => {
    list.mockResolvedValue([open]);
    update.mockResolvedValue({ ...open, status: 'resolved' });
    const user = userEvent.setup();
    mount();
    expect(await screen.findByText('Slow predictions')).toBeInTheDocument();
    const en = screen.getAllByPlaceholderText('Message (English)');
    await user.type(en[en.length - 1], 'Fixed.');
    const es = screen.getAllByPlaceholderText('Message (Spanish)');
    await user.type(es[es.length - 1], 'Arreglado.');
    await user.click(screen.getByRole('button', { name: 'Post update' }));
    expect(update).toHaveBeenCalledWith('i1', {
      status: 'identified',
      message_en: 'Fixed.',
      message_es: 'Arreglado.',
    });
  });
});

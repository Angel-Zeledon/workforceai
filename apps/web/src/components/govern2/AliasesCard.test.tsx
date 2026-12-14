import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { RegisteredModelVersion } from '@/api/types';
import { AliasesCard } from './AliasesCard';

const list = vi.fn();
const set = vi.fn();
const remove = vi.fn();
vi.mock('@/api/govern2', () => ({
  govern2Api: {
    aliases: {
      list: (...a: unknown[]) => list(...a),
      set: (...a: unknown[]) => set(...a),
      remove: (...a: unknown[]) => remove(...a),
    },
  },
}));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string, o?: Record<string, unknown>) => (o?.alias ? `${k}:${o.alias}` : k) }),
}));

const versions = [
  { id: 'v1', version: 1 },
  { id: 'v2', version: 2 },
] as RegisteredModelVersion[];

function renderCard(canWrite: boolean) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AliasesCard modelId="m1" versions={versions} canWrite={canWrite} />
    </QueryClientProvider>,
  );
}

describe('AliasesCard', () => {
  it('lists aliases and removes one', async () => {
    list.mockResolvedValue([{ alias: 'champion', version_id: 'v2', version: 2 }]);
    remove.mockResolvedValue([]);
    renderCard(true);
    expect(await screen.findByText('@champion')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'govern2.aliases.removeAria:champion' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('m1', 'champion'));
  });

  it('refuses a reserved alias without calling the API', async () => {
    list.mockResolvedValue([]);
    renderCard(true);
    await userEvent.type(await screen.findByLabelText('govern2.aliases.aliasLabel'), 'latest');
    await userEvent.click(screen.getByRole('button', { name: 'govern2.aliases.set' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('govern2.aliases.problem.reserved');
    expect(set).not.toHaveBeenCalled();
  });

  it('is read-only without write access', async () => {
    list.mockResolvedValue([{ alias: 'champion', version_id: 'v1', version: 1 }]);
    renderCard(false);
    await screen.findByText('@champion');
    expect(screen.queryByRole('button', { name: /remove/i })).toBeNull();
    expect(screen.queryByLabelText('govern2.aliases.aliasLabel')).toBeNull();
  });
});

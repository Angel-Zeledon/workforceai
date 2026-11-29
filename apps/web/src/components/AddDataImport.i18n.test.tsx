/** No raw literal in the URL, sample and synthetic tabs; both catalogues have the same keys. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { AddDataDialog } from './AddDataDialog';
import { SourceOriginBadge } from './AddDataImport';
import { en, es } from '@/i18n/resources';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({ gallery: vi.fn(), dsList: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  dataImportApi: { gallery: m.gallery, fromUrl: vi.fn(), fromGallery: vi.fn(), synthetic: vi.fn() },
  dataSourcesApi: { list: m.dsList },
  datasetsApi: { list: vi.fn(), refresh: vi.fn() },
  pipelineSpecsApi: { create: vi.fn() },
  connectionsApi: {},
  secretsApi: {},
}));

const ALLOW = [
  'Customer churn (simulated)',
  'Who will leave?',
  'Generated in this product',
  'CC0-1.0',
  'churned',
  'orders',
  'orders (synthetic)',
];

function wrap({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  m.gallery.mockResolvedValue([
    {
      id: 'churn_sim',
      task: 'classification',
      target: 'churned',
      title: { en: 'Customer churn (simulated)', es: 'x' },
      description: { en: 'Who will leave?', es: 'x' },
      rows: 1500,
      columns: 6,
      origin: 'generated',
      source: 'Generated in this product',
      licence: 'CC0-1.0',
    },
  ]);
  m.dsList.mockResolvedValue([{ id: 'a', name: 'orders', kind: 'csv_upload', config: { rows: 100 } }]);
});

describe('Add data tabs are fully translated', () => {
  it('URL tab', async () => {
    renderPseudo(<AddDataDialog workspaceId="ws-1" open onClose={() => {}} initialTab="url" />, {
      wrapper: wrap,
    });
    await screen.findByText(pseudo('Fetch data'));
    expectNoRawLiterals();
  });

  it('Sample datasets tab, with the pipeline option', async () => {
    renderPseudo(
      <AddDataDialog workspaceId="ws-1" open onClose={() => {}} initialTab="samples" projectId="p-1" />,
      { wrapper: wrap },
    );
    await screen.findByText('Customer churn (simulated)');
    expectNoRawLiterals(document.body, { allow: ALLOW });
  });

  it('Synthetic copy tab', async () => {
    const user = userEvent.setup();
    renderPseudo(<AddDataDialog workspaceId="ws-1" open onClose={() => {}} initialTab="synthetic" />, {
      wrapper: wrap,
    });
    const pick = await screen.findByRole('combobox');
    await screen.findByRole('option', { name: 'orders' });
    await user.selectOptions(pick, 'a');
    expectNoRawLiterals(document.body, { allow: ALLOW });
  });

  it('badges', () => {
    renderPseudo(
      <>
        <SourceOriginBadge config={{ source: 'synthetic' }} />
        <SourceOriginBadge config={{ source: 'gallery' }} />
      </>,
    );
    expectNoRawLiterals();
  });
});

function keys(tree: unknown, prefix = ''): string[] {
  if (typeof tree === 'string') return [prefix];
  return Object.entries(tree as Record<string, unknown>).flatMap(([k, v]) =>
    keys(v, prefix ? `${prefix}.${k}` : k),
  );
}

describe('catalogues', () => {
  it('data, help and errors have the same keys in English and Spanish', () => {
    for (const ns of ['data', 'help', 'errors', 'studio'] as const) {
      const a = new Set(keys((en as Record<string, unknown>)[ns]));
      const b = new Set(keys((es as Record<string, unknown>)[ns]));
      expect([...a].filter((k) => !b.has(k)), `${ns}: missing in es`).toEqual([]);
      expect([...b].filter((k) => !a.has(k)), `${ns}: missing in en`).toEqual([]);
    }
  });

  it('every new error code reads as plain advice in both languages', () => {
    const codes = (l: unknown) => (l as { errors: { codes: Record<string, string> } }).errors.codes;
    for (const code of Object.keys(codes(en)).filter((c) => c.startsWith('url_'))) {
      expect(codes(en)[code].length).toBeGreaterThan(20);
      expect(codes(es)[code]).toBeTruthy();
      expect(codes(es)[code]).not.toBe(codes(en)[code]);
    }
  });
});

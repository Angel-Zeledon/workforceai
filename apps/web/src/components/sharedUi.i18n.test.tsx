/**
 * No-raw-literal coverage for the shared UI owned by the `common` namespace:
 * command palette, AI Advisor widget, back button and info icon.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { CommandPalette } from '@/components/CommandPalette';
import { AIAdvisorWidget } from '@/components/AIAdvisorWidget';
import { InfoIcon } from '@/components/InfoIcon';
import { i18n, setLanguage } from '@/i18n';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const mocks = vi.hoisted(() => ({
  getSettings: vi.fn(),
  listConsultations: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  projectsApi: { list: vi.fn().mockResolvedValue([]) },
  llmApi: {
    getSettings: mocks.getSettings,
    listConsultations: mocks.listConsultations,
  },
  membersApi: { list: vi.fn().mockResolvedValue([]) },
}));

const SETTINGS = { provider: 'anthropic', model_name: 'claude-x', has_api_key: true, enabled: true };
const CONSULTATIONS = [
  {
    id: 'c1',
    type: 'explain-run',
    latency_ms: 1234,
    created_at: '2026-11-12T10:00:00Z',
    response_json: { reasoning_summary: 'Gradient boosting won.' },
    error: null,
  },
  {
    id: 'c2',
    type: 'custom-advisor',
    latency_ms: null,
    created_at: '2026-11-12T11:00:00Z',
    response_json: null,
    error: 'Rate limited',
  },
];

function at(path: string, pattern = '*') {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={pattern} element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

const openPalette = () => fireEvent.keyDown(window, { key: 'k', ctrlKey: true });

beforeEach(() => {
  useAuthStore.setState({ user: { id: 'u1', is_superuser: true } as never });
  mocks.getSettings.mockResolvedValue(SETTINGS);
  mocks.listConsultations.mockResolvedValue(CONSULTATIONS);
});

afterEach(async () => {
  await act(() => i18n.changeLanguage('en'));
});

describe('no raw literals', () => {
  it('command palette without a workspace', () => {
    renderPseudo(<CommandPalette />, { wrapper: at('/') });
    act(() => openPalette());
    expect(screen.getByText(pseudo('Workspaces'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['⌘K'] });
  });

  it('command palette inside a workspace, and with no matches', async () => {
    renderPseudo(<CommandPalette wsId="w1" />, { wrapper: at('/') });
    act(() => openPalette());
    expect(screen.getAllByText(pseudo('Projects')).length).toBeGreaterThan(0);
    expectNoRawLiterals(document.body, { allow: ['⌘K'] });
    await userEvent.type(screen.getByRole('combobox'), 'zzzzqqq');
    expect(screen.getByText(pseudo('No matches.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['⌘K'] });
  });

  it('AI Advisor outside a workspace', async () => {
    renderPseudo(<AIAdvisorWidget />, { wrapper: at('/') });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Toggle AI Advisor') }));
    expect(
      screen.getByText(pseudo('Open a workspace to use the AI Advisor — recent insights are scoped per workspace.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('AI Advisor with a provider and recent consultations', async () => {
    renderPseudo(<AIAdvisorWidget />, { wrapper: at('/workspaces/w1', '/workspaces/:wsId') });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Toggle AI Advisor') }));
    await screen.findByText(pseudo('Run explainer'));
    expectNoRawLiterals(document.body, {
      allow: [
        '· claude-x',
        'Gradient boosting won.',
        'Rate limited',
        'custom-advisor',
        /\d+ms/,
        /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M/,
      ],
    });
  });

  it('AI Advisor with a provider and no consultations', async () => {
    mocks.listConsultations.mockResolvedValue([]);
    mocks.getSettings.mockResolvedValue({ ...SETTINGS, has_api_key: false });
    renderPseudo(<AIAdvisorWidget />, { wrapper: at('/workspaces/w1', '/workspaces/:wsId') });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Toggle AI Advisor') }));
    await screen.findByRole('link', { name: 'a new experiment' });
    expectNoRawLiterals(document.body, { allow: ['· claude-x'] });
  });

  it('AI Advisor without a provider', async () => {
    mocks.getSettings.mockResolvedValue(null);
    renderPseudo(<AIAdvisorWidget />, { wrapper: at('/workspaces/w1', '/workspaces/:wsId') });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Toggle AI Advisor') }));
    await screen.findByText(pseudo('Connect a provider'));
    expectNoRawLiterals();
  });

  it('info icon defaults', () => {
    renderPseudo(
      <>
        <InfoIcon>{pseudo('help')}</InfoIcon>
      </>,
      { wrapper: at('/') },
    );
    expect(screen.getByRole('button', { name: pseudo('More info') })).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the AI Advisor panel and the command palette switch language', async () => {
    await act(() => setLanguage('es'));
    render(
      <>
        <AIAdvisorWidget />
        <CommandPalette wsId="w1" />
      </>,
      { wrapper: at('/workspaces/w1', '/workspaces/:wsId') },
    );
    await userEvent.click(screen.getByRole('button', { name: 'Mostrar u ocultar el Asesor de IA' }));
    expect(screen.getByRole('heading', { name: 'Asesor de IA' })).toBeInTheDocument();
    expect(await screen.findByText('Explicador de ejecuciones')).toBeInTheDocument();
    act(() => openPalette());
    expect(screen.getByText('Salud')).toBeInTheDocument();
    expect(screen.getByRole('combobox')).toHaveAttribute('placeholder', 'Ir a…  (prueba “deriva” o “comparar”)');
  });
});

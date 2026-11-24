import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LlmPanel } from './LlmPanel';
import { snippets } from './snippets';

const configMock = vi.fn();
const access = { isAdmin: true, canWrite: true };

vi.mock('@/api/llmEndpoints', () => ({
  llmApi: {
    config: () => configMock(),
    providers: () =>
      Promise.resolve([
        {
          id: 'p1',
          workspace_id: 'w1',
          name: 'Team OpenAI',
          kind: 'openai',
          protocol: 'openai',
          base_url: 'https://api.openai.com/v1',
          has_api_key: true,
          enabled: true,
          local: false,
          created_at: '2026-11-01T00:00:00Z',
        },
      ]),
    endpoints: () =>
      Promise.resolve([
        {
          id: 'e1',
          workspace_id: 'w1',
          name: 'support-bot',
          primary_provider_id: 'p1',
          primary_provider_name: 'Team OpenAI',
          primary_model: 'gpt-4o-mini',
          fallback_provider_id: null,
          fallback_provider_name: null,
          fallback_model: null,
          monthly_budget_usd: 10,
          max_output_tokens: 1024,
          rate_limit_per_min: null,
          enabled: true,
          spent_usd: 2.5,
          reserved_usd: 0,
          budget_used_pct: 25,
          created_at: '2026-11-01T00:00:00Z',
        },
      ]),
    prices: () => Promise.resolve([]),
  },
  streamChat: vi.fn(),
}));

vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => access,
}));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

const enabled = {
  enabled: true,
  allow_private: false,
  plan_caps: null,
  max_output_tokens: 32000,
  presets: [],
};

describe('<LlmPanel>', () => {
  beforeEach(() => {
    configMock.mockReset();
    access.isAdmin = true;
    access.canWrite = true;
  });

  it('says so when the server has the feature switched off', async () => {
    configMock.mockResolvedValue({ ...enabled, enabled: false });
    render(wrap(<LlmPanel wsId="w1" />));
    expect(await screen.findByText(/LLM endpoints are not enabled/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /new endpoint/i })).not.toBeInTheDocument();
  });

  it('lists providers and endpoints, with the add buttons for an admin', async () => {
    configMock.mockResolvedValue(enabled);
    render(wrap(<LlmPanel wsId="w1" />));
    expect(await screen.findByText('support-bot')).toBeInTheDocument();
    expect(screen.getByText('Team OpenAI')).toBeInTheDocument();
    expect(screen.getByText('https://api.openai.com/v1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /add provider/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /new endpoint/i })).toBeEnabled();
  });

  it('is read-only for a viewer: no add buttons and a hint instead', async () => {
    access.isAdmin = false;
    access.canWrite = false;
    configMock.mockResolvedValue(enabled);
    render(wrap(<LlmPanel wsId="w1" />));
    expect(await screen.findByText('support-bot')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /add provider/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /new endpoint/i })).not.toBeInTheDocument();
    expect(screen.getByText(/only workspace admins can add or change providers/i)).toBeInTheDocument();
    expect(screen.getByText(/you can look but not change endpoints/i)).toBeInTheDocument();
  });
});

describe('snippets', () => {
  it('point at the gateway with the endpoint name as the model', () => {
    const s = snippets('https://mlflow.example', 'support-bot', 'w1');
    expect(s.base).toBe('https://mlflow.example/llm/v1');
    for (const code of [s.curl, s.python, s.js]) {
      expect(code).toContain('https://mlflow.example/llm/v1/chat/completions');
      expect(code).toContain('"model": "support-bot"');
      expect(code).not.toMatch(/sk-|pck_/);
    }
  });
});

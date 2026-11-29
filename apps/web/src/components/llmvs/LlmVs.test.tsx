import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { LlmVsComparison, LlmVsPreview } from '@/api/llmVs';
import { LlmCandidatesPanel } from './LlmCandidatesPanel';
import { LlmVsPanel } from './LlmVsPanel';
import { callSnippet, userMessage } from './helpers';

const previewMock = vi.fn();
const comparisonMock = vi.fn();

vi.mock('@/api/llmVs', () => ({
  llmVsApi: {
    preview: (...a: unknown[]) => previewMock(...a),
    comparison: (...a: unknown[]) => comparisonMock(...a),
    cancel: vi.fn(),
  },
}));

const template = {
  version: 1,
  system: 'You are a text classifier.',
  user: 'Labels:\n- <label 1>\n- <label 2>\n\nClassify this text:\n<text>\n<the text to classify>\n</text>',
  zero_shot_user:
    'Labels:\n- <label 1>\n- <label 2>\n\nClassify this text:\n<text>\n<the text to classify>\n</text>',
};

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

function preview(over: Partial<LlmVsPreview> = {}): LlmVsPreview {
  return {
    available: true,
    reason: null,
    text_columns: ['body'],
    text_column: 'body',
    labels: ['negative', 'positive'],
    holdout_rows: 60,
    sample_rows: 50,
    template,
    default_rows: 200,
    max_rows: 1000,
    max_shots: 20,
    endpoints: [
      {
        alias: 'support',
        model: 'gpt-4o-mini',
        price_known: true,
        input_per_mtok: 0.15,
        output_per_mtok: 0.6,
        local: false,
        budget_remaining_usd: null,
      },
    ],
    estimates: [],
    total_cost_usd: null,
    ...over,
  };
}

beforeEach(() => {
  previewMock.mockReset();
  comparisonMock.mockReset();
});

describe('LlmCandidatesPanel', () => {
  const base = {
    specId: 's1',
    dataSourceId: 'd1',
    confirmedUsd: null,
    onConfirm: vi.fn(),
    onChange: vi.fn(),
  };

  it('says why it is hidden when the data has no text column', async () => {
    previewMock.mockResolvedValue(preview({ available: false, reason: 'no_text_column' }));
    render(wrap(<LlmCandidatesPanel {...base} llm={undefined} />));
    expect(await screen.findByText(/need a free-text column/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /add llm candidate/i })).toBeNull();
  });

  it.each(['flag_off', 'demo', 'no_endpoint'] as const)('renders nothing when %s', async (reason) => {
    previewMock.mockResolvedValue(preview({ available: false, reason }));
    const { container } = render(wrap(<LlmCandidatesPanel {...base} llm={undefined} />));
    await waitFor(() => expect(previewMock).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });

  it('adds a candidate and shows the fixed template read-only', async () => {
    previewMock.mockResolvedValue(preview());
    const onChange = vi.fn();
    render(wrap(<LlmCandidatesPanel {...base} onChange={onChange} llm={undefined} />));
    fireEvent.click(await screen.findByRole('button', { name: /add llm candidate/i }));
    expect(onChange).toHaveBeenCalledWith({
      text_column: 'body',
      max_rows: 200,
      candidates: [{ alias: 'support', mode: 'zero_shot' }],
    });
    expect(screen.getByText('You are a text classifier.')).toBeTruthy();
  });

  it('asks the user to confirm the estimated cost', async () => {
    previewMock.mockResolvedValue(
      preview({
        total_cost_usd: 0.0123,
        estimates: [
          {
            alias: 'support',
            mode: 'zero_shot',
            k: 0,
            rows: 50,
            tokens_in: 9000,
            tokens_out: 600,
            price_known: true,
            cost_usd: 0.0123,
            fits_budget: true,
            budget_remaining_usd: null,
            local: false,
          },
        ],
      }),
    );
    const onConfirm = vi.fn();
    render(
      wrap(
        <LlmCandidatesPanel
          {...base}
          onConfirm={onConfirm}
          llm={{ text_column: 'body', max_rows: 50, candidates: [{ alias: 'support', mode: 'zero_shot' }] }}
        />,
      ),
    );
    expect(await screen.findByText(/About 0.012 USD for 50 rows/)).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', { name: /I confirm this run will spend about 0.012 USD/ }));
    expect(onConfirm).toHaveBeenLastCalledWith(0.0123);
  });

  it('warns about a model without a price', async () => {
    previewMock.mockResolvedValue(
      preview({
        estimates: [
          {
            alias: 'support',
            mode: 'zero_shot',
            k: 0,
            rows: 50,
            tokens_in: 1,
            tokens_out: 1,
            price_known: false,
            cost_usd: null,
            fits_budget: true,
            budget_remaining_usd: null,
            local: false,
          },
        ],
      }),
    );
    render(
      wrap(
        <LlmCandidatesPanel
          {...base}
          llm={{ candidates: [{ alias: 'support', mode: 'zero_shot' }] }}
        />,
      ),
    );
    expect(await screen.findByText(/no price/i)).toBeTruthy();
  });
});

const comparison: LlmVsComparison = {
  has_candidates: true,
  status: 'done',
  classic_status: 'done',
  text_column: 'body',
  max_rows: 40,
  template,
  rows: [
    {
      kind: 'classic',
      id: 't1',
      rank: 1,
      name: 'Logistic Regression',
      model: 'lr',
      status: 'scored',
      error_code: null,
      accuracy: 0.9,
      f1_macro: 0.89,
      f1_weighted: 0.9,
      latency_ms: 1.4,
      latency_p95_ms: 2,
      cost_per_1k_usd: 0,
      cost_kind: 'self_hosted',
      deployable: true,
    },
    {
      kind: 'llm',
      id: 'c1',
      rank: 2,
      name: 'support',
      model: 'gpt-4o-mini',
      status: 'partial',
      error_code: 'llm_budget_exceeded',
      accuracy: 0.8,
      f1_macro: 0.79,
      f1_weighted: 0.8,
      latency_ms: 850,
      latency_p95_ms: 1200,
      cost_per_1k_usd: 0.00123,
      cost_kind: 'usage',
      deployable: false,
      mode: 'few_shot',
      k: 4,
      rows_planned: 40,
      rows_done: 30,
      invalid: 3,
      failed: 1,
      timeouts: 2,
      not_run: 10,
      stopped_by_budget: true,
      labels: ['negative', 'positive'],
    },
  ],
};

describe('LlmVsPanel', () => {
  it('ranks classic and LLM models together with latency and cost', async () => {
    comparisonMock.mockResolvedValue(comparison);
    render(wrap(<LlmVsPanel runId="r1" />));
    expect(await screen.findByText('Logistic Regression')).toBeTruthy();
    expect(screen.getByText('Runs on your server')).toBeTruthy();
    expect(screen.getByText('0.00123 USD')).toBeTruthy();
    expect(screen.getByText('1.4 ms')).toBeTruthy();
    expect(screen.getByText('850 ms')).toBeTruthy();
    expect(screen.getByText('90.0%')).toBeTruthy();
  });

  it('counts what went wrong instead of hiding it', async () => {
    comparisonMock.mockResolvedValue(comparison);
    render(wrap(<LlmVsPanel runId="r1" />));
    expect(await screen.findByText(/3 invalid answers/)).toBeTruthy();
    expect(screen.getByText(/1 calls failed/)).toBeTruthy();
    expect(screen.getByText(/2 calls timed out/)).toBeTruthy();
    expect(screen.getByText(/10 rows were not run/)).toBeTruthy();
  });

  it('says an LLM cannot be deployed as a file and shows how to call it', async () => {
    comparisonMock.mockResolvedValue(comparison);
    render(wrap(<LlmVsPanel runId="r1" />));
    expect(await screen.findByText(/cannot be deployed as a model file/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /how to call it/i }));
    expect(screen.getAllByText(/"model": "support"/).length).toBeGreaterThan(0);
  });

  it('renders nothing for a run without LLM candidates', async () => {
    comparisonMock.mockResolvedValue({ ...comparison, has_candidates: false, rows: [] });
    const { container } = render(wrap(<LlmVsPanel runId="r1" />));
    await waitFor(() => expect(comparisonMock).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });
});

describe('call snippet', () => {
  it('fills the labels into the zero-shot prompt', () => {
    const user = userMessage(template.zero_shot_user, ['a', 'b', 'c']);
    expect(user).toContain('- a\n- b\n- c');
    expect(user).toContain('$TEXT');
  });

  it('builds a curl call to the alias with temperature 0', () => {
    const { curl, python } = callSnippet(
      'https://x.test',
      'support',
      template.system,
      template.zero_shot_user,
      ['neg', 'pos'],
    );
    expect(curl).toContain('https://x.test/llm/v1/chat/completions');
    expect(curl).toContain('"model": "support"');
    expect(curl).toContain('"temperature": 0');
    expect(python).toContain('"model": "support"');
  });
});

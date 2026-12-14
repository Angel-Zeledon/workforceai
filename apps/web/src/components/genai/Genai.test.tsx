import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PromptDetail, PromptDiff, TraceDetail, TraceSpan, TraceSummary } from '@/api/genai';
import { traceQueryString } from '@/api/genai';
import { PromptsPanel } from './PromptsPanel';
import { PromptDiffView } from './PromptDiffView';
import { TracesPanel } from './TracesPanel';
import { TraceDetailView } from './TraceDetailView';
import { buildSpanTree, detectVariables, parseSettings } from './helpers';

const api = vi.hoisted(() => ({
  config: vi.fn(),
  prompts: vi.fn(),
  createPrompt: vi.fn(),
  prompt: vi.fn(),
  version: vi.fn(),
  lineage: vi.fn(),
  diff: vi.fn(),
  render: vi.fn(),
  setAlias: vi.fn(),
  deleteAlias: vi.fn(),
  deletePrompt: vi.fn(),
  createVersion: vi.fn(),
  traces: vi.fn(),
  stats: vi.fn(),
  trace: vi.fn(),
  deleteTrace: vi.fn(),
  addFeedback: vi.fn(),
  deleteFeedback: vi.fn(),
  toEvalSet: vi.fn(),
  startJudge: vi.fn(),
  judgeJobs: vi.fn(),
  judgeJob: vi.fn(),
  cancelJudge: vi.fn(),
}));

vi.mock('@/api/genai', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/genai')>();
  return { ...actual, genaiApi: api };
});
vi.mock('@/api/llmEndpoints', () => ({ llmApi: { endpoints: () => Promise.resolve([]) } }));
vi.mock('@/api/llmEval', () => ({ evalApi: { sets: () => Promise.resolve([]) } }));

const NOW = '2026-12-08T10:00:00Z';

const detail: PromptDetail = {
  id: 'p1',
  workspace_id: 'w1',
  name: 'support-reply',
  description: 'Answers support tickets',
  tags: {},
  latest_version: 3,
  aliases: { production: 3 },
  created_at: NOW,
  updated_at: NOW,
  versions: [
    { version: 3, kind: 'text', commit_message: 'friendlier', variables: ['customer'], aliases: ['production'], created_at: NOW, created_by_name: 'Ana' },
    { version: 2, kind: 'text', commit_message: null, variables: ['customer'], aliases: [], created_at: NOW, created_by_name: 'Ana' },
  ],
  latest: null,
};

function wrap(ui: ReactNode, entry = '/workspaces/w1/models') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[entry]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.prompts.mockResolvedValue([{ ...detail, versions: undefined, latest: undefined }]);
  api.prompt.mockResolvedValue(detail);
  api.version.mockResolvedValue({
    id: 'v3', prompt_id: 'p1', prompt_name: 'support-reply', version: 3, uri: 'support-reply@3', kind: 'text',
    template: 'Hello {{customer}}', messages: null, variables: ['customer'], model_settings: null,
    commit_message: 'friendlier', aliases: ['production'], is_latest: true, created_at: NOW, created_by: 'u1', created_by_name: 'Ana',
  });
  api.lineage.mockResolvedValue([]);
  api.createPrompt.mockResolvedValue({ ...detail, id: 'p2', name: 'faq-bot' });
  api.config.mockResolvedValue({
    enabled: true, otlp_path: '/api/v1/tracking/otlp/v1/traces', retention_days: 14, traces_today: 120,
    max_traces_per_day: 1000, platform_tracing: true, max_spans_per_trace: 1000, max_payload_chars: 16000,
    max_prompts: 200, max_versions: 500, max_template_chars: 20000, judge_max_traces: 50,
    judge_default_budget_usd: 1, judge_max_budget_usd: 20, llm_endpoints_enabled: true,
  });
  api.stats.mockResolvedValue([
    { day: '2026-12-08', traces: 120, errors: 3, p50_ms: 300, p95_ms: 1200, tokens_in: 10, tokens_out: 20, cost_usd: 0.42, thumbs_up: 2, thumbs_down: 1 },
  ]);
  api.judgeJobs.mockResolvedValue([]);
});

describe('helpers', () => {
  it('finds variables once, in order, and validates model settings', () => {
    expect(detectVariables(['Hi {{ name }}, about {{order.id}}', 'Bye {{name}}'])).toEqual(['name', 'order.id']);
    expect(parseSettings('')).toEqual({ ok: true, value: null });
    expect(parseSettings('{"temperature": 0.2}')).toEqual({ ok: true, value: { temperature: 0.2 } });
    expect(parseSettings('[1]').ok).toBe(false);
    expect(parseSettings('{oops').ok).toBe(false);
  });

  it('builds the trace filter query string, leaving blanks out', () => {
    expect(
      traceQueryString(
        { q: ' refund ', status: 'error', source: '', kind: 'llm', feedback: 'down', from: '2026-12-01', to: '', min_ms: '250' },
        { format: 'csv' },
      ),
    ).toBe('q=refund&status=error&kind=llm&feedback=down&from=2026-12-01&min_ms=250&format=csv');
    expect(traceQueryString({ q: '  ', min_ms: 'abc' })).toBe('');
  });
});

describe('<PromptsPanel>', () => {
  it('lists prompts with their aliases; viewers get no create button', async () => {
    render(wrap(<PromptsPanel wsId="w1" canWrite={false} />));
    expect(await screen.findByText('support-reply')).toBeInTheDocument();
    expect(screen.getByText('production: v3')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /new prompt/i })).not.toBeInTheDocument();
  });

  it('creates a prompt with the right body', async () => {
    const user = userEvent.setup();
    render(wrap(<PromptsPanel wsId="w1" canWrite />));
    await screen.findByText('support-reply');
    await user.click(screen.getByRole('button', { name: /new prompt/i }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByRole('textbox', { name: /^name/i }), 'faq-bot');
    await user.click(within(dialog).getByRole('textbox', { name: /^template/i }));
    await user.paste('Hello {{customer}}');
    await user.type(within(dialog).getByRole('textbox', { name: /what changed/i }), 'first');
    expect(within(dialog).getByText('{{customer}}')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: /create prompt/i }));
    await waitFor(() =>
      expect(api.createPrompt).toHaveBeenCalledWith('w1', {
        name: 'faq-bot',
        kind: 'text',
        template: 'Hello {{customer}}',
        commit_message: 'first',
      }),
    );
  });

  it('refuses model settings that are not a JSON object', async () => {
    const user = userEvent.setup();
    render(wrap(<PromptsPanel wsId="w1" canWrite />));
    await user.click(await screen.findByRole('button', { name: /new prompt/i }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('textbox', { name: /model settings/i }));
    await user.paste('[1, 2]');
    expect(within(dialog).getByText(/must be a json object/i)).toBeInTheDocument();
  });
});

describe('<PromptDiffView>', () => {
  it('colours added and removed lines and lists variable and setting changes', () => {
    const diff: PromptDiff = {
      from: 1,
      to: 2,
      kind_changed: false,
      lines: [
        { op: 'equal', text: 'You are a support agent.' },
        { op: 'remove', text: 'Be brief.' },
        { op: 'add', text: 'Be brief and kind, {{tone}}.' },
      ],
      added: 1,
      removed: 1,
      variables_added: ['tone'],
      variables_removed: [],
      model_settings_changes: [{ key: 'temperature', before: 0.7, after: 0.2 }],
      commit_message: null,
    };
    render(<PromptDiffView diff={diff} />);
    const added = screen.getByText('Be brief and kind, {{tone}}.').closest('[data-op]');
    const removed = screen.getByText('Be brief.').closest('[data-op]');
    const same = screen.getByText('You are a support agent.').closest('[data-op]');
    expect(added).toHaveAttribute('data-op', 'add');
    expect(added?.className).toMatch(/bg-success-50/);
    expect(removed).toHaveAttribute('data-op', 'remove');
    expect(removed?.className).toMatch(/bg-danger-50/);
    expect(same?.className).not.toMatch(/bg-(success|danger)/);
    expect(screen.getByText('+{{tone}}')).toBeInTheDocument();
    expect(screen.getByText('temperature')).toBeInTheDocument();
    expect(screen.getByText(/1 lines added, 1 removed/)).toBeInTheDocument();
  });
});

const row = (over: Partial<TraceSummary> = {}): TraceSummary => ({
  id: 't1', trace_id: 'a'.repeat(32), workspace_id: 'w1', name: 'answer-question', source: 'otlp', service: 'helpdesk',
  status: 'ok', started_at: NOW, ended_at: NOW, duration_ms: 1500, span_count: 3, error_count: 0,
  tokens_in: 1200, tokens_out: 300, cost_usd: 0.0021, input_preview: 'Where is my order?', output_preview: 'It ships today.',
  session_id: null, user_label: null, tags: {}, thumbs_up: 1, thumbs_down: 0, judge_score: 0.8, expires_at: null,
  ...over,
});

describe('<TracesPanel>', () => {
  it('shows rows and the caps, and sends the filters to the list call', async () => {
    api.traces.mockResolvedValue({ items: [row(), row({ id: 't2', name: 'summarize', status: 'error', judge_score: null, tokens_in: 10, tokens_out: 5 })], total: 2, offset: 0, limit: 50 });
    const user = userEvent.setup();
    render(wrap(<TracesPanel wsId="w1" canWrite isAdmin={false} />));
    expect(await screen.findByText('answer-question')).toBeInTheDocument();
    expect(screen.getByText('summarize')).toBeInTheDocument();
    expect(screen.getByText('1,200 in / 300 out')).toBeInTheDocument();
    expect(await screen.findByText('120 of 1,000')).toBeInTheDocument();
    expect(api.traces).toHaveBeenCalledWith('w1', expect.objectContaining({ status: '' }), 0, 50);

    await user.selectOptions(screen.getByRole('combobox', { name: /^status/i }), 'error');
    await user.type(screen.getByRole('searchbox', { name: /^search/i }), 'refund');
    await waitFor(() =>
      expect(api.traces).toHaveBeenLastCalledWith('w1', expect.objectContaining({ status: 'error', q: 'refund' }), 0, 50),
    );

    await user.click(screen.getByRole('checkbox', { name: /select trace answer-question/i }));
    expect(screen.getByText('1 trace selected')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /score with judge/i })).toBeInTheDocument();
  });

  it('hides selection and bulk actions from viewers', async () => {
    api.traces.mockResolvedValue({ items: [row()], total: 1, offset: 0, limit: 50 });
    render(wrap(<TracesPanel wsId="w1" canWrite={false} isAdmin={false} />));
    await screen.findByText('answer-question');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download csv/i })).toBeInTheDocument();
  });
});

const span = (id: string, parent: string | null, offset: number, over: Partial<TraceSpan> = {}): TraceSpan => ({
  span_id: id, parent_span_id: parent, name: `step-${id}`, kind: 'chain', status: 'ok', status_message: null,
  offset_ms: offset, duration_ms: 10, model: null, tokens_in: 0, tokens_out: 0, cost_usd: 0,
  input: null, output: null, attributes: {}, events: [], prompt: null, ...over,
});

describe('trace tree', () => {
  const spans = [
    span('b', 'a', 5),
    span('d', 'c', 3),
    span('e', 'missing', 1),
    span('a', null, 0),
    span('c', 'a', 2, { kind: 'llm', model: 'gpt-x', input: '{"q":"hi"}', prompt: { prompt_id: 'p1', name: 'support-reply', version: 3 } }),
  ];

  it('orders spans depth first by start time, orphans as roots', () => {
    expect(buildSpanTree(spans).map((n) => `${n.span.span_id}${n.depth}`)).toEqual(['a0', 'c1', 'd2', 'b1', 'e0']);
  });

  it('renders the steps in tree order and shows the chosen step', async () => {
    const trace: TraceDetail = { ...row(), spans, feedback: [] };
    api.trace.mockResolvedValue(trace);
    const user = userEvent.setup();
    render(wrap(<TraceDetailView traceId="t1" canWrite={false} isAdmin={false} onBack={() => undefined} />));
    await screen.findAllByRole('button', { name: /show step/i });
    const order = screen.getAllByRole('button', { name: /show step/i }).map((b) => b.getAttribute('aria-label'));
    expect(order).toEqual(['Show step step-a', 'Show step step-c', 'Show step step-d', 'Show step step-b', 'Show step step-e']);
    await user.click(screen.getByRole('button', { name: 'Show step step-c' }));
    expect(screen.getByText('gpt-x')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open prompt support-reply@3/i })).toBeInTheDocument();
    expect(screen.getByText(/"q": "hi"/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save feedback/i })).not.toBeInTheDocument();
  });
});

describe('restricted traces and online verdicts', () => {
  it('shows a lock on a trace limited to a project, in the detail and in the list', async () => {
    api.trace.mockResolvedValue({ ...row({ project_id: 'p1' }), spans: [], feedback: [] } satisfies TraceDetail);
    render(wrap(<TraceDetailView traceId="t1" canWrite={false} isAdmin={false} onBack={() => undefined} />));
    expect(await screen.findByText('Project only')).toBeInTheDocument();

    api.traces.mockResolvedValue({ items: [row({ project_id: 'p1' }), row({ id: 't2', name: 'open-one' })], total: 2, offset: 0, limit: 50 });
    render(wrap(<TracesPanel wsId="w1" canWrite={false} isAdmin={false} />));
    expect(await screen.findByText('open-one')).toBeInTheDocument();
    expect(screen.getAllByText('Project only')).toHaveLength(2);
  });

  it('marks a verdict written by an online rule', async () => {
    const base = { trace_id: 't1', span_id: null, thumb: null, label: null, comment: null, expected: null, reason: 'ok', judge_job_id: null, created_by: null, created_by_name: null, created_at: NOW };
    api.trace.mockResolvedValue({
      ...row(),
      spans: [],
      feedback: [
        { ...base, id: 'f1', source: 'judge', score: 0.9, judge_name: 'quality', online_rule_id: 'r1' },
        { ...base, id: 'f2', source: 'judge', score: 0.4, judge_name: 'manual', online_rule_id: null },
      ],
    } satisfies TraceDetail);
    render(wrap(<TraceDetailView traceId="t1" canWrite={false} isAdmin={false} onBack={() => undefined} />));
    await screen.findByText(/Judge quality/);
    expect(screen.getAllByText('Online')).toHaveLength(1);
  });
});

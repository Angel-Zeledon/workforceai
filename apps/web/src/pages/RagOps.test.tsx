import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/ragops', async (orig) => {
  const real = await orig<typeof import('@/api/ragops')>();
  const fns = [
    'summary', 'pipelines', 'pipeline', 'createPipeline', 'patchPipeline', 'deletePipeline', 'documents', 'addFile', 'addText',
    'addFromKnowledge', 'removeDocument', 'rebuild', 'query', 'ask', 'deploy', 'undeploy', 'evalSets', 'evalSet', 'createEvalSet',
    'putEvalSet', 'deleteEvalSet', 'evaluate', 'pipelineRuns', 'runs', 'run', 'cancelRun', 'guardrailList', 'guardrails',
    'putGuardrails', 'deleteGuardrails', 'tryGuardrails', 'guardrailEvents', 'rubrics', 'sessions', 'session', 'judgeSessions',
    'toolMetrics', 'traceToolCheck', 'simulate', 'playground', 'playgroundSeed',
  ];
  return { ...real, ragopsApi: Object.fromEntries(fns.map((f) => [f, vi.fn()])) };
});
vi.mock('@/api/llmEndpoints', () => ({ llmApi: { endpoints: vi.fn() } }));
vi.mock('@/api/genai', () => ({ genaiApi: { prompts: vi.fn() } }));
vi.mock('@/api/knowledge', () => ({ knowledgeApi: { documents: vi.fn() } }));

import { ragopsApi } from '@/api/ragops';
import { llmApi } from '@/api/llmEndpoints';
import { genaiApi } from '@/api/genai';
import { knowledgeApi } from '@/api/knowledge';
import { RagOps } from '@/pages/RagOps';

const cfg = {
  chunking: { strategy: 'paragraph', size: 900, overlap: 150 },
  embedding: { kind: 'hashing', endpoint: null, dim: null },
  index: { backend: 'auto' },
  retrieval: { mode: 'hybrid', top_k: 5, min_score: null },
  generation: { endpoint: 'chat', prompt: null, system: null, max_context_chars: 6000, max_tokens: 600 },
};
const summary = (over: Record<string, unknown> = {}) => ({
  enabled: true,
  llm_endpoints_enabled: true,
  caps: { pipelines: 3, documents_per_pipeline: 30, chunks_per_pipeline: 3000, eval_items: 50, sim_turns: 6, sim_scenarios: 5, judge_sessions: 25, active_runs: 2, judge_budget_usd: 5 },
  index_backends: { pgvector: false, pgvector_installed: false, postgres: false, hnswlib: true, exact: true, configured: 'auto' },
  embedding_kinds: { none: true, hashing: true, texts: false, endpoint: true },
  chunk_strategies: ['paragraph', 'sentence', 'fixed', 'markdown'],
  retrieval_modes: ['hybrid', 'dense', 'keyword'],
  defaults: cfg,
  judges: { answer: {}, session: {} },
  llm_available: true,
  can_write: true,
  ...over,
});
const pipe = (over: Record<string, unknown> = {}) => ({
  id: 'p1', workspace_id: 'ws-1', name: 'handbook', description: 'HR handbook', status: 'ready', config: cfg,
  index: { backend: 'exact', version: 1, built_at: null, embed_model: 'hashing', dim: 384, documents: 2, chunks: 14 },
  deployed: false, serve_name: null, created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z', ...over,
});
const eps = [
  { id: 'e1', name: 'chat', enabled: true },
  { id: 'e2', name: 'judge', enabled: true },
];

function setup(url = '/workspaces/ws-1/rag') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/rag" element={<RagOps />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('RagOps page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(ragopsApi.summary).mockResolvedValue(summary() as never);
    vi.mocked(ragopsApi.pipelines).mockResolvedValue([pipe()] as never);
    vi.mocked(ragopsApi.documents).mockResolvedValue([{ id: 'd1', name: 'leave.pdf', kind: 'pdf', source: 'upload', chars: 900, chunk_count: 7, created_at: '2026-12-01T10:00:00Z' }] as never);
    vi.mocked(ragopsApi.evalSets).mockResolvedValue([{ id: 's1', workspace_id: 'ws-1', name: 'faq', description: null, count: 4, created_at: '', updated_at: '' }] as never);
    vi.mocked(ragopsApi.pipelineRuns).mockResolvedValue([] as never);
    vi.mocked(llmApi.endpoints).mockResolvedValue(eps as never);
    vi.mocked(genaiApi.prompts).mockResolvedValue([] as never);
    vi.mocked(knowledgeApi.documents).mockResolvedValue([] as never);
  });

  it('shows a message when the feature is not available', async () => {
    vi.mocked(ragopsApi.summary).mockRejectedValue(new Error('nope'));
    setup();
    expect(await screen.findByText('RAG and agents are not available')).toBeInTheDocument();
  });

  describe('pipelines', () => {
    it('lists pipelines with their status and the evaluation caps', async () => {
      setup();
      expect(await screen.findByText('handbook')).toBeInTheDocument();
      expect(screen.getByText('Ready')).toBeInTheDocument();
      expect(screen.getByText('1 of 3 pipelines in this workspace.')).toBeInTheDocument();
    });

    it('creates a pipeline from the dialog with the chosen policies', async () => {
      vi.mocked(ragopsApi.pipelines).mockResolvedValue([] as never);
      vi.mocked(ragopsApi.createPipeline).mockResolvedValue(pipe({ id: 'p2', name: 'faq' }) as never);
      setup();
      await userEvent.click(await screen.findByRole('button', { name: 'New pipeline' }));
      await userEvent.type(screen.getByLabelText('Name'), 'faq');
      await userEvent.selectOptions(screen.getByLabelText('Strategy'), 'sentence');
      await userEvent.click(screen.getAllByRole('button', { name: 'New pipeline' }).at(-1)!);
      await waitFor(() => expect(ragopsApi.createPipeline).toHaveBeenCalled());
      const [ws, body] = vi.mocked(ragopsApi.createPipeline).mock.calls[0]!;
      expect(ws).toBe('ws-1');
      expect(body.name).toBe('faq');
      expect(body.config?.chunking?.strategy).toBe('sentence');
    });

    it('opens a stale pipeline with a rebuild banner and rebuilds it', async () => {
      vi.mocked(ragopsApi.pipelines).mockResolvedValue([pipe({ status: 'stale' })] as never);
      vi.mocked(ragopsApi.rebuild).mockResolvedValue(pipe() as never);
      setup();
      await userEvent.click(await screen.findByText('handbook'));
      expect(await screen.findByText(/policies changed since the index was built/)).toBeInTheDocument();
      expect(screen.getByText('leave.pdf')).toBeInTheDocument();
      await userEvent.click(screen.getAllByRole('button', { name: 'Rebuild index' })[0]!);
      await waitFor(() => expect(ragopsApi.rebuild).toHaveBeenCalledWith('p1'));
    });

    it('queries passages and shows the backend that served them', async () => {
      vi.mocked(ragopsApi.query).mockResolvedValue({
        passages: [{ chunk_id: 'c1', document: 'leave.pdf', page: 2, score: 0.4321, text: 'Twenty days of leave.' }],
        backend: 'exact', mode: 'hybrid', took_ms: 3,
      } as never);
      setup('/workspaces/ws-1/rag?pipeline=p1');
      await userEvent.click(await screen.findByRole('radio', { name: 'Try it' }));
      await userEvent.type(screen.getByLabelText('Question'), 'how many days');
      await userEvent.click(screen.getByRole('button', { name: 'Find passages' }));
      expect(await screen.findByText('Twenty days of leave.')).toBeInTheDocument();
      expect(screen.getByText('Served by exact (hybrid) in 3 ms.')).toBeInTheDocument();
    });

    it('asks and shows the advisory answer with its sources', async () => {
      vi.mocked(ragopsApi.ask).mockResolvedValue({
        answer: 'Twenty days [1].', sources: [{ n: 1, document: 'leave.pdf', page: 2, chunk_id: 'c1', score: 0.4, text: 'Twenty days of leave.', cited: true }],
        citations: [1], retrieval: { backend: 'exact', mode: 'hybrid', took_ms: 3 }, usage: { tokens_in: 100, tokens_out: 10, cost_usd: 0.001 }, latency_ms: 800, prompt: null, trace_id: null,
      } as never);
      setup('/workspaces/ws-1/rag?pipeline=p1');
      await userEvent.click(await screen.findByRole('radio', { name: 'Try it' }));
      await userEvent.type(screen.getByLabelText('Question'), 'days?');
      await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
      expect(await screen.findByText('Twenty days [1].')).toBeInTheDocument();
      expect(screen.getByText(/advisory text written by a model/)).toBeInTheDocument();
    });

    it('deploys and shows the gateway snippet', async () => {
      vi.mocked(ragopsApi.deploy).mockResolvedValue(pipe({ deployed: true, serve_name: 'docs' }) as never);
      setup('/workspaces/ws-1/rag?pipeline=p1');
      await userEvent.click(await screen.findByRole('radio', { name: 'Deploy' }));
      await userEvent.click(screen.getAllByRole('button', { name: 'Deploy' }).at(-1)!);
      await waitFor(() => expect(ragopsApi.deploy).toHaveBeenCalledWith('p1', 'handbook'));
    });

    it('runs an evaluation and prints the metrics', async () => {
      vi.mocked(ragopsApi.evaluate).mockResolvedValue({
        id: 'r1', kind: 'retrieval_eval', status: 'succeeded', config: { eval_set: 'faq' }, progress: { done: 4, failed: 0, total: 4 }, budget_usd: 0, spent_usd: 0, error_code: null,
        result: { k_values: [1, 3], metrics: { n: 4, mrr: 0.75, 'recall@1': 0.5 }, items: [] },
      } as never);
      setup('/workspaces/ws-1/rag?pipeline=p1');
      await userEvent.click(await screen.findByRole('radio', { name: 'Evaluate' }));
      await userEvent.click(await screen.findByRole('button', { name: 'Run evaluation' }));
      expect(await screen.findByText('0.750')).toBeInTheDocument();
      expect(ragopsApi.evaluate).toHaveBeenCalledWith('p1', expect.objectContaining({ eval_set_id: 's1', k_values: [1, 3, 5], judges: [] }));
    });

    it('hides write actions from viewers', async () => {
      vi.mocked(ragopsApi.summary).mockResolvedValue(summary({ can_write: false }) as never);
      setup();
      await screen.findByText('handbook');
      expect(screen.queryByRole('button', { name: 'New pipeline' })).toBeNull();
    });
  });

  describe('guardrails', () => {
    const gcfg = {
      input: { pii: { action: 'mask', kinds: ['email'] }, toxicity: { action: 'off', threshold: 0.6 }, jailbreak: { action: 'block', threshold: 0.6 } },
      output: { pii: { action: 'off', kinds: ['email'] }, toxicity: { action: 'off', threshold: 0.6 }, json_schema: { action: 'off', schema: null } },
      llm_judge: { endpoint: null, rules: ['jailbreak'], band: [0.25, 0.6] },
    };
    beforeEach(() => {
      vi.mocked(ragopsApi.guardrailList).mockResolvedValue([{ endpoint_id: 'e1', endpoint_name: 'chat', configured: true, enabled: true, active: true, updated_at: null }] as never);
      vi.mocked(ragopsApi.guardrails).mockResolvedValue({ endpoint_id: 'e1', endpoint_name: 'chat', configured: true, enabled: true, config: gcfg, updated_at: null } as never);
      vi.mocked(ragopsApi.guardrailEvents).mockResolvedValue({ total: 1, by_rule: { pii: 1 }, items: [{ id: 'g1', endpoint_id: 'e1', endpoint: 'chat', request_id: 'r', direction: 'input', rule: 'pii', action: 'mask', score: null, detector: 'regex', detail: 'email', created_at: '2026-12-02T10:00:00Z' }] } as never);
    });

    it('loads the policy of the first endpoint and saves a changed action', async () => {
      vi.mocked(ragopsApi.putGuardrails).mockResolvedValue({} as never);
      setup('/workspaces/ws-1/rag?tab=guardrails');
      const sel = await screen.findByLabelText('Toxicity', { selector: '#gd-input-toxicity' });
      await userEvent.selectOptions(sel, 'flag');
      await userEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(ragopsApi.putGuardrails).toHaveBeenCalled());
      const [id, body] = vi.mocked(ragopsApi.putGuardrails).mock.calls[0]!;
      expect(id).toBe('e1');
      expect(body.config.input.toxicity.action).toBe('flag');
      expect(body.config.input.pii.action).toBe('mask');
    });

    it('rejects an invalid JSON schema before calling the API', async () => {
      setup('/workspaces/ws-1/rag?tab=guardrails');
      await screen.findByLabelText('Toxicity', { selector: '#gd-input-toxicity' });
      await userEvent.type(screen.getByLabelText('JSON schema of the answer'), '{{ nope');
      await userEvent.click(screen.getByRole('button', { name: 'Save' }));
      expect(await screen.findByText('The schema is not valid JSON.')).toBeInTheDocument();
      expect(ragopsApi.putGuardrails).not.toHaveBeenCalled();
    });

    it('tries a text and shows what fired and the masked text', async () => {
      vi.mocked(ragopsApi.tryGuardrails).mockResolvedValue({ findings: [{ direction: 'input', rule: 'pii', action: 'mask', score: null, detail: 'email' }], blocked: false, text_after: 'mail me at [email]' } as never);
      setup('/workspaces/ws-1/rag?tab=guardrails');
      await screen.findByLabelText('Toxicity', { selector: '#gd-input-toxicity' });
      await userEvent.type(screen.getByLabelText('Text'), 'mail me at a@b.co');
      await userEvent.click(screen.getByRole('button', { name: 'Check text' }));
      expect(await screen.findByText('Would pass')).toBeInTheDocument();
      expect(screen.getByText('mail me at [email]')).toBeInTheDocument();
    });

    it('lists the events that fired without any text', async () => {
      setup('/workspaces/ws-1/rag?tab=guardrails');
      expect(await screen.findByText(/Only the rule, action and score are kept/)).toBeInTheDocument();
      const table = await screen.findByRole('table', { name: /Events/ });
      expect(table).toHaveTextContent('Personal data');
      expect(table).toHaveTextContent('Mask');
    });
  });

  describe('conversations', () => {
    beforeEach(() => {
      vi.mocked(ragopsApi.sessions).mockResolvedValue({ total: 1, items: [{ session_id: 'sess-1', turns: 3, first_at: '2026-12-02T10:00:00Z', last_at: '2026-12-02T10:05:00Z', errors: 0, tokens: 100, cost_usd: 0.001, service: null, scores: { resolution: 0.8 } }] } as never);
      vi.mocked(ragopsApi.toolMetrics).mockResolvedValue({ days: 7, traces_scanned: 5, traces_with_tools: 3, tools: [{ name: 'search_docs', calls: 9, errors: 1, error_rate: 0.1111, p50_ms: 20, p95_ms: 80, traces: 3 }] } as never);
      vi.mocked(ragopsApi.rubrics).mockResolvedValue({ answer: {}, session: { resolution: 'x', coherence: 'y' } } as never);
    });

    it('lists conversations with scores and tool metrics', async () => {
      setup('/workspaces/ws-1/rag?tab=conversations');
      expect(await screen.findByText('sess-1')).toBeInTheDocument();
      expect(screen.getByText('0.800')).toBeInTheDocument();
      expect(await screen.findByText('search_docs')).toBeInTheDocument();
      expect(screen.getByText('11.1%')).toBeInTheDocument();
    });

    it('opens a conversation transcript', async () => {
      vi.mocked(ragopsApi.session).mockResolvedValue({ session_id: 'sess-1', turns: [{ trace_id: 't1', started_at: '2026-12-02T10:00:00Z', user: 'Where is my order?', assistant: 'It ships today.', status: 'ok', tokens: 30, judge_score: null }], scores: [{ rubric: 'resolution', score: 0.8, reason: 'Solved', turns: 1, error_code: null, created_at: '', run_id: null }], tools: { calls: 0, errors: 0, repeated: 0, tools: [] } } as never);
      setup('/workspaces/ws-1/rag?tab=conversations');
      await userEvent.click(await screen.findByRole('button', { name: 'sess-1' }));
      expect(await screen.findByText('Where is my order?')).toBeInTheDocument();
      expect(screen.getByText(/Solved/)).toBeInTheDocument();
    });

    it('starts a judge run for the selected conversations', async () => {
      vi.mocked(ragopsApi.judgeSessions).mockResolvedValue({ id: 'run-1', status: 'queued', progress: { done: 0, failed: 0, total: 1 }, budget_usd: 1, spent_usd: 0, error_code: null } as never);
      vi.mocked(ragopsApi.run).mockResolvedValue({ id: 'run-1', status: 'succeeded', progress: { done: 1, failed: 0, total: 1 }, budget_usd: 1, spent_usd: 0.01, error_code: null, result: null } as never);
      setup('/workspaces/ws-1/rag?tab=conversations');
      await userEvent.click(await screen.findByLabelText('Select sess-1'));
      await userEvent.click(screen.getByRole('button', { name: 'Judge selected (1)' }));
      await userEvent.selectOptions(await screen.findByLabelText('Judge endpoint'), 'judge');
      await userEvent.click(screen.getByRole('button', { name: 'Run judges' }));
      await waitFor(() => expect(ragopsApi.judgeSessions).toHaveBeenCalled());
      expect(vi.mocked(ragopsApi.judgeSessions).mock.calls[0]![1]).toMatchObject({ session_ids: ['sess-1'], endpoint: 'judge' });
    });

    it('starts a simulation against an endpoint', async () => {
      vi.mocked(ragopsApi.simulate).mockResolvedValue({ id: 'run-2', status: 'queued', progress: { done: 0, failed: 0, total: 1 }, budget_usd: 1, spent_usd: 0, error_code: null } as never);
      vi.mocked(ragopsApi.run).mockResolvedValue({ id: 'run-2', status: 'queued', progress: { done: 0, failed: 0, total: 1 }, budget_usd: 1, spent_usd: 0, error_code: null, result: null } as never);
      setup('/workspaces/ws-1/rag?tab=conversations');
      await userEvent.click(await screen.findByRole('button', { name: 'Simulate conversations' }));
      await userEvent.selectOptions(await screen.findByLabelText('Target'), 'chat');
      await userEvent.selectOptions(screen.getByLabelText('Endpoint that plays the user'), 'judge');
      await userEvent.type(screen.getByLabelText('Goal 1'), 'get a refund');
      await userEvent.click(screen.getByRole('button', { name: 'Start simulation' }));
      await waitFor(() => expect(ragopsApi.simulate).toHaveBeenCalled());
      expect(vi.mocked(ragopsApi.simulate).mock.calls[0]![1]).toMatchObject({ target: { kind: 'endpoint', name: 'chat' }, simulator_endpoint: 'judge', scenarios: [{ goal: 'get a refund' }] });
    });
  });

  describe('playground', () => {
    it('runs one message through two setups and shows both answers', async () => {
      vi.mocked(ragopsApi.playground).mockResolvedValue({ results: [
        { label: 'Setup 1', endpoint: 'chat', prompt: null, answer: 'Answer A', tokens_in: 5, tokens_out: 3, cost_usd: 0.0001, latency_ms: 100, error: null },
        { label: 'Setup 2', endpoint: 'judge', prompt: null, answer: 'Answer B', tokens_in: 5, tokens_out: 4, cost_usd: 0.0002, latency_ms: 120, error: null },
      ], trace_id: 'tr1' } as never);
      setup('/workspaces/ws-1/rag?tab=playground');
      await screen.findByRole('option', { name: 'chat' });
      await userEvent.selectOptions(await screen.findByLabelText('Endpoint'), 'chat');
      await userEvent.click(screen.getByRole('button', { name: 'Add a setup' }));
      const endpoints = screen.getAllByLabelText('Endpoint');
      await userEvent.selectOptions(endpoints[1]!, 'judge');
      await userEvent.type(screen.getByLabelText('Message'), 'Say hi');
      await userEvent.click(screen.getByRole('button', { name: 'Run' }));
      expect(await screen.findByText('Answer A')).toBeInTheDocument();
      expect(screen.getByText('Answer B')).toBeInTheDocument();
      expect(vi.mocked(ragopsApi.playground).mock.calls[0]![1].candidates).toHaveLength(2);
    });

    it('loads input, prompt and endpoint from a trace', async () => {
      vi.mocked(ragopsApi.playgroundSeed).mockResolvedValue({ trace_id: 'tr1', input: 'Original question', prompt: 'rag-answer@3', endpoint: 'chat', model: null, output: '' } as never);
      setup('/workspaces/ws-1/rag?tab=playground&trace=tr1');
      await waitFor(() => expect(screen.getByLabelText('Message')).toHaveValue('Original question'));
      expect(screen.getByLabelText('Registry prompt')).toHaveValue('rag-answer@3');
    });
  });
});

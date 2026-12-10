import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { GenaiSettings, OnlineRule } from '@/api/genai';
import { OnlineEvalPanel } from './OnlineEvalPanel';
import { TraceSettingsPanel } from './TraceSettingsPanel';
import { TracesPanel } from './TracesPanel';
import { DEFAULT_REPLACEMENT, maskRuleBody, onlineRuleBody, onlineRuleForm } from './helpers';

const api = vi.hoisted(() => ({
  config: vi.fn(),
  traces: vi.fn(),
  stats: vi.fn(),
  judgeJobs: vi.fn(),
  settings: vi.fn(),
  putSettings: vi.fn(),
  putAppProject: vi.fn(),
  services: vi.fn(),
  maskRules: vi.fn(),
  createMaskRule: vi.fn(),
  patchMaskRule: vi.fn(),
  deleteMaskRule: vi.fn(),
  testMask: vi.fn(),
  onlineRules: vi.fn(),
  createOnlineRule: vi.fn(),
  patchOnlineRule: vi.fn(),
  deleteOnlineRule: vi.fn(),
  onlineSeries: vi.fn(),
  onlineAlerts: vi.fn(),
  resolveOnlineAlert: vi.fn(),
}));

vi.mock('@/api/genai', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/genai')>();
  return { ...actual, genaiApi: api };
});
vi.mock('@/api/llmEndpoints', () => ({
  llmApi: { endpoints: () => Promise.resolve([{ id: 'e1', name: 'judge', enabled: true }]) },
}));
vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>();
  return { ...actual, projectsApi: { list: () => Promise.resolve([{ id: 'p1', name: 'Support' }]) } };
});

const NOW = '2026-12-09T10:00:00Z';

const rule: OnlineRule = {
  id: 'r1',
  name: 'quality',
  enabled: true,
  service: 'shop-bot',
  source: null,
  sample_rate: 0.1,
  kind: 'llm',
  heuristic: null,
  heuristic_param: null,
  endpoint: 'judge',
  rubric: 'Is it correct?',
  pass_score: 0.7,
  daily_budget_usd: 1,
  spent_today_usd: 0.25,
  alert_below: 0.6,
  alert_min_samples: 10,
  last_run_at: NOW,
  last_error: null,
  created_at: NOW,
  stats_24h: { samples: 12, mean_score: 0.55, pass_rate: 0.5 },
  open_alert: { id: 'a1', opened_at: NOW, mean_score: 0.55 },
};

const settings: GenaiSettings = {
  retention_days: null,
  effective_retention_days: 30,
  max_retention_days: 365,
  app_projects: [],
  can_manage: true,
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
  api.config.mockResolvedValue({
    enabled: true, otlp_path: '/x', retention_days: 30, traces_today: 0, max_traces_per_day: null,
    platform_tracing: true, max_spans_per_trace: 1000, max_payload_chars: 16000, max_prompts: 200,
    max_versions: 500, max_template_chars: 20000, judge_max_traces: 50, judge_default_budget_usd: 1,
    judge_max_budget_usd: 20, llm_endpoints_enabled: true,
  });
  api.traces.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 50 });
  api.stats.mockResolvedValue([]);
  api.judgeJobs.mockResolvedValue([]);
  api.services.mockResolvedValue(['shop-bot']);
  api.settings.mockResolvedValue(settings);
  api.maskRules.mockResolvedValue([]);
  api.onlineRules.mockResolvedValue([rule]);
  api.onlineAlerts.mockResolvedValue([
    { id: 'a1', rule_id: 'r1', rule_name: 'quality', status: 'open', mean_score: 0.55, threshold: 0.6, samples: 10, opened_at: NOW, resolved_at: null },
  ]);
  api.onlineSeries.mockResolvedValue({ bucket: 'day', pass_score: 0.7, points: [] });
});

describe('online rule form helpers', () => {
  it('builds the body of a model-judged rule, percent to rate', () => {
    const f = { ...onlineRuleForm(null, 1, 'judge'), name: ' quality ', rubric: ' Correct? ', samplePct: '25', alertBelow: '0.6' };
    const out = onlineRuleBody(f, 20);
    expect('body' in out && out.body).toMatchObject({
      name: 'quality', kind: 'llm', endpoint: 'judge', rubric: 'Correct?', sample_rate: 0.25,
      daily_budget_usd: 1, alert_below: 0.6, alert_min_samples: 10, service: null, source: null,
    });
  });

  it('builds a rule-based check, with a value only when the check needs one', () => {
    const base = { ...onlineRuleForm(null, 1, ''), name: 'fast' };
    expect(base.kind).toBe('heuristic');
    const none = onlineRuleBody({ ...base, heuristic: 'no_error' }, 20);
    expect('body' in none && none.body).toMatchObject({ kind: 'heuristic', heuristic: 'no_error', heuristic_param: null });
    expect('body' in none && none.body.endpoint).toBeUndefined();
    expect(onlineRuleBody({ ...base, heuristic: 'latency_under_ms', param: '' }, 20)).toEqual({ error: 'param' });
    expect(onlineRuleBody({ ...base, heuristic: 'latency_under_ms', param: 'fast' }, 20)).toEqual({ error: 'param' });
    const ok = onlineRuleBody({ ...base, heuristic: 'contains', param: '30 days' }, 20);
    expect('body' in ok && ok.body.heuristic_param).toBe('30 days');
  });

  it('reports the first invalid field', () => {
    const f = { ...onlineRuleForm(null, 1, 'judge'), name: 'q', rubric: 'r' };
    expect(onlineRuleBody({ ...f, name: ' ' }, 20)).toEqual({ error: 'name' });
    expect(onlineRuleBody({ ...f, rubric: '' }, 20)).toEqual({ error: 'rubric' });
    expect(onlineRuleBody({ ...f, samplePct: '0' }, 20)).toEqual({ error: 'sample' });
    expect(onlineRuleBody({ ...f, samplePct: '101' }, 20)).toEqual({ error: 'sample' });
    expect(onlineRuleBody({ ...f, passScore: '1.5' }, 20)).toEqual({ error: 'pass' });
    expect(onlineRuleBody({ ...f, budget: '50' }, 20)).toEqual({ error: 'budget' });
    expect(onlineRuleBody({ ...f, alertBelow: '2' }, 20)).toEqual({ error: 'alert' });
    expect(onlineRuleBody({ ...f, minSamples: '0' }, 20)).toEqual({ error: 'minSamples' });
  });

  it('fills the form of an existing rule back in', () => {
    const f = onlineRuleForm(rule, 1, 'other');
    expect(f).toMatchObject({ name: 'quality', endpoint: 'judge', samplePct: '10', budget: '1', alertBelow: '0.6' });
  });

  it('masking body leaves the pattern out for detectors and blank replacements out', () => {
    expect(maskRuleBody({ name: ' mail ', detector: 'email', pattern: 'x', replacement: ' ', service: '', enabled: true })).toEqual({
      name: 'mail', detector: 'email', service: null, enabled: true,
    });
    expect(maskRuleBody({ name: 'o', detector: 'regex', pattern: 'ORD-\\d+', replacement: '[ORD]', service: 'a', enabled: false })).toMatchObject({
      pattern: 'ORD-\\d+', replacement: '[ORD]', service: 'a', enabled: false,
    });
    expect(DEFAULT_REPLACEMENT.card).toBe('[CARD]');
  });
});

describe('<OnlineEvalPanel>', () => {
  it('shows each rule with its last-24h numbers, an open alert and the budget', async () => {
    render(wrap(<OnlineEvalPanel wsId="w1" canManage />));
    expect(await screen.findByText('quality')).toBeInTheDocument();
    expect(screen.getByText('12 scored')).toBeInTheDocument();
    expect(screen.getByText('0.55')).toBeInTheDocument();
    expect(screen.getByText(/0\.2500 \/ 1 USD/)).toBeInTheDocument();
    expect(screen.getByText('Alert open: mean 0.55')).toBeInTheDocument();
    expect(await screen.findByText(/quality: mean 0\.55 under 0\.6/)).toBeInTheDocument();
  });

  it('hides every change control from people who cannot manage', async () => {
    render(wrap(<OnlineEvalPanel wsId="w1" canManage={false} />));
    await screen.findByText('quality');
    expect(screen.queryByRole('button', { name: /add rule/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /edit quality/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /mark as resolved/i })).not.toBeInTheDocument();
  });

  it('resolves an alert and switches a rule off', async () => {
    const user = userEvent.setup();
    api.resolveOnlineAlert.mockResolvedValue({});
    api.patchOnlineRule.mockResolvedValue({ ...rule, enabled: false });
    render(wrap(<OnlineEvalPanel wsId="w1" canManage />));
    await user.click(await screen.findByRole('button', { name: /mark as resolved/i }));
    await waitFor(() => expect(api.resolveOnlineAlert).toHaveBeenCalledWith('a1'));
    await user.click(screen.getByRole('switch', { name: /switch quality on or off/i }));
    await waitFor(() => expect(api.patchOnlineRule).toHaveBeenCalledWith('r1', { enabled: false }));
  });

  it('creates a rule-based check without sending an endpoint', async () => {
    const user = userEvent.setup();
    api.onlineRules.mockResolvedValue([]);
    api.createOnlineRule.mockResolvedValue(rule);
    render(wrap(<OnlineEvalPanel wsId="w1" canManage />));
    await user.click(await screen.findByRole('button', { name: /add rule/i }));
    await user.type(await screen.findByLabelText(/^name$/i), 'has-answer');
    await user.click(screen.getByRole('radio', { name: /rule-based check/i }));
    await user.click(screen.getByRole('button', { name: /save rule/i }));
    await waitFor(() => expect(api.createOnlineRule).toHaveBeenCalled());
    const body = api.createOnlineRule.mock.calls[0][1];
    expect(body).toMatchObject({ name: 'has-answer', kind: 'heuristic', heuristic: 'answer_present', sample_rate: 0.1 });
    expect(body.endpoint).toBeUndefined();
  });

  it('confirms before deleting a rule', async () => {
    const user = userEvent.setup();
    api.deleteOnlineRule.mockResolvedValue(undefined);
    render(wrap(<OnlineEvalPanel wsId="w1" canManage />));
    await user.click(await screen.findByRole('button', { name: /delete quality/i }));
    expect(api.deleteOnlineRule).not.toHaveBeenCalled();
    await user.click(await screen.findByRole('button', { name: /delete rule/i }));
    await waitFor(() => expect(api.deleteOnlineRule).toHaveBeenCalledWith('r1'));
  });

  it('opens the score chart of a rule', async () => {
    const user = userEvent.setup();
    render(wrap(<OnlineEvalPanel wsId="w1" canManage />));
    await user.click(await screen.findByRole('button', { name: /scores over time/i }));
    await waitFor(() => expect(api.onlineSeries).toHaveBeenCalledWith('r1', 'day', 14));
    expect(await screen.findByText(/no verdicts in this period yet/i)).toBeInTheDocument();
  });
});

describe('<TraceSettingsPanel>', () => {
  it('saves the retention days and lets an empty field mean the default', async () => {
    const user = userEvent.setup();
    api.putSettings.mockResolvedValue({ ...settings, retention_days: 7, effective_retention_days: 7 });
    render(wrap(<TraceSettingsPanel wsId="w1" />));
    const input = await screen.findByLabelText(/days to keep traces/i);
    await user.type(input, '7');
    await user.click(screen.getAllByRole('button', { name: /^save$/i })[0]);
    await waitFor(() => expect(api.putSettings).toHaveBeenCalledWith('w1', { retention_days: 7 }));
  });

  it('is read-only for members who are not admins, but still offers the masking test', async () => {
    api.settings.mockResolvedValue({ ...settings, can_manage: false });
    render(wrap(<TraceSettingsPanel wsId="w1" />));
    expect(await screen.findByText(/only workspace admins can change these settings/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /add rule/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^test$/i })).toBeInTheDocument();
  });

  it('tries masking on a sample text', async () => {
    const user = userEvent.setup();
    api.testMask.mockResolvedValue({ masked: 'write to [EMAIL]', matches: [{ name: 'mail', detector: 'email', count: 1 }], total: 1 });
    render(wrap(<TraceSettingsPanel wsId="w1" />));
    const box = await screen.findAllByLabelText(/sample text/i);
    await user.type(box[0], 'write to ana@example.com');
    await user.click(screen.getByRole('button', { name: /^test$/i }));
    await waitFor(() => expect(api.testMask).toHaveBeenCalled());
    expect(await screen.findByText('1 match masked')).toBeInTheDocument();
  });
});

describe('<TracesPanel> sections', () => {
  it('opens the online evaluation and settings sections from the tabs', async () => {
    const user = userEvent.setup();
    render(wrap(<TracesPanel wsId="w1" canWrite isAdmin />));
    await user.click(await screen.findByRole('tab', { name: /online evaluation/i }));
    expect(await screen.findByText('quality')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /settings/i }));
    expect(await screen.findByLabelText(/days to keep traces/i)).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /^traces$/i }));
    expect(await screen.findByRole('tab', { name: /^traces$/i })).toHaveAttribute('aria-selected', 'true');
  });

  it('only admins get the change controls', async () => {
    render(wrap(<TracesPanel wsId="w1" canWrite isAdmin={false} />, '/workspaces/w1/models?view=online'));
    await screen.findByText('quality');
    expect(screen.queryByRole('button', { name: /add rule/i })).not.toBeInTheDocument();
  });
});

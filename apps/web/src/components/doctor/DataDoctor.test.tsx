import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { doctorApi, type DoctorFinding, type DoctorReport } from '@/api/doctor';
import type { ModelSelection, PipelineSpecStep } from '@/api/types';
import { i18n } from '@/i18n';
import { applyFix, isFixApplied } from '@/components/preflight/preflightFixes';
import { DataDoctor } from './DataDoctor';
import { openCounts } from './doctorState';
import { findingText } from './doctorText';

const leak: DoctorFinding = {
  key: 'target_leak:refund',
  code: 'target_leak',
  severity: 'blocker',
  columns: ['refund'],
  columns_total: 1,
  params: { target: 'churned' },
  message: 'x',
  why: 'y',
  fixes: [{ action: 'drop_columns', params: { columns: ['refund'] } }],
  dismissed: null,
};
const ids: DoctorFinding = {
  key: 'id_like:uid,seq',
  code: 'id_like',
  severity: 'warning',
  columns: ['uid', 'seq'],
  columns_total: 2,
  params: {},
  message: 'x',
  why: 'y',
  fixes: [{ action: 'drop_columns', params: { columns: ['uid', 'seq'] } }],
  dismissed: null,
};
const balance: DoctorFinding = {
  key: 'class_imbalance:churned',
  code: 'class_imbalance',
  severity: 'info',
  columns: ['churned'],
  columns_total: 1,
  params: { ratio: 12.3, majority: 'no', minority: 'yes', majority_pct: 92 },
  message: 'x',
  why: 'y',
  fixes: [{ action: 'set_class_weight', params: { value: 'balanced', models: ['lr', 'rf'] } }],
  dismissed: null,
};

function report(findings: DoctorFinding[], over: Partial<DoctorReport> = {}): DoctorReport {
  const counts = { blocker: 0, warning: 0, info: 0 };
  for (const f of findings) if (!f.dismissed) counts[f.severity] += 1;
  return {
    data_source_id: 'ds',
    target: 'churned',
    task: 'classification',
    rows: 500,
    rows_used: 500,
    columns: 5,
    columns_used: 5,
    sampled: false,
    truncated: false,
    skipped: [],
    elapsed_ms: 12,
    cached: false,
    version: 1,
    counts,
    findings,
    ...over,
  };
}

function mount(props: Partial<React.ComponentProps<typeof DataDoctor>> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DataDoctor dataSourceId="ds" target="churned" {...props} />
    </QueryClientProvider>,
  );
}

afterEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage('en');
});

describe('DataDoctor', () => {
  it('lists serious problems first in plain words and applies a fix only on click', async () => {
    vi.spyOn(doctorApi, 'check').mockResolvedValue(report([leak, ids]));
    const onFix = vi.fn();
    mount({ onFix });
    expect(await screen.findByText('1 serious problem · 1 warning')).toBeInTheDocument();
    expect(screen.getByText('refund gives away the answer in churned.')).toBeInTheDocument();
    expect(screen.getByText('uid, seq have a different value on every row; they look like IDs.')).toBeInTheDocument();
    expect(onFix).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Leave out refund' }));
    expect(onFix).toHaveBeenCalledWith(leak.fixes[0]);
    expect(screen.getByText(/do not stop you from training/)).toBeInTheDocument();
  });

  it('offers no fix button on the data source page, only a pointer to a pipeline', async () => {
    vi.spyOn(doctorApi, 'check').mockResolvedValue(report([leak]));
    mount();
    await screen.findByText('refund gives away the answer in churned.');
    expect(screen.queryByRole('button', { name: /Leave out/ })).toBeNull();
    expect(screen.getByText(/Open a pipeline with this data/)).toBeInTheDocument();
  });

  it('shows a fix already in the pipeline as applied and stops counting it', async () => {
    vi.spyOn(doctorApi, 'check').mockResolvedValue(report([leak]));
    mount({ onFix: vi.fn(), isApplied: () => true });
    expect(await screen.findByText(/Leave out refund · Applied/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Leave out refund' })).toBeNull();
  });

  it('dismisses with a reason and can bring the finding back', async () => {
    const check = vi.spyOn(doctorApi, 'check').mockResolvedValue(report([leak]));
    const dismiss = vi.spyOn(doctorApi, 'dismiss').mockResolvedValue({ key: leak.key, reason: 'ok' });
    mount({ onFix: vi.fn() });
    await userEvent.click(await screen.findByRole('button', { name: 'Ignore' }));
    const save = screen.getByRole('button', { name: 'Ignore this finding' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Why can this be ignored?'), 'known before the call');
    check.mockResolvedValue(
      report([{ ...leak, dismissed: { reason: 'known before the call', at: '2026-12-06T00:00:00Z' } }]),
    );
    await userEvent.click(save);
    await waitFor(() => expect(dismiss).toHaveBeenCalledWith('ds', leak.key, 'known before the call'));
    expect(await screen.findByText('1 ignored finding · Show')).toBeInTheDocument();
  });

  it('says there is nothing to fix when the data is clean, and the failure when it cannot check', async () => {
    const check = vi.spyOn(doctorApi, 'check').mockResolvedValue(report([]));
    const { unmount } = mount();
    expect(await screen.findByText('No problems found in 500 rows.')).toBeInTheDocument();
    unmount();
    check.mockRejectedValue(new Error('boom'));
    mount();
    expect(await screen.findByText(/could not be checked/)).toBeInTheDocument();
  });

  it('the compact view opens by itself only when there is a serious problem', async () => {
    vi.spyOn(doctorApi, 'check').mockResolvedValue(report([ids, balance]));
    mount({ compact: true });
    await screen.findByText('1 warning · 1 note');
    expect(screen.queryByText(/different value on every row/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Show/ }));
    expect(screen.getByText(/different value on every row/)).toBeInTheDocument();
  });

  it('is written in Spanish too', async () => {
    await i18n.changeLanguage('es');
    vi.spyOn(doctorApi, 'check').mockResolvedValue(report([leak]));
    mount({ onFix: vi.fn() });
    expect(await screen.findByText('refund delata la respuesta de churned.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dejar fuera refund' })).toBeInTheDocument();
  });
});

describe('doctor text and state', () => {
  const t = i18n.getFixedT('en', 'data');
  it('names the columns, shortens long lists and formats numbers', () => {
    const many = { ...ids, columns: ['a', 'b', 'c', 'd', 'e'], columns_total: 7 };
    expect(findingText(many, 'y', t)).toContain('a, b, c and 4 more');
    expect(findingText(balance, 'churned', t)).toBe('churned is unbalanced: no is 12.3 times more common than yes.');
    expect(findingText({ ...leak, code: 'unheard_of', message: 'English only' }, null, t)).toBe('English only');
  });
  it('counts only what is neither dismissed nor handled', () => {
    const r = report([leak, ids, { ...balance, dismissed: { reason: 'r', at: 'x' } }]);
    expect(openCounts(r)).toEqual({ blocker: 1, warning: 1, info: 0 });
    expect(openCounts(r, (f) => f.params.columns?.toString() === 'refund')).toEqual({ blocker: 0, warning: 1, info: 0 });
  });
});

describe('doctor fixes on the pipeline', () => {
  const sel: ModelSelection = {
    mode: 'compare',
    models: [
      { id: 'lr', mode: 'auto', params: {} },
      { id: 'knn', mode: 'auto', params: {} },
    ],
  };
  const ctx = (steps: PipelineSpecStep[] = [], selection = sel) => ({ steps, selection, newStepId: () => 'n1' });

  it('add_step appends one enabled step with its params', () => {
    const fix = { action: 'add_step', params: { type: 'imputation', columns: ['x'], step_params: { strategy: 'median' } } };
    const out = applyFix(fix, ctx());
    expect(out?.steps).toEqual([{ id: 'n1', type: 'imputation', columns: ['x'], params: { strategy: 'median' }, enabled: true }]);
    expect(isFixApplied(fix, out!.steps!, sel)).toBe(true);
    expect(isFixApplied(fix, [], sel)).toBe(false);
  });

  it('set_class_weight sets balanced weights on the classifiers that take it and leaves the rest', () => {
    const fix = { action: 'set_class_weight', params: { value: 'balanced', models: ['lr', 'rf'] } };
    const out = applyFix(fix, ctx());
    const models = out!.selection!.models!;
    expect(models.find((m) => m.id === 'lr')).toMatchObject({ mode: 'manual', params: { class_weight: 'balanced' } });
    expect(models.find((m) => m.id === 'knn')).toMatchObject({ mode: 'auto', params: {} });
    expect(isFixApplied(fix, [], out!.selection!)).toBe(true);
  });

  it('set_class_weight sends you to the algorithms when none of yours takes it', () => {
    const only: ModelSelection = { mode: 'compare', models: [{ id: 'knn', mode: 'auto', params: {} }] };
    expect(applyFix({ action: 'set_class_weight', params: { value: 'balanced' } }, ctx([], only))).toEqual({ go: 'models' });
  });

  it('drop_columns is applied once the columns are in an enabled drop step', () => {
    const fix = { action: 'drop_columns', params: { columns: ['a', 'b'] } };
    const step = { id: 's', type: 'drop_columns', columns: ['a', 'b', 'c'], params: {}, enabled: true };
    expect(isFixApplied(fix, [step], sel)).toBe(true);
    expect(isFixApplied(fix, [{ ...step, enabled: false }], sel)).toBe(false);
  });
});

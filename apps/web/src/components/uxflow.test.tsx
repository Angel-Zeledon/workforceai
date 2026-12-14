import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Run } from '@/api/types';
import { NoticeToast } from './NoticeToast';
import { OtherTabBanner, RestoredDraftBanner } from './DraftBanner';
import { SaveStatus } from './SaveStatus';
import { SaveVersionDialog } from './SaveVersionDialog';
import { ReviewStage } from './ReviewStage';
import { StageCoach } from './StageCoach';
import { StageNav, StageTabs } from './StageBar';
import { VersionContext } from './VersionContext';
import { runNumber } from './runLabels';
import { recommendedIds } from './AlgorithmsStep.helpers';
import { RunsComparePanel } from './RunsComparePanel';
import { STAGES, placeParams, type StageInfo, type StageKey } from './stageBar.helpers';

const stages = Object.fromEntries(
  STAGES.map((k) => [k, { state: 'todo', summary: '' } as StageInfo]),
) as Record<StageKey, StageInfo>;

describe('stage labels and navigation', () => {
  it('names the third step "Algorithms" and says which step of six it is', () => {
    render(<StageTabs current="train" stages={stages} onGo={() => {}} />);
    expect(screen.getByTestId('stage-of')).toHaveTextContent('Step 4 of 6 · Train');
    expect(screen.getByRole('button', { name: /3\. Algorithms/ })).toBeInTheDocument();
  });

  it('keeps the next button plain while the next step has nothing to show', () => {
    const { rerender } = render(<StageNav current="train" onGo={() => {}} nextMuted />);
    const next = screen.getByRole('button', { name: 'Next: Results' });
    expect(next).toHaveAttribute('data-muted', 'true');
    expect(next.className).not.toContain('btn-primary');
    rerender(<StageNav current="train" onGo={() => {}} />);
    expect(screen.getByRole('button', { name: 'Next: Results' })).not.toHaveAttribute('data-muted');
  });

  it('moving to another step drops the first-visit note', () => {
    const next = placeParams(new URLSearchParams('step=columns&welcome=new'), 'models');
    expect(next.get('step')).toBe('models');
    expect(next.has('welcome')).toBe(false);
  });
});

describe('NoticeToast', () => {
  it('shows the message, runs its action and can be dismissed', () => {
    const act = vi.fn();
    const dismiss = vi.fn();
    render(<NoticeToast message="Saved as v2. Training…" actionLabel="View results" onAction={act} onDismiss={dismiss} />);
    expect(screen.getByRole('status')).toHaveTextContent('Saved as v2. Training…');
    fireEvent.click(screen.getByRole('button', { name: 'View results' }));
    expect(act).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(dismiss).toHaveBeenCalled();
  });
});

describe('RestoredDraftBanner', () => {
  it('is one short sentence; the long explanation sits under Details', () => {
    render(<RestoredDraftBanner at={Date.now()} version={1} newest={3} onDiscard={() => {}} />);
    const box = screen.getByTestId('draft-restored');
    expect(within(box).getByText(/Picking up where you left off/)).toBeInTheDocument();
    expect(within(box).getByText('Details')).toBeInTheDocument();
    expect(box.querySelector('details')).not.toHaveAttribute('open');
  });
  it('has no Details when the version is the newest', () => {
    render(<RestoredDraftBanner at={Date.now()} version={3} newest={3} onDiscard={() => {}} />);
    expect(screen.queryByText('Details')).toBeNull();
  });
});

describe('VersionContext', () => {
  const versions = [
    { id: 'a', version: 1 },
    { id: 'b', version: 2 },
    { id: 'c', version: 3 },
  ];
  it('says an older version is open and leads to the newest', () => {
    const open = vi.fn();
    render(<VersionContext current={versions[0]!} versions={versions} runVersion={null} showRun={false} onOpen={open} />);
    expect(screen.getByTestId('older-version')).toHaveTextContent('v1');
    fireEvent.click(screen.getByRole('button', { name: 'Open v3' }));
    expect(open).toHaveBeenCalledWith('c');
  });
  it('says when the run on screen was trained with another version', () => {
    const open = vi.fn();
    render(<VersionContext current={versions[2]!} versions={versions} runVersion={2} showRun onOpen={open} />);
    expect(screen.queryByTestId('older-version')).toBeNull();
    expect(screen.getByTestId('other-version-run')).toHaveTextContent('trained with v2');
    fireEvent.click(screen.getByRole('button', { name: 'Open v2' }));
    expect(open).toHaveBeenCalledWith('b');
  });
  it('says nothing for the newest version and its own run', () => {
    const { container } = render(
      <VersionContext current={versions[2]!} versions={versions} runVersion={3} showRun onOpen={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
  it('does not talk about the run away from the steps that show one', () => {
    const { container } = render(
      <VersionContext current={versions[2]!} versions={versions} runVersion={1} showRun={false} onOpen={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe('StageCoach', () => {
  it('speaks for both ways in with the same note', () => {
    const { rerender } = render(<StageCoach kind="new" steps={0} models={0} onDismiss={() => {}} />);
    expect(screen.getByTestId('stage-coach')).toHaveTextContent('Step 2 of 6');
    rerender(<StageCoach kind="case" steps={5} models={3} onDismiss={() => {}} />);
    expect(screen.getByTestId('stage-coach')).toHaveTextContent('5 transformations');
    expect(screen.getByTestId('stage-coach')).toHaveTextContent('3 algorithms');
  });
  it('can be dismissed', () => {
    const d = vi.fn();
    render(<StageCoach kind="new" steps={0} models={0} onDismiss={d} />);
    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(d).toHaveBeenCalled();
  });
});

describe('runs and algorithms', () => {
  it('numbers runs from the first one trained', () => {
    const runs = [{ id: 'c' }, { id: 'b' }, { id: 'a' }];
    expect(runNumber(runs, 'a')).toBe(1);
    expect(runNumber(runs, 'c')).toBe(3);
    expect(runNumber(runs, 'zzz')).toBeNull();
  });
  it('recommends only what the catalogue has', () => {
    expect(recommendedIds('classification', [{ id: 'lr' }, { id: 'rf' }, { id: 'xx' }])).toEqual(['lr', 'rf']);
    expect(recommendedIds('time_series', [{ id: 'lr' }])).toEqual([]);
  });
});

const reviewProps = {
  dataset: 'd.csv',
  target: 'y',
  steps: [],
  text: { name: () => 'x' } as never,
  models: ['Logistic Regression'],
  problems: {},
  otherErrors: [],
  validColumns: null,
  checking: false,
  checkError: null,
  onCheck: () => {},
  training: false,
  trainError: null,
  blocker: null,
  onTrain: () => {},
  dirty: true,
  onGo: () => {},
  onOpenStep: () => {},
  onResults: null,
};

describe('ReviewStage', () => {
  it('says unsaved changes are saved as a new version before the Train button', () => {
    render(<ReviewStage {...reviewProps} />);
    const note = screen.getByTestId('train-saves');
    const train = screen.getByRole('button', { name: /Train 1/ });
    expect(note.compareDocumentPosition(train) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
  it('does not offer a second run while one is running', () => {
    render(<ReviewStage {...reviewProps} runInFlight />);
    expect(screen.getByRole('button', { name: 'Training…' })).toBeDisabled();
    expect(screen.queryByTestId('train-saves')).toBeNull();
  });
  it('shows the time and cost estimate before the Train button', () => {
    render(<ReviewStage {...reviewProps} estimate={<p data-testid="run-estimate">about 2 minutes</p>} />);
    const est = screen.getByTestId('run-estimate');
    const train = screen.getByRole('button', { name: /Train 1/ });
    expect(est.compareDocumentPosition(train) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

const run = (id: string, v: number): Run =>
  ({ id, status: 'succeeded', pipeline_spec_version: v, created_at: '2026-11-30T01:0' + v + ':00Z' }) as unknown as Run;

vi.mock('@/api/runInsights', () => ({
  runInsightsApi: { diff: () => new Promise(() => undefined), estimate: () => new Promise(() => undefined) },
}));

vi.mock('@/hooks/useModelNames', () => ({
  useModelNames: () => ({ resolve: (id: string | null | undefined, name?: string | null) => name ?? id ?? null }),
}));

vi.mock('@/pages/useRunResults', () => {
  const data = (best: Record<string, number>, n: number) => ({
    trials: { isLoading: false },
    cards: [],
    items: Array.from({ length: n }, (_, i) => ({ id: 't' + i, status: 'succeeded', is_baseline: false, metrics: best })),
    best: { model_id: 'rf', name: 'rf@auto', metrics: best },
    nameOf: () => 'Random Forest',
  });
  return {
    useRunResults: (id: string) => (id === 'r1' ? data({ Accuracy: 0.8 }, 3) : data({ Accuracy: 0.9 }, 4)),
  };
});

describe('RunsComparePanel', () => {
  const wrap = (ui: React.ReactNode) => (
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
  it('compares the best model of two runs and shows the change', () => {
    render(wrap(<RunsComparePanel runs={[run('r2', 3), run('r1', 2)]} runId="r2" />));
    expect(screen.getByTestId('runs-compare-a')).toHaveTextContent('Run 1 · v2');
    expect(screen.getByTestId('runs-compare-b')).toHaveTextContent('Run 2 · v3');
    expect(screen.getByText(/\+0\.1/)).toBeInTheDocument();
  });
  it('asks for a second run when there is none to compare with', () => {
    render(wrap(<RunsComparePanel runs={[run('r2', 3)]} runId="r2" />));
    expect(screen.getByTestId('runs-compare-empty')).toBeInTheDocument();
  });
});

describe('SaveStatus', () => {
  it('says all is saved when there is nothing outside a version', () => {
    render(<SaveStatus dirty={false} kept state={{ phase: 'idle', at: null }} />);
    expect(screen.getByTestId('save-status')).toHaveTextContent('All changes saved');
  });
  it('says the edits are saved, and when', () => {
    render(<SaveStatus dirty kept state={{ phase: 'saved', at: Date.now() - 3000 }} />);
    expect(screen.getByTestId('save-status')).toHaveTextContent(/^Saved · /);
    expect(screen.getByTestId('save-status')).toHaveAttribute('data-phase', 'saved');
  });
  it('says it is saving, then that only this browser has them when offline', () => {
    const { rerender } = render(<SaveStatus dirty kept state={{ phase: 'saving', at: Date.now() }} />);
    expect(screen.getByTestId('save-status')).toHaveTextContent('Saving…');
    rerender(<SaveStatus dirty kept state={{ phase: 'offline', at: Date.now() }} />);
    expect(screen.getByTestId('save-status')).toHaveTextContent(/offline/);
  });
  it('warns when the browser cannot keep them', () => {
    render(<SaveStatus dirty kept={false} state={{ phase: 'saved', at: Date.now() }} />);
    expect(screen.getByTestId('save-status')).toHaveTextContent('Not saved');
    expect(screen.getByTestId('save-status')).toHaveAttribute('data-phase', 'failed');
  });
});

describe('OtherTabBanner', () => {
  it('offers to bring the other tab’s changes or keep one’s own', () => {
    const load = vi.fn();
    const keep = vi.fn();
    render(<OtherTabBanner canLoad onLoad={load} onKeep={keep} />);
    expect(screen.getByRole('alert')).toHaveTextContent('also changed in another tab');
    fireEvent.click(screen.getByRole('button', { name: /Bring the other tab/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep mine' }));
    expect(load).toHaveBeenCalled();
    expect(keep).toHaveBeenCalled();
  });
  it('only offers to keep when the other tab left nothing', () => {
    render(<OtherTabBanner canLoad={false} onLoad={() => {}} onKeep={() => {}} />);
    expect(screen.queryByRole('button', { name: /Bring the other tab/ })).toBeNull();
    expect(screen.getByRole('alert')).toHaveTextContent('saved or discarded');
  });
});

describe('SaveVersionDialog', () => {
  it('saves with an optional message and says which version it will be', () => {
    const save = vi.fn();
    render(<SaveVersionDialog open pending={false} error={null} nextVersion={4} onClose={() => {}} onSave={save} />);
    fireEvent.change(screen.getByLabelText('Message (optional)'), { target: { value: 'scaled income' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save as v4' }));
    expect(save).toHaveBeenCalledWith('scaled income');
  });
  it('shows what went wrong', () => {
    render(<SaveVersionDialog open pending={false} error="Changed elsewhere" nextVersion={2} onClose={() => {}} onSave={() => {}} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Changed elsewhere');
  });
});

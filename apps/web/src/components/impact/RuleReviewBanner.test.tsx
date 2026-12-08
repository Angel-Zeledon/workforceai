import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Deployment } from '@/api/types';
import { RuleReviewBanner } from './RuleReviewBanner';

const setDeployment = vi.fn();
vi.mock('@/api/decision', () => ({
  decisionApi: { setDeployment: (id: string, on: boolean) => setDeployment(id, on) },
}));

const base = { id: 'd1', run_id: 'r1', trial_id: 't2' } as unknown as Deployment;

function mount(d: Deployment, canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <RuleReviewBanner deployment={d} canWrite={canWrite} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('RuleReviewBanner', () => {
  it('stays hidden unless the rule needs review', () => {
    const { container } = mount({ ...base, decision_rule: { trial_id: 't2', positive_class: 'yes', threshold: 0.5 } });
    expect(container).toBeEmptyDOMElement();
  });

  it('says the rule is off and offers to set the cut-off or turn it off', async () => {
    setDeployment.mockResolvedValue({ enabled: false, decision_rule: null });
    mount({
      ...base,
      decision_rule: {
        trial_id: 't1',
        positive_class: 'yes',
        threshold: 0.5,
        needs_review: 'decision_model_unknown',
        recalibrated_at: '2026-12-07T10:00:00Z',
      },
    });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('link')).toHaveAttribute('href', '/runs/r1/trials/t2?tab=impact');
    await userEvent.setup().click(screen.getByRole('button'));
    await waitFor(() => expect(setDeployment).toHaveBeenCalledWith('d1', false));
  });

  it('read-only roles see the warning without actions', () => {
    mount({ ...base, decision_rule: { trial_id: 't1', positive_class: 'yes', threshold: 0.5, needs_review: 'x' } }, false);
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

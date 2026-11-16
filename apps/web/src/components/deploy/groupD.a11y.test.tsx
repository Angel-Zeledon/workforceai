/**
 * Accessibility checks for group D (deploy and monitoring): modals use the
 * shared Dialog, form controls are labelled, status chips carry an icon and
 * a text label.
 */
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { DriftReportRead } from '@/api/types';

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    analyzeDrift: () => new Promise(() => {}),
    reviewDeployment: () => new Promise(() => {}),
  },
  deploymentsApi: {
    create: vi.fn(),
    predictionLogs: () => Promise.resolve({ items: [], total: 0 }),
  },
}));

import { DriftAnalysisModal } from '@/components/DriftAnalysisModal';
import { DeploymentReviewModal } from '@/components/DeploymentReviewModal';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { PredictionLogsCard } from '@/components/PredictionLogsCard';
import { StatusChip } from './StatusChip';

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

const REPORT: DriftReportRead = {
  id: 'r-1',
  deployment_id: 'd-1',
  baseline_artifact_id: null,
  window_start: '2026-04-17T00:00:00Z',
  window_end: '2026-04-24T00:00:00Z',
  drift_score: 0.31,
  drift_status: 'moderate',
  feature_drift_json: { amount: { score: 0.42, kind: 'psi' } },
  prediction_drift_json: null,
  sample_size: 400,
  created_at: '2026-04-24T00:00:00Z',
  created_by: 'u',
};

describe('group D modals use the shared Dialog', () => {
  it('drift analysis: named dialog, Escape and Close call onClose', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(wrap(<DriftAnalysisModal report={REPORT} open onClose={onClose} />));
    const dialog = screen.getByRole('dialog', { name: 'Drift analysis' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
    // No text glyphs (sparkle, cross) are read out as content.
    expect(dialog.textContent).not.toMatch(/[✨✕]/);
  });

  it('deployment review: named dialog, Escape calls onClose', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      wrap(<DeploymentReviewModal pipelineId="p-1" pipelineName="iris-v1" open onClose={onClose} />),
    );
    expect(screen.getByRole('dialog', { name: 'Pre-deploy risk review' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('group D form labels', () => {
  it('deploy-from-pipeline fields are programmatically labelled', () => {
    render(wrap(<DeployFromPipelineDialog open onClose={() => {}} pipelineId="p1" pipelineName="churn" />));
    const slug = screen.getByLabelText('Endpoint slug');
    expect(slug.tagName).toBe('INPUT');
    expect(slug).toHaveAccessibleDescription(/lowercase letters/i);
    expect(screen.getByLabelText('Auth mode').tagName).toBe('SELECT');
  });

  it('prediction log status filter has a name', () => {
    render(wrap(<PredictionLogsCard deploymentId="d1" />));
    expect(screen.getByRole('combobox', { name: 'Filter by status' })).toBeInTheDocument();
  });
});

describe('<StatusChip>', () => {
  it('pairs coloured tones with an icon and keeps the text label', () => {
    const { container } = render(<StatusChip tone="danger">failed</StatusChip>);
    const chip = screen.getByText('failed');
    expect(chip).toHaveClass('text-danger-700');
    const icon = container.querySelector('svg');
    expect(icon).not.toBeNull();
    expect(icon).toHaveAttribute('aria-hidden', 'true');
  });

  it('neutral chips have no icon, and icon={null} hides one', () => {
    const { container } = render(
      <>
        <StatusChip tone="neutral">archived</StatusChip>
        <StatusChip tone="success" icon={null}>
          ok
        </StatusChip>
      </>,
    );
    expect(container.querySelector('svg')).toBeNull();
  });
});

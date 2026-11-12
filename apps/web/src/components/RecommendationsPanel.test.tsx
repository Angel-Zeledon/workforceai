import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RecommendationsPanel } from './RecommendationsPanel';
import type { RecommendationResponse, StepCard } from '@/api/types';

const recommendationsMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: {
    recommendations: (id: string, opts?: unknown) => recommendationsMock(id, opts),
  },
}));

/** Verbatim engine output. These two `reasoning` strings are copied
 *  character-for-character from the assertions in
 *  `services/api/tests/test_recommendations_api.py` /
 *  `packages/engine/tests/test_recommender.py`, interpolated shape and
 *  all — the test is worthless if it asserts a prettified paraphrase the
 *  product would never actually receive. */
const OUTLIER_REASON =
  'income (184 outliers, 12.3% of rows) — many outliers (threshold 5% of rows); ' +
  'RobustScaler recommended instead of StandardScaler.';
const CONSTANT_REASON =
  'flag_const is constant (only 1 unique value) — carries no predictive signal; ' +
  'dropping it before training is recommended.';

const RESPONSE: RecommendationResponse = {
  data_source_id: 'src-1',
  target_column: 'churn',
  recommendations: [
    {
      rule: 'drop_constant_columns',
      step: {
        id: 'rec-step-1',
        type: 'drop_columns',
        columns: ['flag_const'],
        params: {},
        enabled: true,
      },
      reasoning: CONSTANT_REASON,
    },
    {
      rule: 'robust_scaler_outliers',
      step: {
        id: 'rec-step-2',
        type: 'robust_scaler',
        columns: ['income'],
        params: {},
        enabled: true,
      },
      reasoning: OUTLIER_REASON,
    },
  ],
};

const CATALOG = new Map<string, StepCard>([
  [
    'robust_scaler',
    {
      id: 'robust_scaler',
      name: 'Robust scaler',
      category: 'scaling',
      description: 'Scale using median + IQR.',
      applicable_dtypes: ['numeric'],
      param_schema: [],
      changes_columns: false,
    },
  ],
  [
    'drop_columns',
    {
      id: 'drop_columns',
      name: 'Drop columns',
      category: 'structural',
      description: 'Remove columns entirely.',
      applicable_dtypes: ['any'],
      param_schema: [],
      changes_columns: true,
    },
  ],
]);

function wrap(props: Partial<Parameters<typeof RecommendationsPanel>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <RecommendationsPanel
        dataSourceId="src-1"
        targetColumn="churn"
        catalogById={CATALOG}
        onAccept={vi.fn()}
        onEditColumns={vi.fn()}
        appliedStepIds={[]}
        {...props}
      />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  recommendationsMock.mockResolvedValue(RESPONSE);
});

describe('<RecommendationsPanel>', () => {
  it('renders the engine reason verbatim, plus the step and the columns it targets', async () => {
    render(wrap());

    // The reason, character-for-character. This is the feature.
    expect(await screen.findByText(OUTLIER_REASON)).toBeInTheDocument();
    expect(screen.getByText(CONSTANT_REASON)).toBeInTheDocument();

    // Nothing is clamped away: the rendered text equals the API string.
    const reasons = screen.getAllByTestId('recommendation-reason');
    expect(reasons.map((n) => n.textContent)).toEqual([CONSTANT_REASON, OUTLIER_REASON]);

    // The proposed step and its column scope.
    expect(screen.getByText('Robust scaler')).toBeInTheDocument();
    expect(screen.getByText('Drop columns')).toBeInTheDocument();
    expect(screen.getByText('income')).toBeInTheDocument();
    expect(screen.getByText('flag_const')).toBeInTheDocument();

    // And which column was held out of the rules.
    expect(screen.getByText('churn')).toBeInTheDocument();
  });

  it('queries the endpoint with the data source id and the target column', async () => {
    render(wrap());
    await waitFor(() =>
      expect(recommendationsMock).toHaveBeenCalledWith('src-1', {
        target_column: 'churn',
      }),
    );
  });

  it('Accept hands the engine step dict up unchanged — ready to append to steps_json', async () => {
    const onAccept = vi.fn();
    const user = userEvent.setup();
    render(wrap({ onAccept }));

    await user.click(await screen.findByRole('button', { name: /accept robust scaler/i }));

    expect(onAccept).toHaveBeenCalledTimes(1);
    expect(onAccept).toHaveBeenCalledWith({
      id: 'rec-step-2',
      type: 'robust_scaler',
      columns: ['income'],
      params: {},
      enabled: true,
    });
  });

  it('Edit columns hands the same step up through a separate callback', async () => {
    const onEditColumns = vi.fn();
    const user = userEvent.setup();
    render(wrap({ onEditColumns }));

    await user.click(
      await screen.findByRole('button', { name: /edit columns for robust scaler/i }),
    );
    expect(onEditColumns).toHaveBeenCalledWith(RESPONSE.recommendations[1].step);
  });

  it('Dismiss hides the recommendation client-side without touching the API', async () => {
    const onAccept = vi.fn();
    const user = userEvent.setup();
    render(wrap({ onAccept }));

    await user.click(await screen.findByRole('button', { name: /dismiss robust scaler/i }));

    expect(screen.queryByText(OUTLIER_REASON)).not.toBeInTheDocument();
    // The other one is untouched, and nothing was accepted or re-fetched.
    expect(screen.getByText(CONSTANT_REASON)).toBeInTheDocument();
    expect(onAccept).not.toHaveBeenCalled();
    expect(recommendationsMock).toHaveBeenCalledTimes(1);
  });

  it('says so when every recommendation has been dismissed, and can bring them back', async () => {
    const user = userEvent.setup();
    render(wrap());

    await user.click(await screen.findByRole('button', { name: /dismiss robust scaler/i }));
    await user.click(screen.getByRole('button', { name: /dismiss drop columns/i }));

    expect(screen.getByText(/all 2 recommendations dismissed/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /show dismissed/i }));
    expect(screen.getByText(OUTLIER_REASON)).toBeInTheDocument();
  });

  it('reports "nothing to recommend" as a real answer, not an empty box', async () => {
    recommendationsMock.mockResolvedValue({
      data_source_id: 'src-1',
      target_column: null,
      recommendations: [],
    } satisfies RecommendationResponse);
    render(wrap());

    expect(await screen.findByText(/no transformations recommended/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^accept/i })).not.toBeInTheDocument();
  });

  it('surfaces a failing endpoint instead of pretending there is nothing to recommend', async () => {
    recommendationsMock.mockRejectedValue(new Error('500: profile blew up'));
    render(wrap());

    expect(await screen.findByText(/could not load recommendations/i)).toHaveTextContent(
      '500: profile blew up',
    );
    // Crucially NOT the clean-dataset message.
    expect(screen.queryByText(/no transformations recommended/i)).not.toBeInTheDocument();
  });

  it('shows a loading state while the profile is being computed', () => {
    let resolve: ((v: RecommendationResponse) => void) | undefined;
    recommendationsMock.mockReturnValue(
      new Promise<RecommendationResponse>((r) => {
        resolve = r;
      }),
    );
    render(wrap());

    expect(screen.getByText(/analysing the dataset/i)).toBeInTheDocument();
    resolve?.(RESPONSE);
  });

  it('does not call the endpoint at all when the spec has no data source', () => {
    render(wrap({ dataSourceId: null }));

    expect(recommendationsMock).not.toHaveBeenCalled();
    expect(screen.getByText(/nothing to analyse/i)).toBeInTheDocument();
  });

  it('marks an already-applied recommendation as Added and disables its actions', async () => {
    render(wrap({ appliedStepIds: ['rec-step-2'] }));

    await screen.findByText(OUTLIER_REASON);
    expect(screen.getByText('Added')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /accept robust scaler/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /edit columns for robust scaler/i })).not.toBeInTheDocument();
    // The other recommendation is still actionable.
    expect(screen.getByRole('button', { name: /accept drop columns/i })).toBeEnabled();
  });
});

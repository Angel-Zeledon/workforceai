import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { KEY_CHART_COUNT, keyChartKinds } from './chartKinds';
import { ModelKeyCharts } from './ModelKeyCharts';

vi.mock('./TrialChart', () => ({
  TrialChart: ({ kind }: { kind: string }) => <div data-testid="chart">{kind}</div>,
}));

describe('keyChartKinds', () => {
  it('keeps the grid order and only what the model can draw', () => {
    expect(keyChartKinds('classification', ['roc_curve', 'confusion_matrix', 'class_distribution'])).toEqual([
      'confusion_matrix',
      'roc_curve',
    ]);
  });

  it(`draws at most ${KEY_CHART_COUNT} up front`, () => {
    const all = ['confusion_matrix', 'roc_curve', 'pr_curve', 'feature_importance', 'calibration_curve'];
    expect(keyChartKinds('classification', all)).toHaveLength(KEY_CHART_COUNT);
  });

  it('has nothing for a task without charts', () => {
    expect(keyChartKinds(undefined, [])).toEqual([]);
  });
});

describe('ModelKeyCharts', () => {
  it('draws the main charts right away and offers the rest', () => {
    const onSeeAll = vi.fn();
    const available = [
      'confusion_matrix',
      'roc_curve',
      'pr_curve',
      'feature_importance',
      'calibration_curve',
      'threshold_curve',
    ];
    render(
      <ModelKeyCharts
        runId="r"
        trialId="t"
        task="regression"
        availablePlots={['prediction_error', 'residuals']}
        model="Ridge"
        onSeeAll={onSeeAll}
      />,
    );
    expect(screen.getAllByTestId('chart').map((n) => n.textContent)).toEqual(['prediction_error', 'residuals']);
    expect(screen.queryByRole('button')).toBeNull();

    render(
      <ModelKeyCharts runId="r" trialId="t" task="classification" availablePlots={available} model="RF" onSeeAll={onSeeAll} />,
    );
    fireEvent.click(screen.getByRole('button'));
    expect(onSeeAll).toHaveBeenCalledOnce();
  });

  it('renders nothing when the model has no charts', () => {
    const { container } = render(
      <ModelKeyCharts runId="r" trialId="t" task="unknown" availablePlots={[]} model="X" onSeeAll={() => {}} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

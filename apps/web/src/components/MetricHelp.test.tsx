import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { en } from '@/i18n/resources';
import { MetricHelp } from './MetricHelp';
import { metricHelpId } from './MetricHelp.helpers';

describe('MetricHelp', () => {
  it('maps the engine metric names to their definition', () => {
    expect(metricHelpId('Prec.')).toBe('terms.precision');
    expect(metricHelpId('Calinski-Harabasz')).toBe('terms.calinski_harabasz');
    expect(metricHelpId('TT (Sec)')).toBe('runs.trainingTime');
    expect(metricHelpId('R2')).toBe('terms.r2');
    expect(metricHelpId('my_custom_metric')).toBeNull();
  });

  it('every mapped definition exists', () => {
    const help = en.help as Record<string, Record<string, unknown>>;
    for (const name of ['Accuracy', 'AUC', 'Recall', 'Prec.', 'F1', 'Kappa', 'MCC', 'MAE', 'MSE', 'RMSE', 'R2', 'RMSLE', 'MAPE', 'Silhouette', 'Davies-Bouldin', 'MASE', 'RMSSE']) {
      const [area, key] = metricHelpId(name)!.split('.') as [string, string];
      expect(help[area]?.[key], name).toBeTruthy();
    }
  });

  it('renders a "?" for known metrics and nothing for unknown ones', () => {
    const { container, rerender } = render(<MetricHelp metric="RMSE" />);
    expect(screen.getByRole('button', { name: /about rmse/i })).toBeInTheDocument();
    rerender(<MetricHelp metric="something_else" />);
    expect(container).toBeEmptyDOMElement();
  });
});

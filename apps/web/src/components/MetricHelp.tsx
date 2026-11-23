import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

/** Engine metric name ("Prec.", "Calinski-Harabasz") to its `help.terms` entry. */
const METRIC_TERMS: Record<string, HelpId> = {
  accuracy: 'terms.accuracy',
  auc: 'terms.auc',
  roc_auc: 'terms.auc',
  recall: 'terms.recall',
  prec: 'terms.precision',
  precision: 'terms.precision',
  f1: 'terms.f1',
  kappa: 'terms.kappa',
  mcc: 'terms.mcc',
  log_loss: 'terms.log_loss',
  logloss: 'terms.log_loss',
  mae: 'terms.mae',
  mse: 'terms.mse',
  rmse: 'terms.rmse',
  r2: 'terms.r2',
  rmsle: 'terms.rmsle',
  mape: 'terms.mape',
  smape: 'terms.smape',
  mase: 'terms.mase',
  silhouette: 'terms.silhouette',
  calinski_harabasz: 'terms.calinski_harabasz',
  davies_bouldin: 'terms.davies_bouldin',
  tt_sec: 'runs.trainingTime',
};

export function metricSlugOf(metric: string): string {
  return metric
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

export function metricHelpId(metric: string): HelpId | null {
  return METRIC_TERMS[metricSlugOf(metric)] ?? null;
}

/** The "?" for a metric column or tile; nothing for metrics we have no definition for. */
export function MetricHelp({ metric }: { metric: string }) {
  const id = metricHelpId(metric);
  return id ? <HelpTip id={id} /> : null;
}

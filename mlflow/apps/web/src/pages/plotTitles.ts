/**
 * Display titles of the API's plot kinds, as `runs` catalogue keys. Shared by
 * ModelCard and TrialDetail; an unknown kind is shown by its id.
 */
const PLOT_TITLE_KEYS = {
  confusion_matrix: 'plotTitles.confusion_matrix',
  roc_curve: 'plotTitles.roc_curve',
  pr_curve: 'plotTitles.pr_curve',
  calibration_curve: 'plotTitles.calibration_curve',
  threshold_curve: 'plotTitles.threshold_curve',
  lift_curve: 'plotTitles.lift_curve',
  gain_curve: 'plotTitles.gain_curve',
  class_distribution: 'plotTitles.class_distribution',
  feature_importance: 'plotTitles.feature_importance',
  permutation_importance: 'plotTitles.permutation_importance',
  residuals: 'plotTitles.residuals',
  residuals_distribution: 'plotTitles.residuals_distribution',
  prediction_error: 'plotTitles.prediction_error',
  learning_curve: 'plotTitles.learning_curve',
  cluster_distribution: 'plotTitles.cluster_distribution',
  elbow_curve: 'plotTitles.elbow_curve',
  silhouette_curve: 'plotTitles.silhouette_curve',
  silhouette_plot: 'plotTitles.silhouette_plot',
  embedding_2d: 'plotTitles.embedding_2d',
  score_distribution: 'plotTitles.score_distribution',
  anomaly_map: 'plotTitles.anomaly_map',
  forecast: 'plotTitles.forecast',
  decomposition: 'plotTitles.decomposition',
  acf: 'plotTitles.acf',
  pacf: 'plotTitles.pacf',
  residual_diagnostics: 'plotTitles.residual_diagnostics',
} as const;

export type PlotTitleKey = (typeof PLOT_TITLE_KEYS)[keyof typeof PLOT_TITLE_KEYS];

/** Catalogue key for a plot kind's title, or null when the kind is unknown. */
export function plotTitleKey(kind: string): PlotTitleKey | null {
  return (PLOT_TITLE_KEYS as Record<string, PlotTitleKey | undefined>)[kind] ?? null;
}

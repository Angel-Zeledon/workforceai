const TASK_LABEL: Record<string, string> = {
  classification: 'Classification',
  regression: 'Regression',
  clustering: 'Clustering',
  anomaly: 'Anomaly detection',
  time_series: 'Time series',
};

export function taskLabel(task: string): string {
  return TASK_LABEL[task] ?? task;
}

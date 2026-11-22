import {
  BarChart3,
  Database,
  FileUp,
  GitBranch,
  Layers,
  Rocket,
  ServerCog,
  SlidersHorizontal,
  Trophy,
  Package,
  Workflow,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

const ITEMS: ReadonlyArray<{ icon: LucideIcon; title: string; body: string }> = [
  {
    icon: FileUp,
    title: 'Upload your files',
    body: 'Bring CSV, Excel or Parquet files straight into a project.',
  },
  {
    icon: Database,
    title: 'Connect your databases',
    body: 'PostgreSQL, MySQL, SQL Server, Oracle, BigQuery or Snowflake.',
  },
  {
    icon: BarChart3,
    title: 'Automatic dataset profile',
    body: 'Column types, missing values, distributions, correlations and outliers.',
  },
  {
    icon: Layers,
    title: 'Per-column transformations',
    body: 'Scaling, encoding, imputation, PCA and more, chosen column by column.',
  },
  {
    icon: Workflow,
    title: 'Every algorithm of the engine',
    body: 'Classification, regression, clustering, anomaly detection and time series, discovered automatically.',
  },
  {
    icon: SlidersHorizontal,
    title: 'Every hyperparameter editable',
    body: 'Tune each one by hand, or use automatic defaults.',
  },
  {
    icon: Trophy,
    title: 'Train several, compare on a leaderboard',
    body: 'Run multiple algorithms at once and rank them side by side.',
  },
  {
    icon: GitBranch,
    title: 'Versioned pipelines',
    body: 'Every change to a pipeline is kept as a version you can return to.',
  },
  {
    icon: Package,
    title: 'Export anywhere',
    body: 'As a scikit-learn pipeline, a Python script, a Jupyter notebook or ONNX.',
  },
  {
    icon: Rocket,
    title: 'Deploy as a REST endpoint',
    body: 'Serve a trained model over HTTP.',
  },
  {
    icon: ServerCog,
    title: 'Self-hosted and private',
    body: 'Your data stays on your servers.',
  },
];

export function Features() {
  return (
    <section id="features" className="scroll-mt-16 bg-canvas py-16 md:py-20">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            Features
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            Everything the workflow needs.
          </h2>
        </div>
        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {ITEMS.map((it) => (
            <div
              key={it.title}
              className="rounded-xl border border-line bg-surface p-6 shadow-sm"
            >
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-[9px] bg-accent-50 text-accent-600">
                <it.icon className="h-5 w-5" aria-hidden />
              </span>
              <h3 className="mt-4 text-base font-semibold text-ink-900">{it.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-600">{it.body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

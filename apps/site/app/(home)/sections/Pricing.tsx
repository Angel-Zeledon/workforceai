import { ArrowRight, Check, PlayCircle } from 'lucide-react';

import { DEMO_URL, LICENSE_PRICE, SALES_EMAIL, SALES_URL } from '@/lib/app-url';

const INCLUDED = [
  'Upload files or connect PostgreSQL, MySQL, SQL Server, Oracle, BigQuery or Snowflake',
  'Automatic dataset profile',
  'Per-column transformations',
  'Classification, regression, clustering, anomaly detection and time series',
  'Every hyperparameter editable, with a leaderboard to compare runs',
  'Versioned pipelines',
  'Export as scikit-learn, Python script, notebook or ONNX',
  'Deploy models as a REST endpoint',
  'Self-hosted: your data stays on your servers',
] as const;

export function Pricing() {
  return (
    <section id="pricing" className="scroll-mt-16 border-t border-ink-100 bg-surface py-16 md:py-20">
      <div className="mx-auto max-w-4xl px-4 sm:px-6">
        <div className="text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            Pricing
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            One license. The whole platform.
          </h2>
        </div>
        <div className="mt-10 grid gap-8 rounded-2xl border border-line bg-surface p-6 shadow-sm md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:p-10">
          <div className="flex flex-col">
            <div className="text-sm font-medium text-ink-500">Platform license</div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-5xl font-semibold tracking-tight text-ink-900">
                {LICENSE_PRICE}
              </span>
              <span className="text-sm text-ink-500">USD</span>
            </div>
            <p className="mt-3 text-sm text-ink-600">
              Contact our sales team to purchase your license.
            </p>
            <a
              href={SALES_URL}
              className="mt-6 inline-flex items-center justify-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              Contact sales
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <a
              href={DEMO_URL}
              className="mt-3 inline-flex items-center justify-center gap-2 rounded-[9px] border border-ink-200 bg-surface px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
            >
              <PlayCircle className="h-4 w-4" aria-hidden />
              Try the demo first
            </a>
            <a href={SALES_URL} className="mt-3 text-center text-xs text-ink-500 hover:text-ink-700">
              {SALES_EMAIL}
            </a>
          </div>
          <ul className="space-y-3 text-sm text-ink-700">
            {INCLUDED.map((item) => (
              <li key={item} className="flex gap-3">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

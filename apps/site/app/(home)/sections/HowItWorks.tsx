import { Database, GitCompareArrows, Layers, SlidersHorizontal } from 'lucide-react';

const STEPS = [
  {
    icon: Database,
    title: 'Connect your data',
    body: 'Upload a file or connect a database, then review the automatic dataset profile.',
  },
  {
    icon: Layers,
    title: 'Transform each column',
    body: 'Choose scaling, encoding, imputation and more, column by column.',
  },
  {
    icon: SlidersHorizontal,
    title: 'Pick and tune algorithms',
    body: 'Select any algorithms and edit every hyperparameter, or keep the defaults.',
  },
  {
    icon: GitCompareArrows,
    title: 'Compare, version and export',
    body: 'Rank results on a leaderboard, keep versions, and export or deploy.',
  },
] as const;

export function HowItWorks() {
  return (
    <section className="border-y border-ink-100 bg-white py-16 md:py-24">
      <div className="mx-auto max-w-6xl px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            How it works
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            From dataset to model in four steps.
          </h2>
        </div>
        <ol className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map((step, i) => (
            <li
              key={step.title}
              className="rounded-xl border border-[#ececef] bg-white p-6 shadow-sm"
            >
              <div className="flex items-center justify-between">
                <span className="inline-flex h-10 w-10 items-center justify-center rounded-[9px] bg-accent-50 text-accent-600">
                  <step.icon className="h-5 w-5" aria-hidden />
                </span>
                <span className="font-mono text-sm text-ink-400">0{i + 1}</span>
              </div>
              <h3 className="mt-4 text-base font-semibold text-ink-900">{step.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-600">{step.body}</p>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

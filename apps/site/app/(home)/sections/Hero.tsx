import { ArrowRight, PlayCircle } from 'lucide-react';

import { DEMO_URL, LOGIN_URL, SALES_URL } from '@/lib/app-url';

import { NetworkCanvas } from './NetworkCanvas';

export function Hero() {
  return (
    <section className="relative overflow-hidden bg-canvas">
      <div
        aria-hidden
        className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgb(var(--surface))_0%,rgb(var(--canvas))_100%)]"
      />
      <NetworkCanvas />
      <div className="relative mx-auto max-w-6xl px-4 pb-16 pt-16 sm:px-6 md:pb-24 md:pt-24">
        <div className="mx-auto max-w-3xl text-center">
          <h1 className="text-balance text-4xl font-semibold tracking-tight text-ink-900 sm:text-5xl md:text-6xl">
            Machine learning,{' '}
            <span className="bg-gradient-to-br from-accent-600 to-cyan-500 bg-clip-text text-transparent">
              built visually.
            </span>
          </h1>
          <p className="mt-6 text-pretty text-lg text-ink-600 md:text-xl">
            Connect a dataset, decide how every column is transformed, train any algorithm
            you want — and compare, version and export the results. No code required.
          </p>
          <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <a
              href={SALES_URL}
              className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              Contact sales
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <a
              href={DEMO_URL}
              className="inline-flex items-center gap-2 rounded-[9px] border border-accent-200 bg-surface px-5 py-3 text-sm font-medium text-accent-700 transition-colors hover:border-accent-300 hover:bg-accent-50"
            >
              <PlayCircle className="h-4 w-4" aria-hidden />
              Try the demo
            </a>
            <a
              href="#pricing"
              className="inline-flex items-center gap-2 rounded-[9px] border border-ink-200 bg-surface px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
            >
              See pricing
            </a>
          </div>
          <p className="mt-4 text-xs text-ink-500">
            Already a customer?{' '}
            <a href={LOGIN_URL} className="font-medium text-accent-600 hover:text-accent-700">
              Sign in
            </a>
          </p>
        </div>
      </div>
    </section>
  );
}

import { ArrowRight, Sparkles } from 'lucide-react';

import { APP_URL } from '@/lib/app-url';

import { NetworkCanvas } from './NetworkCanvas';

export function Hero() {
  return (
    <section className="relative overflow-hidden bg-[#f7f7f8]">
      <div
        aria-hidden
        className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,#ffffff_0%,#f4f6fb_100%)]"
      />
      <NetworkCanvas />
      <div className="relative mx-auto max-w-6xl px-6 pb-24 pt-20 md:pb-32 md:pt-32">
        <div className="mx-auto max-w-3xl text-center">
          <span className="inline-flex items-center gap-2 rounded-full border border-accent-200 bg-accent-50 px-3 py-1 text-xs font-medium text-accent-700">
            <Sparkles className="h-3.5 w-3.5" aria-hidden />
            Open source · Self-hosted
          </span>
          <h1 className="mt-6 text-balance text-4xl font-semibold tracking-tight text-ink-900 sm:text-5xl md:text-6xl">
            Machine learning,{' '}
            <span className="bg-gradient-to-br from-accent-600 to-cyan-500 bg-clip-text text-transparent">
              built visually.
            </span>
          </h1>
          <p className="mt-6 text-pretty text-lg text-ink-600 md:text-xl">
            Connect a dataset, decide how every column is transformed, train any algorithm
            you want — and compare, version and export the results. No code required.
          </p>
          <div className="mt-10 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <a
              href={`${APP_URL}/signup`}
              className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              Get started
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <a
              href={`${APP_URL}/login`}
              className="inline-flex items-center gap-2 rounded-[9px] border border-ink-200 bg-white px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
            >
              Sign in
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}

import { ArrowRight } from 'lucide-react';

import { APP_URL } from '@/lib/app-url';

export function FinalCta() {
  return (
    <section className="px-6 py-16 md:py-24">
      <div className="mx-auto max-w-5xl rounded-2xl bg-[linear-gradient(135deg,#2563eb,#06b6d4)] px-6 py-14 text-center text-white md:py-20">
        <h2 className="text-3xl font-semibold tracking-tight md:text-4xl">
          Build your first pipeline today.
        </h2>
        <p className="mx-auto mt-4 max-w-xl text-white/90">
          Open source and self-hosted. Your data stays on your servers.
        </p>
        <a
          href={`${APP_URL}/signup`}
          className="mt-8 inline-flex items-center gap-2 rounded-[9px] bg-white px-5 py-3 text-sm font-medium text-accent-700 shadow-sm transition-colors hover:bg-accent-50"
        >
          Get started
          <ArrowRight className="h-4 w-4" aria-hidden />
        </a>
      </div>
    </section>
  );
}

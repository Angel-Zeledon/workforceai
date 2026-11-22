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

import { homeCopy } from '@/lib/home-copy';
import type { Locale } from '@/lib/i18n';

const ICONS: LucideIcon[] = [
  FileUp,
  Database,
  BarChart3,
  Layers,
  Workflow,
  SlidersHorizontal,
  Trophy,
  GitBranch,
  Package,
  Rocket,
  ServerCog,
];

export function Features({ locale }: { locale: Locale }) {
  const c = homeCopy(locale).features;
  return (
    <section id="features" className="scroll-mt-16 bg-canvas py-16 md:py-20">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            {c.eyebrow}
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            {c.title}
          </h2>
        </div>
        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {c.items.map(([title, body], i) => {
            const Icon = ICONS[i];
            return (
            <div
              key={title}
              className="rounded-xl border border-line bg-surface p-6 shadow-sm"
            >
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-[9px] bg-accent-50 text-accent-600">
                <Icon className="h-5 w-5" aria-hidden />
              </span>
              <h3 className="mt-4 text-base font-semibold text-ink-900">{title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-600">{body}</p>
            </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

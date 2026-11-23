'use client';

/** Client widgets that read the reader's local progress. */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { Check, CircleCheck, Circle, Menu, X } from 'lucide-react';

import { updateLesson, useProgress } from '@/lib/progress';
import type { ModuleView } from '@/lib/curriculum';

export function DoneButton({ slug, markLabel, doneLabel }: { slug: string; markLabel: string; doneLabel: string }) {
  const progress = useProgress();
  const done = !!progress[slug]?.done;
  return (
    <button
      type="button"
      onClick={() => updateLesson(slug, { done: !done })}
      aria-pressed={done}
      className={
        done
          ? 'inline-flex items-center gap-1.5 rounded-[9px] border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-sm font-medium text-emerald-700'
          : 'inline-flex items-center gap-1.5 rounded-[9px] border border-line px-3 py-1.5 text-sm text-ink-700 hover:border-ink-300'
      }
    >
      {done ? <CircleCheck className="h-4 w-4" aria-hidden /> : <Circle className="h-4 w-4" aria-hidden />}
      {done ? doneLabel : markLabel}
    </button>
  );
}

/** "3 of 5 done" bar for a module card: informative, shown once there is any progress. */
export function ModuleProgress({ slugs, template }: { slugs: string[]; template: string }) {
  const progress = useProgress();
  const n = slugs.filter((s) => progress[s]?.done).length;
  const pct = slugs.length ? Math.round((n / slugs.length) * 100) : 0;
  if (n === 0) return null;
  return (
    <div className="mt-3">
      <div className="h-1 overflow-hidden rounded-full bg-ink-100" aria-hidden>
        <div className="h-full rounded-full bg-accent-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1.5 text-xs text-ink-500">{template.replace('{n}', String(n)).replace('{m}', String(slugs.length))}</p>
    </div>
  );
}

/** Lesson list with done marks (module page and sidebar). */
export function LessonList({ module, current }: { module: ModuleView; current?: string }) {
  const progress = useProgress();
  return (
    <ol className="space-y-px">
      {module.lessons.map((l, i) => {
        const active = l.slug === current;
        const done = !!progress[l.slug]?.done;
        return (
          <li key={l.slug}>
            <Link
              href={l.href}
              aria-current={active ? 'page' : undefined}
              className={`flex items-start gap-2 rounded-lg px-2 py-1.5 text-[13px] leading-5 transition-colors ${
                active ? 'bg-accent-50 font-medium text-accent-700' : 'text-ink-600 hover:bg-ink-100 hover:text-ink-900'
              }`}
            >
              <span className="mt-px flex h-4 w-4 shrink-0 items-center justify-center">
                {done ? (
                  <Check className="h-3.5 w-3.5 text-emerald-600" aria-label="done" />
                ) : (
                  <span className="text-[11px] tabular-nums text-ink-400">{i + 1}</span>
                )}
              </span>
              <span>{l.title}</span>
            </Link>
          </li>
        );
      })}
    </ol>
  );
}

/** Lesson navigation: current module expanded, other modules as links. Drawer under 1024px. */
export function LessonSidebar({
  modules,
  currentModule,
  currentLesson,
  labels,
}: {
  modules: ModuleView[];
  currentModule: string;
  currentLesson?: string;
  labels: { menu: string; close: string; allModules: string; homeHref: string };
}) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  useEffect(() => setOpen(false), [pathname]);

  const body = (
    <nav aria-label={labels.menu} className="space-y-5">
      <Link href={labels.homeHref} className="block px-2 text-[11px] font-semibold uppercase tracking-wider text-ink-400 hover:text-ink-900">
        {labels.allModules}
      </Link>
      {modules.map((m) =>
        m.slug === currentModule ? (
          <div key={m.slug}>
            <Link href={m.href} className="block px-2 text-sm font-semibold text-ink-900">
              {m.title}
            </Link>
            <div className="mt-1.5">
              <LessonList module={m} current={currentLesson} />
            </div>
          </div>
        ) : null,
      )}
      <ul className="space-y-px border-t border-line pt-4">
        {modules
          .filter((m) => m.slug !== currentModule)
          .map((m) => (
            <li key={m.slug}>
              <Link href={m.href} className="block rounded-lg px-2 py-1 text-[13px] text-ink-600 hover:bg-ink-100 hover:text-ink-900">
                {m.title}
              </Link>
            </li>
          ))}
      </ul>
    </nav>
  );

  return (
    <>
      <div className="sticky top-16 z-30 -mx-4 flex items-center border-b border-line bg-surface/90 px-4 py-2 backdrop-blur lg:hidden">
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-expanded={open}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm text-ink-700"
        >
          <Menu className="h-4 w-4" aria-hidden />
          {labels.menu}
        </button>
      </div>
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label={labels.menu}>
          <button type="button" className="absolute inset-0 bg-ink-950/30" aria-label={labels.close} onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[85%] max-w-xs overflow-y-auto bg-surface p-4 shadow-xl">
            <div className="mb-3 flex justify-end">
              <button type="button" onClick={() => setOpen(false)} className="rounded-md p-1 text-ink-500 hover:bg-ink-100" aria-label={labels.close}>
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
            {body}
          </div>
        </div>
      )}
      <aside className="sticky top-16 hidden h-[calc(100vh-4rem)] w-60 shrink-0 overflow-y-auto border-r border-line py-6 pr-4 lg:block">
        {body}
      </aside>
    </>
  );
}

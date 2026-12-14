'use client';

/**
 * Docs navigation: sticky sidebar on desktop, a "Menu" bar with a drawer
 * under 1024px. The list is server-rendered (crawlable); the client only
 * highlights the active page and toggles the drawer.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { Menu, X } from 'lucide-react';

import { DocsSearch } from '@/components/docs/DocsSearch';
import type { Locale } from '@/lib/i18n';
import { localePrefix, t } from '@/lib/i18n';
import type { NavSection } from '@/lib/docs/content';
import type { DocsProduct } from '@/lib/docs/nav';

function norm(p: string | null): string {
  if (!p) return '/';
  return p.endsWith('/') ? p : `${p}/`;
}

/** Product whose docs the current path belongs to (Office lives under /docs/office/). */
function productOfPath(pathname: string): DocsProduct {
  return /^(\/es)?\/docs\/office(\/|$)/.test(pathname) ? 'office' : 'labs';
}

/** Switch between the two products' documentation (Office / Labs). */
function ProductSwitch({ product, locale }: { product: DocsProduct; locale: Locale }) {
  const d = t(locale);
  const tabs: { id: DocsProduct; label: string; href: string }[] = [
    { id: 'office', label: d.office, href: `${localePrefix(locale)}/docs/office/` },
    { id: 'labs', label: d.labs, href: `${localePrefix(locale)}/docs/` },
  ];
  return (
    <div role="tablist" aria-label={d.docsProduct} className="grid grid-cols-2 gap-1 rounded-[10px] border border-line bg-canvas p-1">
      {tabs.map((tab) => (
        <Link
          key={tab.id}
          href={tab.href}
          role="tab"
          aria-selected={product === tab.id}
          className={
            product === tab.id
              ? 'rounded-lg bg-surface px-2 py-1.5 text-center text-[13px] font-semibold text-accent-700 shadow-sm'
              : 'rounded-lg px-2 py-1.5 text-center text-[13px] text-ink-600 transition-colors hover:text-ink-900'
          }
        >
          {tab.label}
        </Link>
      ))}
    </div>
  );
}

function NavList({ sections, pathname, onNavigate }: { sections: NavSection[]; pathname: string; onNavigate?: () => void }) {
  return (
    <nav className="space-y-6" aria-label="Docs">
      {sections.map((section) => (
        <div key={section.id}>
          <div className="px-2 text-[11px] font-semibold uppercase tracking-wider text-ink-400">{section.title}</div>
          <ul className="mt-1.5 space-y-px">
            {section.items.map((item) => {
              const active = pathname === item.href;
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    onClick={onNavigate}
                    aria-current={active ? 'page' : undefined}
                    className={
                      active
                        ? 'block rounded-lg bg-accent-50 px-2 py-1.5 text-[13px] font-medium text-accent-700'
                        : 'block rounded-lg px-2 py-1.5 text-[13px] text-ink-600 transition-colors hover:bg-ink-100 hover:text-ink-900'
                    }
                  >
                    {item.title}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export function DocsSidebar({ sections, locale }: { sections: NavSection[]; locale: Locale }) {
  const pathname = norm(usePathname());
  const product = productOfPath(pathname);
  const visible = sections.filter((s) => s.product === product);
  const [open, setOpen] = useState(false);
  const d = t(locale);
  const asideRef = useRef<HTMLElement>(null);

  // Keep the current page visible in the (scrollable) desktop sidebar.
  useEffect(() => {
    const aside = asideRef.current;
    const el = aside?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!aside || !el) return;
    const a = aside.getBoundingClientRect();
    const r = el.getBoundingClientRect();
    if (r.top < a.top + 80 || r.bottom > a.bottom - 40) aside.scrollTop += r.top - a.top - a.height / 3;
  }, [pathname]);

  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  return (
    <>
      {/* Mobile bar */}
      <div className="sticky top-16 z-30 -mx-4 print:hidden flex items-center gap-2 border-b border-line bg-surface/90 px-4 py-2 backdrop-blur lg:hidden">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-sm text-ink-700"
          aria-expanded={open}
        >
          <Menu className="h-4 w-4" aria-hidden />
          {d.menu}
        </button>
        <div className="min-w-0 flex-1">
          <DocsSearch locale={locale} compact />
        </div>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label={d.documentation}>
          <button type="button" className="absolute inset-0 bg-ink-950/30" aria-label={d.close} onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[85%] max-w-xs overflow-y-auto bg-surface p-4 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <span className="text-sm font-semibold text-ink-900">{d.documentation}</span>
              <button type="button" onClick={() => setOpen(false)} className="rounded-md p-1 text-ink-500 hover:bg-ink-100" aria-label={d.close}>
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
            <div className="mb-4">
              <ProductSwitch product={product} locale={locale} />
            </div>
            <NavList sections={visible} pathname={pathname} onNavigate={() => setOpen(false)} />
          </div>
        </div>
      )}

      {/* Desktop sidebar */}
      <aside ref={asideRef} className="docs-scroll sticky top-16 hidden h-[calc(100vh-4rem)] w-60 shrink-0 overflow-y-auto border-r border-line py-6 pr-4 lg:block print:!hidden">
        <div className="mb-5 print:hidden">
          <DocsSearch locale={locale} />
        </div>
        <div className="mb-5 print:hidden">
          <ProductSwitch product={product} locale={locale} />
        </div>
        <NavList sections={visible} pathname={pathname} />
      </aside>
    </>
  );
}

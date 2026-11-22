/**
 * Sticky top header: wordmark, section links, sign-in for existing
 * customers and the primary "Contact sales" action.
 */
import Link from 'next/link';
import { ArrowRight } from 'lucide-react';

import { Wordmark } from '@/components/Wordmark';
import { LOGIN_URL } from '@/lib/app-url';

const NAV = [
  { href: '/#product', label: 'Product' },
  { href: '/#features', label: 'Features' },
  { href: '/#pricing', label: 'Pricing' },
  { href: '/#faq', label: 'FAQ' },
  { href: '/#contact', label: 'Contact' },
] as const;

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-ink-100 bg-surface/80 backdrop-blur supports-[backdrop-filter]:bg-surface/60">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        <div className="flex items-center gap-8">
          <Link href="/" aria-label="mlflow home">
            <Wordmark />
          </Link>
          <nav className="hidden items-center gap-6 text-sm md:flex">
            {NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className="text-ink-600 transition-colors hover:text-ink-900"
              >
                {item.label}
              </Link>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <a
            href={LOGIN_URL}
            className="text-sm text-ink-600 transition-colors hover:text-ink-900"
          >
            Sign in
          </a>
          <a
            href="/#contact"
            className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
          >
            Contact sales
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </a>
        </div>
      </div>
    </header>
  );
}

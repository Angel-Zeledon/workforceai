/** Compact footer. */
import Link from 'next/link';

import { Wordmark } from '@/components/Wordmark';
import { APP_URL, LOGIN_URL, SALES_EMAIL, SALES_URL } from '@/lib/app-url';

const LINKS = [
  { href: '/#pricing', label: 'Pricing' },
  { href: '/#contact', label: 'Contact' },
  { href: SALES_URL, label: SALES_EMAIL },
  { href: LOGIN_URL, label: 'Sign in' },
  { href: `${APP_URL}/legal/terms`, label: 'Terms' },
  { href: `${APP_URL}/legal/privacy`, label: 'Privacy' },
  { href: `${APP_URL}/legal/cookies`, label: 'Cookies' },
] as const;

export function SiteFooter() {
  return (
    <footer className="border-t border-ink-100 bg-ink-50/50">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6 md:flex-row md:items-center md:justify-between">
        <div>
          <Wordmark />
          <p className="mt-2 text-sm text-ink-500">Machine learning, built visually.</p>
        </div>
        <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {LINKS.map((l) => (
            <li key={l.label}>
              <Link href={l.href} className="text-ink-700 transition-colors hover:text-accent-600">
                {l.label}
              </Link>
            </li>
          ))}
        </ul>
      </div>
      <div className="border-t border-ink-100 py-4 text-center text-xs text-ink-500">
        &copy; {new Date().getFullYear()} mlflow. All rights reserved.
      </div>
    </footer>
  );
}

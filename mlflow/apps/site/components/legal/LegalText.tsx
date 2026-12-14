/**
 * Inline text of a legal document: {{entityKey}} -> value of lib/legal-entity.ts, **bold**, [text](href).
 * Root-relative hrefs that start with /legal or /docs get the locale prefix.
 */
import Link from 'next/link';
import type { ReactNode } from 'react';

import { entityValue, isPlaceholder } from '@/lib/legal-entity';
import { localePrefix, type Locale } from '@/lib/i18n';

const TOKEN = /(`[^`]+`|\{\{[A-Za-z]+\}\}|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;

export function LegalText({ text, locale }: { text: string; locale: Locale }): ReactNode {
  return text.split(TOKEN).map((part, i) => {
    if (part.startsWith('`') && part.length > 2) {
      return (
        <code key={i} className="rounded bg-ink-50 px-1 py-0.5 font-mono text-[11px]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith('{{')) {
      const v = entityValue(part.slice(2, -2), locale);
      if (v.includes('@') && !/\s/.test(v)) {
        return (
          <a key={i} href={`mailto:${v}`} className="text-accent-700 underline">
            {v}
          </a>
        );
      }
      // A marker shows up highlighted in development; strict builds refuse to publish one.
      return isPlaceholder(v) ? (
        <mark key={i} className="bg-amber-200 px-1">
          {v}
        </mark>
      ) : (
        v
      );
    }
    if (part.startsWith('**')) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const m = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    if (m) {
      const [, label, href] = m;
      if (/^\/(legal|docs)/.test(href)) {
        return (
          <Link key={i} href={`${localePrefix(locale)}${href}`} className="text-accent-700 underline">
            {label}
          </Link>
        );
      }
      return (
        <a key={i} href={href} className="text-accent-700 underline">
          {label}
        </a>
      );
    }
    return part;
  });
}

'use client';

/**
 * Client-side docs search over the static index generated at build time
 * (`/search/docs-<locale>.json`, see app/search/[file]/route.ts). Loaded on
 * first open; Ctrl/Cmd+K opens it. No search service, no dependency.
 */
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FileText, Search, X } from 'lucide-react';

import type { Locale } from '@/lib/i18n';
import { t } from '@/lib/i18n';
import type { SearchEntry } from '@/lib/docs/search';

function tokens(q: string): string[] {
  return q
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .split(/[^a-z0-9_-]+/)
    .filter((w) => w.length > 1);
}

function fold(s: string): string {
  return s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
}

interface Hit {
  entry: SearchEntry;
  score: number;
  heading?: SearchEntry['headings'][number];
}

function rank(index: SearchEntry[], q: string): Hit[] {
  const words = tokens(q);
  if (!words.length) return [];
  const hits: Hit[] = [];
  for (const entry of index) {
    const title = fold(entry.title);
    const desc = fold(entry.description);
    const text = fold(entry.text);
    let score = 0;
    let heading: Hit['heading'];
    let all = true;
    for (const w of words) {
      let s = 0;
      if (title.includes(w)) s += title.startsWith(w) ? 14 : 10;
      if (desc.includes(w)) s += 4;
      const h = entry.headings.find((x) => fold(x.text).includes(w));
      if (h) {
        s += 5;
        heading ??= h;
      }
      if (text.includes(w)) s += 1;
      if (s === 0) all = false;
      score += s;
    }
    if (score > 0 && all) hits.push({ entry, score, heading: title.includes(words[0]) ? undefined : heading });
  }
  return hits.sort((a, b) => b.score - a.score).slice(0, 12);
}

export function DocsSearch({ locale, compact = false }: { locale: Locale; compact?: boolean }) {
  const d = t(locale);
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [index, setIndex] = useState<SearchEntry[] | null>(null);
  const [cursor, setCursor] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    if (index) return;
    try {
      const res = await fetch(`/search/docs-${locale}.json`);
      setIndex((await res.json()) as SearchEntry[]);
    } catch {
      setIndex([]);
    }
  }, [index, locale]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (!open) return;
    void load();
    const id = window.setTimeout(() => input.current?.focus(), 0);
    return () => window.clearTimeout(id);
  }, [open, load]);

  const hits = useMemo(() => (index ? rank(index, q) : []), [index, q]);
  useEffect(() => setCursor(0), [q]);

  const go = (hit: Hit) => {
    setOpen(false);
    setQ('');
    router.push(hit.heading ? `${hit.entry.href}#${hit.heading.id}` : hit.entry.href);
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex w-full items-center gap-2 rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-left text-[13px] text-ink-500 transition-colors hover:border-ink-300"
      >
        <Search className="h-3.5 w-3.5 shrink-0" aria-hidden />
        <span className="flex-1 truncate">{d.searchDocs}</span>
        {!compact && <kbd className="rounded border border-line bg-surface px-1 font-mono text-[10px] text-ink-400">Ctrl K</kbd>}
      </button>

      {open && (
        <div className="fixed inset-0 z-[60] flex items-start justify-center px-4 pt-[12vh]" role="dialog" aria-modal="true" aria-label={d.searchDocs}>
          <button type="button" className="absolute inset-0 bg-ink-950/30" aria-label={d.close} onClick={() => setOpen(false)} />
          <div className="relative w-full max-w-xl overflow-hidden rounded-[14px] border border-line bg-surface shadow-2xl">
            <div className="flex items-center gap-2 border-b border-line px-3">
              <Search className="h-4 w-4 text-ink-400" aria-hidden />
              <input
                ref={input}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') setOpen(false);
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setCursor((c) => Math.min(c + 1, Math.max(hits.length - 1, 0)));
                  }
                  if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setCursor((c) => Math.max(c - 1, 0));
                  }
                  if (e.key === 'Enter' && hits[cursor]) go(hits[cursor]);
                }}
                placeholder={d.searchPlaceholder}
                aria-label={d.searchPlaceholder}
                className="h-12 flex-1 bg-transparent text-sm text-ink-900 outline-none placeholder:text-ink-400"
              />
              <button type="button" onClick={() => setOpen(false)} className="rounded-md p-1 text-ink-400 hover:bg-ink-100" aria-label={d.close}>
                <X className="h-4 w-4" aria-hidden />
              </button>
            </div>
            <div className="max-h-[60vh] overflow-y-auto p-2">
              {!q.trim() && <p className="px-3 py-6 text-center text-sm text-ink-500">{d.searchHint}</p>}
              {q.trim() && index && hits.length === 0 && (
                <p className="px-3 py-6 text-center text-sm text-ink-500">
                  {d.searchNoResults} &ldquo;{q}&rdquo;
                </p>
              )}
              <ul>
                {hits.map((hit, i) => (
                  <li key={hit.entry.href + (hit.heading?.id ?? '')}>
                    <button
                      type="button"
                      onClick={() => go(hit)}
                      onMouseEnter={() => setCursor(i)}
                      className={`flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left ${i === cursor ? 'bg-accent-50' : ''}`}
                    >
                      <FileText className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                      <span className="min-w-0">
                        <span className="block text-sm font-medium text-ink-900">
                          {hit.entry.title}
                          {hit.heading && <span className="font-normal text-ink-500"> &middot; {hit.heading.text}</span>}
                        </span>
                        <span className="block truncate text-xs text-ink-500">
                          {hit.entry.section} &middot; {hit.entry.description}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/**
 * Small MDX building blocks: Steps, Screenshot, Card/CardGrid, Kbd, Badge,
 * Endpoint, Figure. Shared file (site + learn).
 */
import fs from 'node:fs';
import path from 'node:path';
import Link from 'next/link';
import { ArrowRight, ImageIcon } from 'lucide-react';
import type { ReactNode } from 'react';

/** Every `###` heading inside <Steps> becomes a numbered step (CSS counters). */
export function Steps({ children }: { children?: ReactNode }) {
  return <div className="docs-steps my-6">{children}</div>;
}

function publicFileExists(src: string | undefined): boolean {
  if (!src || !src.startsWith('/')) return false;
  try {
    return fs.existsSync(path.join(process.cwd(), 'public', src));
  } catch {
    return false;
  }
}

/**
 * Screenshot slot. Images live under `public/` (e.g. public/docs/img/x.png)
 * and are referenced root-relative. Until the file exists a labelled
 * placeholder renders, so writers can place screenshots before capture.
 */
export function Screenshot({
  src,
  alt,
  caption,
  width,
  height,
}: {
  src: string;
  alt: string;
  caption?: string;
  width?: number;
  height?: number;
}) {
  const exists = publicFileExists(src);
  // A slot whose image is not captured yet shows a labelled placeholder while
  // writing (dev) but renders nothing in the published build: no empty gaps.
  if (!exists && process.env.NODE_ENV === 'production') return null;
  return (
    <figure className="my-6">
      {exists ? (
        // Static export: next/image optimisation is off, a plain img is the same.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={alt} width={width} height={height} loading="lazy" className="w-full rounded-xl border border-line" />
      ) : (
        <div
          role="img"
          aria-label={alt}
          className="flex aspect-[16/9] w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-ink-300 bg-canvas px-6 text-center"
        >
          <ImageIcon className="h-5 w-5 text-ink-400" aria-hidden />
          <span className="max-w-sm text-xs leading-5 text-ink-500">{alt}</span>
        </div>
      )}
      {caption && <figcaption className="mt-2 text-center text-xs text-ink-500">{caption}</figcaption>}
    </figure>
  );
}

export function CardGrid({ children }: { children?: ReactNode }) {
  return <div className="docs-cards my-6 grid gap-3 sm:grid-cols-2">{children}</div>;
}

export function Card({ title, href, children }: { title: string; href: string; children?: ReactNode }) {
  const inner = (
    <>
      <span className="flex items-center justify-between gap-2 text-sm font-medium text-ink-900">
        {title}
        <ArrowRight
          className="h-3.5 w-3.5 shrink-0 text-ink-400 transition-transform group-hover:translate-x-0.5 group-hover:text-accent-600"
          aria-hidden
        />
      </span>
      {children && <span className="mt-1 block text-sm leading-6 text-ink-600">{children}</span>}
    </>
  );
  const cls = 'group block rounded-xl border border-line bg-surface p-4 no-underline transition-colors hover:border-accent-300';
  return /^https?:/.test(href) ? (
    <a href={href} className={cls}>
      {inner}
    </a>
  ) : (
    <Link href={href} className={cls}>
      {inner}
    </Link>
  );
}

/** Keyboard key, e.g. <Kbd>Ctrl</Kbd> + <Kbd>K</Kbd>. */
export function Kbd({ children }: { children?: ReactNode }) {
  return (
    <kbd className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[11px] text-ink-700">{children}</kbd>
  );
}

/** Neutral pill, e.g. a role or scope name. */
export function Badge({ children }: { children?: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md border border-line bg-canvas px-1.5 py-0.5 font-mono text-[12px] text-ink-700">
      {children}
    </span>
  );
}

const METHOD: Record<string, string> = {
  GET: 'text-emerald-700 bg-emerald-50',
  POST: 'text-accent-700 bg-accent-50',
  PUT: 'text-amber-700 bg-amber-50',
  PATCH: 'text-amber-700 bg-amber-50',
  DELETE: 'text-red-700 bg-red-50',
};

/** REST endpoint line: <Endpoint method="POST" path="/api/v1/api-keys" />. */
export function Endpoint({ method, path: p }: { method: string; path: string }) {
  const m = method.toUpperCase();
  return (
    <div className="my-4 flex items-center gap-2 overflow-x-auto rounded-lg border border-line bg-canvas px-3 py-2 font-mono text-[13px]">
      <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${METHOD[m] ?? 'bg-ink-100 text-ink-700'}`}>{m}</span>
      <span className="whitespace-nowrap text-ink-800">{p}</span>
    </div>
  );
}

/** Figure wrapper for inline SVG diagrams. */
export function Figure({ caption, children }: { caption?: string; children?: ReactNode }) {
  return (
    <figure className="my-6 rounded-xl border border-line bg-canvas p-4">
      <div className="mx-auto w-full max-w-xl text-ink-600">{children}</div>
      {caption && <figcaption className="mt-3 text-center text-xs leading-5 text-ink-500">{caption}</figcaption>}
    </figure>
  );
}

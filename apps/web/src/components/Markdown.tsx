/**
 * Minimal, safe markdown renderer for user-written text (comments).
 *
 * Builds React elements only — never `dangerouslySetInnerHTML` — so raw
 * HTML in the source shows up as text. Supported: paragraphs and line
 * breaks, `#` headings (rendered as bold lines), `-` / `*` / `1.` lists,
 * `>` quotes, fenced code blocks, inline `code`, **bold**, *italic*,
 * [links](https://…) and bare URLs (http, https and mailto only), and
 * `@handle` mentions highlighted when they resolved to a member.
 */

import type { ReactNode } from 'react';
import { parseBlocks } from './markdown.helpers';

export interface MarkdownProps {
  source: string;
  /** Lower-cased handles that resolved to a member; highlighted as mentions. */
  mentions?: ReadonlySet<string>;
  className?: string;
}

const SAFE_URL = /^(https?:\/\/|mailto:)/i;

// Order matters: code first so its content is not parsed further.
const INLINE =
  /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*|_[^_\s][^_\n]*_)|(\[[^\]\n]+\]\([^)\s]+\))|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|((?<![\w@.])@[A-Za-z0-9][\w.+-]*(?:@[\w-]+(?:\.[\w-]+)+)?)/g;

const linkClass =
  'text-accent-600 underline decoration-accent-300 underline-offset-2 hover:text-accent-700 dark:text-accent-400 dark:decoration-accent-700';

function renderInline(text: string, mentions: ReadonlySet<string>, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const m of text.matchAll(INLINE)) {
    const start = m.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const tok = m[0];
    const key = `${keyBase}-${i++}`;
    if (m[1]) {
      out.push(
        <code
          key={key}
          className="rounded bg-ink-100 px-1 py-0.5 font-mono text-[12px] text-ink-800 dark:bg-ink-800 dark:text-ink-100"
        >
          {tok.slice(1, -1)}
        </code>,
      );
    } else if (m[2]) {
      out.push(
        <strong key={key} className="font-semibold">
          {renderInline(tok.slice(2, -2), mentions, key)}
        </strong>,
      );
    } else if (m[3]) {
      out.push(<em key={key}>{renderInline(tok.slice(1, -1), mentions, key)}</em>);
    } else if (m[4]) {
      const close = tok.indexOf('](');
      const label = tok.slice(1, close);
      const href = tok.slice(close + 2, -1);
      out.push(
        SAFE_URL.test(href) ? (
          <a key={key} href={href} target="_blank" rel="noopener noreferrer" className={linkClass}>
            {label}
          </a>
        ) : (
          tok
        ),
      );
    } else if (m[5]) {
      out.push(
        <a key={key} href={tok} target="_blank" rel="noopener noreferrer" className={linkClass}>
          {tok}
        </a>,
      );
    } else if (m[6]) {
      const handle = tok.slice(1).replace(/\.+$/, '');
      const trailing = tok.slice(1 + handle.length);
      if (mentions.has(handle.toLowerCase())) {
        out.push(
          <span
            key={key}
            data-mention={handle}
            className="rounded bg-accent-50 px-0.5 font-medium text-accent-700 dark:bg-accent-500/15 dark:text-accent-300"
          >
            @{handle}
          </span>,
        );
        if (trailing) out.push(trailing);
      } else {
        out.push(tok);
      }
    }
    last = start + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** Inline content of a block, keeping single newlines as line breaks. */
function renderLines(lines: string[], mentions: ReadonlySet<string>, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  lines.forEach((line, i) => {
    if (i > 0) out.push(<br key={`${keyBase}-br${i}`} />);
    out.push(...renderInline(line, mentions, `${keyBase}-l${i}`));
  });
  return out;
}

const EMPTY: ReadonlySet<string> = new Set();

export function Markdown({ source, mentions = EMPTY, className = '' }: MarkdownProps) {
  const blocks = parseBlocks(source);
  return (
    <div className={`space-y-2 break-words text-[13.5px] leading-relaxed ${className}`}>
      {blocks.map((b, bi) => {
        const key = `b${bi}`;
        switch (b.kind) {
          case 'code':
            return (
              <pre
                key={key}
                className="overflow-x-auto rounded-lg bg-ink-50 px-3 py-2 font-mono text-[12px] text-ink-800 dark:bg-ink-950 dark:text-ink-100"
              >
                <code>{b.text}</code>
              </pre>
            );
          case 'heading':
            return (
              <p key={key} className="font-semibold text-ink-900 dark:text-ink-50">
                {renderLines(b.lines, mentions, key)}
              </p>
            );
          case 'quote':
            return (
              <blockquote
                key={key}
                className="border-l-2 border-ink-200 pl-3 text-ink-600 dark:border-ink-700 dark:text-ink-300"
              >
                {renderLines(b.lines, mentions, key)}
              </blockquote>
            );
          case 'ul':
          case 'ol': {
            const List = b.kind;
            return (
              <List
                key={key}
                className={`space-y-0.5 pl-5 ${b.kind === 'ul' ? 'list-disc' : 'list-decimal'}`}
              >
                {b.items.map((item, ii) => (
                  <li key={ii}>{renderInline(item, mentions, `${key}-${ii}`)}</li>
                ))}
              </List>
            );
          }
          default:
            return <p key={key}>{renderLines(b.lines, mentions, key)}</p>;
        }
      })}
    </div>
  );
}

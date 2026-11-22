/**
 * Server-rendered code block: Shiki HTML, optional title bar, copy button.
 * A fence like ```python title="train.py" sets the title.
 * Shared file (site + learn).
 */
import { CopyButton } from './CopyButton';
import { highlight, resolveLang } from './highlight';

export async function CodeBlock({ code, lang, title }: { code: string; lang?: string; title?: string }) {
  const source = code.replace(/\n$/, '');
  const html = await highlight(source, lang);
  const shown = resolveLang(lang);
  return (
    <div className="docs-code my-5 overflow-hidden rounded-xl border border-line bg-canvas">
      <div className="flex h-9 items-center justify-between border-b border-line pl-3 pr-1">
        <span className="truncate font-mono text-xs text-ink-500">{title ?? (shown === 'text' ? '' : shown)}</span>
        <CopyButton code={source} />
      </div>
      <div className="overflow-x-auto text-[13px] leading-6" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  );
}

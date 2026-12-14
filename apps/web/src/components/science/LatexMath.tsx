/** Live MathML preview of a LaTeX string (server converts the LaTeX subset; the result is sanitised). */
import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { scienceApi } from '@/api/science';
import { sanitizeMathML } from './mathml';

export const LATEX_DEBOUNCE_MS = 400;

export function LatexMath({ wsId, latex }: { wsId: string; latex: string }) {
  const { t } = useTranslation('science');
  const [debounced, setDebounced] = useState(latex);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(latex), LATEX_DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [latex]);
  const q = useQuery({
    queryKey: ['science-latex', wsId, debounced],
    queryFn: () => scienceApi.latex(wsId, debounced),
    enabled: !!wsId && debounced.trim() !== '',
    staleTime: Infinity,
    retry: false,
  });
  const html = useMemo(() => sanitizeMathML(q.data?.mathml), [q.data]);
  if (!debounced.trim()) return null;
  if (html) return <span data-testid="latex-mathml" dangerouslySetInnerHTML={{ __html: html }} />;
  return (
    <code className="font-mono text-xs text-ink-600 dark:text-ink-300" title={q.isError ? t('reports.latexFailed') : undefined}>
      {debounced}
    </code>
  );
}

export interface MathPart {
  math: boolean;
  display: boolean;
  value: string;
}

/** Splits text into plain parts and `$..$` / `$$..$$` math parts. */
// eslint-disable-next-line react-refresh/only-export-components
export function splitMath(text: string): MathPart[] {
  const out: MathPart[] = [];
  const re = /\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g;
  let last = 0;
  for (const m of text.matchAll(re)) {
    const at = m.index ?? 0;
    if (at > last) out.push({ math: false, display: false, value: text.slice(last, at) });
    out.push({ math: true, display: m[1] !== undefined, value: (m[1] ?? m[2] ?? '').trim() });
    last = at + m[0].length;
  }
  if (last < text.length) out.push({ math: false, display: false, value: text.slice(last) });
  return out;
}

/** Preview of a text block: plain text with its math rendered. */
export function TextPreview({ wsId, text }: { wsId: string; text: string }) {
  const parts = splitMath(text);
  return (
    <p className="whitespace-pre-wrap text-sm" data-testid="text-preview">
      {parts.map((p, i) =>
        p.math ? (
          <span key={i} className={p.display ? 'my-1 block text-center' : ''}>
            <LatexMath wsId={wsId} latex={p.value} />
          </span>
        ) : (
          <span key={i}>{p.value}</span>
        ),
      )}
    </p>
  );
}

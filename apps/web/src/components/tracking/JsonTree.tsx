/**
 * Collapsible view of a parsed JSON value. Objects and arrays open and close;
 * the first levels start open. Values render as text only (no HTML).
 */
import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';

const OPEN_DEPTH = 1;

function Scalar({ value }: { value: unknown }) {
  if (value === null) return <span className="text-ink-500">null</span>;
  if (typeof value === 'string')
    return <span className="break-all text-success-700 dark:text-success-400">{JSON.stringify(value)}</span>;
  if (typeof value === 'number') return <span className="text-accent-700 dark:text-accent-400">{String(value)}</span>;
  return <span className="text-warn-700 dark:text-warn-400">{String(value)}</span>;
}

function Node({ name, value, depth }: { name?: string; value: unknown; depth: number }) {
  const { t } = useTranslation('tracking');
  const [open, setOpen] = useState(depth <= OPEN_DEPTH);
  const label = name !== undefined && <span className="text-ink-600 dark:text-ink-300">{name}: </span>;
  const isArr = Array.isArray(value);
  if (value === null || typeof value !== 'object')
    return (
      <div className="pl-4">
        {label}
        <Scalar value={value} />
      </div>
    );
  const entries: [string, unknown][] = isArr
    ? (value as unknown[]).map((v, i) => [String(i), v])
    : Object.entries(value as Record<string, unknown>);
  const summary = isArr ? `[${entries.length}]` : `{${entries.length}}`;
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        aria-label={`${open ? t('json.collapse') : t('json.expand')} ${name ?? t('json.root')}`}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1 rounded text-left hover:bg-ink-100 dark:hover:bg-ink-800"
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" aria-hidden /> : <ChevronRight className="h-3.5 w-3.5" aria-hidden />}
        {label}
        <span className="text-ink-500">{summary}</span>
      </button>
      {open && (
        <div className="ml-2 border-l border-ink-200 pl-2 dark:border-ink-700">
          {entries.map(([k, v]) => (
            <Node key={k} name={k} value={v} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  );
}

export function JsonTree({ data }: { data: unknown }) {
  return (
    <div className="overflow-x-auto font-mono text-xs leading-5" data-i18n-ignore>
      <Node value={data} depth={0} />
    </div>
  );
}

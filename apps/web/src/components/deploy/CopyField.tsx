import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { Button } from '@/components/ui/Button';

/** Read-only monospace value (or block) with a copy-to-clipboard button. */
export function CopyField({
  label,
  value,
  multiline = false,
}: {
  label: string;
  value: string;
  multiline?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  const box =
    'min-w-0 flex-1 rounded-lg border border-ink-200 bg-ink-50 px-2.5 py-1.5 font-mono text-[12px] text-ink-800 dark:border-ink-700 dark:bg-ink-950 dark:text-ink-100';
  return (
    <div>
      <div className="mb-1 text-[12px] font-medium text-ink-600 dark:text-ink-300">{label}</div>
      <div className={multiline ? 'flex flex-col items-stretch gap-2' : 'flex items-start gap-2'}>
        {multiline ? (
          <pre aria-label={label} className={`${box} overflow-x-auto whitespace-pre`}>
            {value}
          </pre>
        ) : (
          <code aria-label={label} className={`${box} break-all`}>
            {value}
          </code>
        )}
        <Button
          icon={copied ? Check : Copy}
          onClick={() => void copy()}
          aria-label={`Copy ${label}`}
          className="self-start"
        >
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
    </div>
  );
}

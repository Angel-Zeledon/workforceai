'use client';

/** Copy-to-clipboard button for code blocks. Shared file (site + learn). */
import { useEffect, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';

export function CopyButton({
  code,
  label = 'Copy',
  copiedLabel = 'Copied',
}: {
  code: string;
  label?: string;
  copiedLabel?: string;
}) {
  const [copied, setCopied] = useState(false);
  const [es, setEs] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  // The page body carries lang="es"/"en"; follow it so the labels are localised.
  useEffect(() => setEs((ref.current?.closest('[lang]')?.getAttribute('lang') ?? '').startsWith('es')), []);
  if (es && label === 'Copy') label = 'Copiar';
  if (es && copiedLabel === 'Copied') copiedLabel = 'Copiado';
  const onClick = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard can be blocked (insecure origin, permissions); fail quietly.
    }
  };
  return (
    <button
      ref={ref}
      type="button"
      onClick={onClick}
      aria-label={copied ? copiedLabel : label}
      title={copied ? copiedLabel : label}
      className="inline-flex h-7 w-7 items-center justify-center rounded-md text-ink-500 transition-colors hover:bg-ink-100 hover:text-ink-900"
    >
      {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
    </button>
  );
}

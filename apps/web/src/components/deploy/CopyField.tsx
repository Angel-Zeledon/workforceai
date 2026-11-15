import { useEffect, useId, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';

type CopyState = 'idle' | 'copied' | 'failed';

/**
 * Read-only value with a copy button. Falls back to selecting the text and
 * `execCommand('copy')` when the async clipboard API is unavailable, and says
 * so if that fails too (the value may be shown only once).
 */
export function CopyField({
  label,
  value,
  multiline = false,
}: {
  label: string;
  value: string;
  multiline?: boolean;
}) {
  const { t } = useTranslation('deploy');
  const id = useId();
  const [state, setState] = useState<CopyState>('idle');
  const area = useRef<HTMLTextAreaElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  const flash = (next: CopyState) => {
    setState(next);
    if (timer.current) clearTimeout(timer.current);
    if (next === 'copied') timer.current = setTimeout(() => setState('idle'), 1500);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      flash('copied');
      return;
    } catch {
      // fall through to the selection fallback
    }
    const el = area.current;
    let ok = false;
    if (el) {
      el.focus();
      el.select();
      try {
        ok = document.execCommand('copy');
      } catch {
        ok = false;
      }
    }
    flash(ok ? 'copied' : 'failed');
  };

  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300">
        {label}
      </label>
      <div className={multiline ? 'flex flex-col items-stretch gap-2' : 'flex items-start gap-2'}>
        <textarea
          ref={area}
          id={id}
          readOnly
          rows={multiline ? Math.min(value.split('\n').length, 12) : 1}
          value={value}
          spellCheck={false}
          onFocus={(e) => e.currentTarget.select()}
          className={`min-w-0 flex-1 resize-none rounded-lg border border-ink-200 bg-ink-50 px-2.5 py-1.5 font-mono text-[12px] text-ink-800 dark:border-ink-700 dark:bg-ink-950 dark:text-ink-100 ${
            multiline ? 'whitespace-pre overflow-x-auto' : 'break-all'
          }`}
        />
        <Button
          icon={state === 'copied' ? Check : Copy}
          onClick={() => void copy()}
          aria-label={t('copyField.copyAria', { label })}
          className="self-start"
        >
          {state === 'copied' ? t('actions.copied', { ns: 'common' }) : t('actions.copy', { ns: 'common' })}
        </Button>
      </div>
      <p
        aria-live="polite"
        className={state === 'failed' ? 'mt-1 text-[12px] text-danger-700 dark:text-danger-400' : 'sr-only'}
      >
        {state === 'failed'
          ? t('copyField.failed')
          : state === 'copied'
            ? t('actions.copied', { ns: 'common' })
            : ''}
      </p>
    </div>
  );
}

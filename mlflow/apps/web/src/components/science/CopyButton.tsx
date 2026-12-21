import { Check, Copy } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { copyText } from '@/lib/copyText';

/** Copies `text` to the clipboard and says so for two seconds. */
export function CopyButton({ text, label, className }: { text: string | (() => string); label: string; className?: string }) {
  const { t } = useTranslation('science');
  const [done, setDone] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);
  return (
    <Button
      variant="ghost"
      icon={done ? Check : Copy}
      className={className}
      onClick={async () => {
        const ok = await copyText(typeof text === 'function' ? text() : text);
        setDone(ok);
        if (timer.current) clearTimeout(timer.current);
        if (ok) timer.current = setTimeout(() => setDone(false), 2000);
      }}
    >
      {done ? t('result.copied') : label}
    </Button>
  );
}

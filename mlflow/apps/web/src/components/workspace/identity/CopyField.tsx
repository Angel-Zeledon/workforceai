import { useId, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Check, Copy } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { copyText } from '@/lib/copyText';

/** A read-only value (URL, id, token) with a copy button. */
export function CopyField({ label, value, help }: { label: string; value: string; help?: ReactNode }) {
  const { t } = useTranslation('settings');
  const id = useId();
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1">
        <span id={id} className="field !mb-0">
          {label}
        </span>
        {help}
      </div>
      <div className="flex items-center gap-2">
        <code
          aria-labelledby={id}
          data-i18n-ignore
          className="min-w-0 flex-1 truncate rounded-md bg-ink-100 px-2 py-1.5 text-xs dark:bg-ink-800"
          title={value}
        >
          {value}
        </code>
        <Button
          icon={copied ? Check : Copy}
          aria-label={t('identity.copy', { what: label })}
          onClick={() => {
            void copyText(value).then(setCopied);
            window.setTimeout(() => setCopied(false), 1500);
          }}
        />
      </div>
    </div>
  );
}

import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { Bilingual } from '@/api/science';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { langOf, loc } from './localized';

/**
 * The "(?)" for a text that comes from the tool catalog (already bilingual, so it is not in
 * `help/*.json`). Same look as `HelpTip`; the popover shows the catalog help in the active language.
 */
export function CatalogHelp({ term, help, example }: { term: string; help: Bilingual | string | undefined; example?: string }) {
  const { t, i18n } = useTranslation('science');
  const text = loc(help, langOf(i18n.language));
  if (!text) return null;
  return (
    <InfoTooltip label={t('catalogHelp.about', { term })}>
      <strong className="block font-semibold text-ink-900 dark:text-ink-50">{term}</strong>
      <span className="mt-1 block">{text}</span>
      {example ? <span className="mt-1.5 block font-mono text-ink-500 dark:text-ink-400">{example}</span> : null}
    </InfoTooltip>
  );
}

/** A field label with its catalog "(?)" beside it (never inside the `<label>`). */
export function FieldLabel({
  htmlFor,
  label,
  help,
  required,
  extra,
}: {
  htmlFor: string;
  label: string;
  help?: Bilingual;
  required?: boolean;
  extra?: ReactNode;
}) {
  return (
    <div className="mb-1 flex items-center gap-1">
      <label className="text-[13px] font-semibold" htmlFor={htmlFor}>
        {label}
        {required ? (
          <span className="ml-0.5 text-danger-600" aria-hidden="true">
            *
          </span>
        ) : null}
      </label>
      <CatalogHelp term={label} help={help} />
      {extra}
    </div>
  );
}

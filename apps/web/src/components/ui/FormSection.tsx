import type { ReactNode } from 'react';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

export interface FormSectionProps {
  title: string;
  /** One sentence: what this group of fields decides. */
  description?: ReactNode;
  /** The "?" beside the title, for a concept the title introduces. */
  help?: HelpId;
  /**
   * Tucks the whole group behind the "Advanced options" toggle (open state
   * remembered under this id). Use for options most people never change.
   */
  advancedId?: string;
  className?: string;
  children: ReactNode;
}

/**
 * A titled group of fields. Long forms are split into FormSections so one
 * screen shows one decision at a time; rarely-changed groups pass
 * `advancedId` and start collapsed.
 */
export function FormSection({ title, description, help, advancedId, className = '', children }: FormSectionProps) {
  const body = <div className="space-y-4">{children}</div>;
  return (
    <section className={`space-y-3 ${className}`}>
      {advancedId ? (
        <AdvancedSection formId={advancedId} title={title} hint={typeof description === 'string' ? description : undefined}>
          {body}
        </AdvancedSection>
      ) : (
        <>
          <header>
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
              <span>{title}</span>
              {help ? <HelpTip id={help} /> : null}
            </h3>
            {description ? <p className="mt-0.5 text-xs text-ink-500 dark:text-ink-400">{description}</p> : null}
          </header>
          {body}
        </>
      )}
    </section>
  );
}

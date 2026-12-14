/**
 * "What do you mostly do?": the persona preset picker (multi-select, the
 * first ticked is the primary). Used on Home the first time and in Account.
 */
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { PERSONAS, PERSONA_PRESETS, type Persona } from '@/nav/personas';
import { usePersonas } from '@/state/uiState';

export interface PersonaPickerProps {
  /** `card`: first-run question on Home (with "Not now"); `form`: Account. */
  variant: 'card' | 'form';
  onDone?: () => void;
}

export function PersonaPicker({ variant, onDone }: PersonaPickerProps) {
  const { t } = useTranslation('nav');
  const { personas, save } = usePersonas();
  const [picked, setPicked] = useState<Persona[]>(personas);
  const [saved, setSaved] = useState(false);
  const headingId = useId();
  const key = personas.join(',');
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => setPicked(personas), [key]);

  const toggle = (p: Persona) => {
    setSaved(false);
    setPicked((cur) => (cur.includes(p) ? cur.filter((x) => x !== p) : [...cur, p]));
  };
  const submit = async () => {
    await save(picked);
    setSaved(true);
    onDone?.();
  };
  const skip = async () => {
    await save([], { dismissed: true });
    onDone?.();
  };

  return (
    <section
      aria-labelledby={headingId}
      className={variant === 'card' ? 'card space-y-4 border-accent-200 dark:border-accent-500/30' : 'space-y-4'}
    >
      <div>
        <h2 id={headingId} className="text-base font-semibold text-ink-900 dark:text-ink-50 inline-flex items-center gap-1">
          {variant === 'card' ? t('personas.question') : t('personas.label')}
          <HelpTip id="workspace.persona" />
        </h2>
        <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">{t('personas.questionHint')}</p>
      </div>
      <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3" role="group" aria-label={t('personas.label')}>
        {PERSONAS.map((p) => {
          const Icon = PERSONA_PRESETS[p].icon;
          const on = picked.includes(p);
          const primary = on && picked[0] === p && picked.length > 1;
          return (
            <li key={p}>
              <label
                className={`flex h-full cursor-pointer gap-3 rounded-xl border p-3 transition-colors ${
                  on
                    ? 'border-accent-400 bg-accent-50 dark:border-accent-500/50 dark:bg-accent-500/10'
                    : 'border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/60'
                }`}
              >
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4 shrink-0 accent-accent-600"
                  checked={on}
                  onChange={() => toggle(p)}
                />
                <span className="min-w-0">
                  <span className="flex items-center gap-1.5 text-sm font-medium text-ink-900 dark:text-ink-50">
                    <Icon size={15} aria-hidden />
                    {t(`personas.names.${p}`)}
                    {primary && (
                      <span className="rounded bg-accent-100 px-1.5 text-[11px] font-semibold text-accent-700 dark:bg-accent-500/20 dark:text-accent-300">
                        {t('personas.primary')}
                      </span>
                    )}
                  </span>
                  <span className="mt-0.5 block text-xs text-ink-600 dark:text-ink-400">{t(`personas.blurbs.${p}`)}</span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={() => void submit()} disabled={variant === 'card' && picked.length === 0}>
          {t('personas.save')}
        </Button>
        {variant === 'card' && (
          <Button variant="ghost" onClick={() => void skip()}>
            {t('personas.skip')}
          </Button>
        )}
        {saved && (
          <span role="status" className="text-sm text-success-700 dark:text-success-400">
            {t('personas.saved')}
          </span>
        )}
        {variant === 'form' && picked.length === 0 && (
          <span className="text-xs text-ink-500 dark:text-ink-400">{t('personas.none')}</span>
        )}
      </div>
    </section>
  );
}

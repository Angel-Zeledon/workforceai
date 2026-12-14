/**
 * Operations on several columns together (combine, remove repeated
 * information, keep the most useful ones...). They do not fit a per-column
 * table, so they have their own short list under it. "Use" adds one on every
 * column it can work with and opens it, to narrow it down.
 */

import { useId, useState } from 'react';
import { ChevronDown, ChevronUp, Columns3, Lightbulb } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard, StepRecommendation } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { isAcrossColumns, newAcrossStep } from './columnBoard.helpers';
import { recommendationReasonText } from './recommendationText';
import type { WizardContext } from './stepWizard.helpers';
import type { OpText } from './useOpText';

export interface AcrossColumnsProps {
  steps: PipelineSpecStep[];
  profileColumns: DatasetColumn[];
  catalog: StepCard[];
  catalogById: Map<string, StepCard>;
  ctx: WizardContext;
  text: OpText;
  recommendations: StepRecommendation[];
  onAdd: (step: PipelineSpecStep) => void;
  onOpenStep: (stepId: string) => void;
  newId: () => string;
  disabled?: boolean;
}

export function AcrossColumns({
  steps,
  profileColumns,
  catalog,
  catalogById,
  ctx,
  text,
  recommendations,
  onAdd,
  onOpenStep,
  newId,
  disabled,
}: AcrossColumnsProps) {
  const { t } = useTranslation('studio');
  const { t: tRuns } = useTranslation('runs');
  const uid = useId();
  const cards = catalog.filter((c) => isAcrossColumns(c) && c.available !== false);
  const used = steps
    .map((step, index) => ({ step, index }))
    .filter(({ step }) => cards.some((c) => c.id === step.type));
  const suggested = (type: string) => recommendations.find((r) => r.step.type === type);
  const [open, setOpen] = useState(false);
  if (cards.length === 0) return null;
  const anyUsed = used.length > 0;
  const show = open || anyUsed || cards.some((c) => suggested(c.id));
  // With something in use or suggested, the rest can still be folded away.
  const visible = open ? cards : cards.filter((c) => used.some((u) => u.step.type === c.id) || suggested(c.id));

  return (
    <section
      aria-labelledby={`${uid}-title`}
      data-testid="across-columns"
      className="mt-5 rounded-[12px] border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <h2
            id={`${uid}-title`}
            className="flex items-center gap-2 text-[14px] font-semibold text-ink-900 dark:text-ink-50"
          >
            <Columns3 size={15} aria-hidden className="text-ink-500 dark:text-ink-400" />
            {t('across.title')}
          </h2>
          <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('across.lead')}</p>
        </div>
        {visible.length < cards.length || open ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={`${uid}-list`}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex shrink-0 items-center gap-1 rounded-[8px] px-2 py-1 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300 dark:hover:bg-accent-500/10"
          >
            {open ? t('across.hide') : t('across.show', { count: cards.length - visible.length })}
            {open ? <ChevronUp size={14} aria-hidden /> : <ChevronDown size={14} aria-hidden />}
          </button>
        ) : null}
      </div>
      {show && (
        <ul id={`${uid}-list`} className="mt-2 divide-y divide-[#ececef] dark:divide-ink-800">
          {visible.map((card) => {
            const op = { type: card.id, params: {} };
            const name = text.name(op);
            const mine = used.filter((u) => u.step.type === card.id);
            const rec = mine.length === 0 ? suggested(card.id) : undefined;
            const fresh = newAcrossStep(card, steps, profileColumns, catalogById, ctx, 'preview');
            const usable = fresh.columns.length >= 2;
            return (
              <li key={card.id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2.5">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{name}</p>
                  <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{text.what(op)}</p>
                  {rec && (
                    <p className="mt-0.5 flex items-center gap-1.5 text-[12.5px] font-medium text-accent-700 dark:text-accent-300">
                      <Lightbulb size={13} aria-hidden />
                      {t('picker.recommended')}
                      <InfoTooltip label={t('board.whyAria', { op: name })}>
                        {recommendationReasonText(rec, tRuns)}
                      </InfoTooltip>
                    </p>
                  )}
                  {!usable && mine.length === 0 && (
                    <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('across.needsColumns')}</p>
                  )}
                </div>
                {mine.map(({ step, index }) => (
                  <span key={step.id} className="flex items-center gap-2">
                    <span className="pill-accent">{t('across.inUse', { index: index + 1 })}</span>
                    <Button
                      onClick={() => onOpenStep(step.id)}
                      aria-label={t('across.editAria', { op: name, index: index + 1 })}
                    >
                      {t('across.edit')}
                    </Button>
                  </span>
                ))}
                {mine.length === 0 && (
                  <Button
                    disabled={disabled || !usable}
                    aria-label={t('across.useAria', { op: name })}
                    onClick={() => {
                      const id = rec && !steps.some((s) => s.id === rec.step.id) ? rec.step.id : newId();
                      onAdd(
                        rec
                          ? {
                              ...fresh,
                              id,
                              params: { ...fresh.params, ...rec.step.params },
                              columns: fresh.columns.filter(
                                (c) => rec.step.columns.length === 0 || rec.step.columns.includes(c),
                              ),
                            }
                          : { ...fresh, id },
                      );
                    }}
                  >
                    {t('across.use')}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

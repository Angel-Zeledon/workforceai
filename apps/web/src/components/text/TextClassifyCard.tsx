import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Cpu, GraduationCap, MessageSquareText, RotateCcw, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { DatasetProfile } from '@/api/endpoints';
import { textFeaturesApi, type TextPrep } from '@/api/textEndpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { useTextCapabilities } from '@/hooks/useTextCapabilities';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatFixed, formatInteger } from '@/i18n/format';
import {
  isPreparingText,
  labelColumnChoices,
  minutesLeftText,
  prepNotes,
  textColumnChoices,
  textStep,
} from './text.helpers';

/** How often the state is re-read while the texts are being prepared. */
export const TEXT_POLL_MS = 1500;

/**
 * "Classify text" on the data profile of an uploaded CSV that has a free-text
 * column: pick the text and the label, prepare (embeddings on CPU), train.
 * Training opens the normal run page. Hidden when the file has no text column or
 * the server has no text model.
 */
export function TextClassifyCard({
  wsId,
  sourceId,
  profile,
}: {
  wsId: string;
  sourceId: string;
  profile: Pick<DatasetProfile, 'columns' | 'shape'>;
}) {
  const { t } = useTranslation('text');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const { caps, available, isLoading } = useTextCapabilities(wsId);

  const textChoices = useMemo(() => textColumnChoices(profile.columns), [profile.columns]);
  const [textColumn, setTextColumn] = useState(textChoices[0] ?? '');
  const labelChoices = useMemo(
    () => labelColumnChoices(profile.columns, textColumn, profile.shape.rows),
    [profile.columns, profile.shape.rows, textColumn],
  );
  const [target, setTarget] = useState(labelChoices[0] ?? '');
  useEffect(() => {
    if (!labelChoices.includes(target)) setTarget(labelChoices[0] ?? '');
  }, [labelChoices, target]);

  const prep = useQuery<TextPrep | null>({
    queryKey: ['text-features', sourceId],
    queryFn: () => textFeaturesApi.get(sourceId),
    enabled: textChoices.length > 0 && available,
    refetchInterval: (q) => (isPreparingText(q.state.data) ? TEXT_POLL_MS : false),
  });
  const start = useMutation({
    mutationFn: () => textFeaturesApi.start(sourceId, { text_column: textColumn, target_column: target }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['text-features', sourceId] }),
  });
  const train = useMutation({
    mutationFn: () => textFeaturesApi.train(sourceId),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      navigate(`/runs/${res.run_id}`);
    },
  });

  if (textChoices.length === 0 || (!isLoading && !caps)) return null;
  const p = prep.data ?? null;
  const step = textStep(p);
  const failed = p?.status === 'failed' ? p : null;
  const failure = failed
    ? (localizeCode(failed.error?.code, failed.error ?? null, failed.error?.message ?? null) ??
      t('prepare.failedGeneric'))
    : null;
  const actionError = start.error ? errorMessage(start.error) : train.error ? errorMessage(train.error) : null;
  const notes = prepNotes(p);
  const pct = p && p.total > 0 ? Math.min(100, Math.round((p.done / p.total) * 100)) : 0;
  const mins = minutesLeftText(p);

  return (
    <Card
      header={
        <>
          <MessageSquareText className="h-4 w-4 text-accent-600" aria-hidden />
          <span data-testid="text-card-title">
            <WithHelp id="data.textEmbedding">{t('card.title')}</WithHelp>
          </span>
        </>
      }
    >
      <div className="space-y-3" aria-live="polite">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('card.body')}</p>

        {!isLoading && !available && (
          <p
            role="status"
            className="flex items-start gap-2 rounded-xl border border-warn-200 bg-warn-50 px-3.5 py-2.5 text-sm text-warn-800 dark:border-warn-500/30 dark:bg-warn-500/10 dark:text-warn-200"
          >
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            {t('unavailable')}
          </p>
        )}

        {step === 'choose' && (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="text-col" className="field">
                  {t('card.textColumn')}
                </label>
                <Select
                  id="text-col"
                  value={textColumn}
                  onChange={setTextColumn}
                  options={textChoices.map((c) => ({ value: c, label: c }))}
                />
                <p className="hint mt-1">{t('card.textColumnHint')}</p>
              </div>
              <div>
                <label htmlFor="text-label" className="field">
                  {t('card.labelColumn')}
                </label>
                <Select
                  id="text-label"
                  value={target}
                  onChange={setTarget}
                  disabled={labelChoices.length === 0}
                  options={labelChoices.map((c) => ({ value: c, label: c }))}
                />
                <p className="hint mt-1">
                  {labelChoices.length === 0 ? t('card.noLabel') : t('card.labelColumnHint')}
                </p>
              </div>
            </div>
            {caps && (
              <p className="hint">
                {t('card.limits', {
                  rows: formatInteger(caps.max_rows),
                  words: Math.round(caps.max_tokens * 0.75),
                  minutes: caps.embed_minutes,
                })}
              </p>
            )}
            {failure && (
              <div role="alert" className="rounded-lg bg-danger-50 px-3 py-2 text-sm text-danger-700 dark:bg-danger-500/15 dark:text-danger-300">
                {failure}
              </div>
            )}
            {actionError && <p role="alert" className="error">{actionError}</p>}
            {canWrite ? (
              <Button
                variant="primary"
                icon={failed ? RotateCcw : Cpu}
                disabled={start.isPending || !available || !target || !textColumn}
                onClick={() => start.mutate()}
              >
                {start.isPending ? t('prepare.starting') : failed ? t('prepare.retry') : t('prepare.action')}
              </Button>
            ) : (
              <p className="hint">{t('readOnly')}</p>
            )}
          </>
        )}

        {step === 'preparing' && p && (
          <div className="space-y-2">
            <div
              role="progressbar"
              aria-label={t('progress.aria')}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
              className="h-2 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
            >
              <div className="h-full bg-accent-600 transition-all" style={{ width: `${pct}%` }} />
            </div>
            <p className="text-sm text-ink-700 dark:text-ink-200" data-testid="text-progress-count">
              {p.status === 'queued' || p.total === 0
                ? t('progress.queued')
                : t('progress.count', { done: formatInteger(p.done), total: formatInteger(p.total) })}
            </p>
            {mins != null && <p className="hint">{t('progress.eta', { count: mins })}</p>}
            <p className="hint">{t('progress.stay')}</p>
          </div>
        )}

        {step === 'train' && p && (
          <div className="space-y-3">
            <p className="text-sm text-ink-700 dark:text-ink-200">
              {t('train.ready', {
                rows: formatInteger(p.rows ?? 0),
                classes: Object.keys(p.classes ?? {}).length,
                seconds: formatFixed(p.seconds ?? 0, 0),
              })}
            </p>
            {notes.length > 0 && (
              <ul className="space-y-0.5 text-xs text-ink-600 dark:text-ink-300" data-testid="text-notes">
                {notes.map((n) => (
                  <li key={n.key}>
                    {t(`notes.${n.key}`, { count: n.count, n: formatInteger(n.count), max: p.max_chars ?? 0 })}
                  </li>
                ))}
              </ul>
            )}
            {caps && caps.algorithms.length > 0 && (
              <div>
                <p className="text-xs font-medium text-ink-600 dark:text-ink-300">
                  <WithHelp id="data.imageAlgorithms">{t('train.algorithms')}</WithHelp>
                </p>
                <ul className="mt-1.5 flex flex-wrap gap-1.5">
                  {caps.algorithms.map((a) => (
                    <li key={a} className="pill-neutral">{a}</li>
                  ))}
                </ul>
              </div>
            )}
            {actionError && <p role="alert" className="error">{actionError}</p>}
            {canWrite ? (
              <Button variant="primary" icon={GraduationCap} disabled={train.isPending || !available} onClick={() => train.mutate()}>
                {train.isPending ? t('train.starting') : t('train.action')}
              </Button>
            ) : (
              <p className="hint">{t('readOnly')}</p>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

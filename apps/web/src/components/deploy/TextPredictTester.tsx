import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { textPredictApi } from '@/api/textEndpoints';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { Button } from '@/components/ui/Button';
import { formatFixed, formatPercent } from '@/i18n/format';

/** The most likely labels, most likely first. */
// eslint-disable-next-line react-refresh/only-export-components
export function topLabels(p: Record<string, number> | undefined, n = 3): [string, number][] {
  return Object.entries(p ?? {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, n);
}

/** Test tab of a text classifier: type a text, see the label and how sure the model is. */
export function TextPredictTester({
  endpointSlug,
  column,
  maxChars,
  active = true,
}: {
  endpointSlug: string;
  column: string;
  maxChars: number;
  active?: boolean;
}) {
  const { t } = useTranslation('text');
  const { t: td } = useTranslation('deploy');
  const [text, setText] = useState('');
  const predict = useMutation({ mutationFn: () => textPredictApi.predict(endpointSlug, column, [text]) });
  const first = predict.data?.predictions[0];
  const cut = predict.data?.text_truncated?.[0] ?? false;
  const canSend = active && text.trim().length > 0 && !predict.isPending;

  return (
    <div className="card space-y-4">
      <h2 className="text-sm font-medium text-ink-900 dark:text-ink-100">{t('tester.title')}</h2>
      <div>
        <label htmlFor="text-tester" className="field">
          {t('tester.label')}
        </label>
        <textarea
          id="text-tester"
          rows={5}
          className="input"
          value={text}
          placeholder={t('tester.placeholder')}
          onChange={(e) => {
            setText(e.target.value);
            predict.reset();
          }}
        />
        <p className="hint mt-1">{t('tester.hint', { max: maxChars })}</p>
      </div>
      {!active && <p className="hint">{td('tester.inactive')}</p>}
      <Button variant="primary" disabled={!canSend} onClick={() => predict.mutate()}>
        {predict.isPending ? t('tester.sending') : t('tester.send')}
      </Button>
      {predict.isError && <p role="alert" className="error">{errorMessage(predict.error)}</p>}
      {first && (
        <div className="space-y-2" aria-live="polite" data-testid="text-answer">
          <p className="text-sm">
            {t('tester.answer')} <strong data-i18n-ignore>{String(first.prediction)}</strong>
          </p>
          <ul className="flex flex-wrap gap-1.5">
            {topLabels(first.probabilities).map(([label, p]) => (
              <li key={label} className="pill-neutral tabular-nums" data-i18n-ignore>
                {label} {formatPercent(p, 0)}
              </li>
            ))}
          </ul>
          {cut && <p className="hint">{t('tester.cut', { max: maxChars })}</p>}
          <p className="hint">
            {predict.data?.latency_ms != null && t('tester.latency', { ms: formatFixed(predict.data.latency_ms, 0) })}
          </p>
          {predict.data?.model && <p className="hint">{td('model.serves', { summary: modelSummary(td, predict.data.model) })}</p>}
        </div>
      )}
    </div>
  );
}

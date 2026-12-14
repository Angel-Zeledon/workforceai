/**
 * "Ask in words" over a saved semantic model. The AI model only proposes a request (shown readable and
 * as JSON); our server runs it. Nothing is saved: "Open in the builder" copies the request into the
 * preview builder, where the person can change and run it. Without a configured model the box is
 * hidden and the guided builder is pointed to instead.
 */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { parseApiError, errorMessage } from '@/api/errors';
import { semanticApi, type SemanticAskAnswer, type SemanticQuery } from '@/api/semantic';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { ResultView } from './ResultView';
import { describeRequest } from './semanticEditor';

export function AskInWords({ wsId, id, onOpenInBuilder }: { wsId: string; id: string; onOpenInBuilder: (req: SemanticQuery) => void }) {
  const { t } = useTranslation('settings');
  const [question, setQuestion] = useState('');
  const [unavailable, setUnavailable] = useState(false);
  const schema = useQuery({ queryKey: ['semantic-ask-schema', wsId, id], queryFn: () => semanticApi.askSchema(wsId, id), retry: false });
  const ask = useMutation({
    mutationFn: (q: string) => semanticApi.ask(wsId, id, q),
    onError: (e) => {
      if (parseApiError(e).code === 'ask_llm_unavailable') setUnavailable(true);
    },
  });
  const s = schema.data;
  if (schema.isPending || schema.isError || !s) return null;
  if (!s.llm_available || unavailable) {
    return (
      <Card className="space-y-1 p-4">
        <h3 className="flex items-center gap-1 text-[14px] font-semibold">
          <Sparkles className="h-4 w-4" aria-hidden /> {t('semantic.ask.title')} <HelpTip id="bisem.askWords" />
        </h3>
        <p className="text-[13px] text-ink-600 dark:text-ink-300" data-testid="ask-unavailable">
          {t('semantic.ask.unavailable')}
        </p>
      </Card>
    );
  }
  const answer: SemanticAskAnswer | undefined = ask.data;
  const labels = { measures: Object.fromEntries(s.measures.map((m) => [m.key, m.label])), hierarchies: Object.fromEntries(s.hierarchies.map((h) => [h.key, h.label])) };
  const words = {
    measures: t('semantic.ask.words.measures'),
    groupBy: t('semantic.ask.words.groupBy'),
    filters: t('semantic.ask.words.filters'),
    order: t('semantic.ask.words.order'),
    limit: t('semantic.ask.words.limit'),
    asc: t('semantic.ask.words.asc'),
    desc: t('semantic.ask.words.desc'),
  };
  const submit = () => {
    const q = question.trim();
    if (q && !ask.isPending) ask.mutate(q);
  };
  return (
    <Card className="space-y-3 p-4">
      <h3 className="flex items-center gap-1 text-[14px] font-semibold">
        <Sparkles className="h-4 w-4" aria-hidden /> {t('semantic.ask.title')} <HelpTip id="bisem.askWords" />
      </h3>
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('semantic.ask.hint')}</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <div className="min-w-[16rem] flex-1 space-y-1">
          <label htmlFor="sem-ask-q" className="field">
            {t('semantic.ask.question')}
          </label>
          <input id="sem-ask-q" className="input w-full" value={question} maxLength={s.max_question_chars} placeholder={t('semantic.ask.placeholder')} onChange={(e) => setQuestion(e.target.value)} />
        </div>
        <Button variant="primary" type="submit" disabled={!question.trim() || ask.isPending}>
          {ask.isPending ? t('semantic.ask.asking') : t('semantic.ask.send')}
        </Button>
      </form>
      <details className="text-[12px] text-ink-500 dark:text-ink-400">
        <summary className="cursor-pointer">{t('semantic.ask.vocabulary')}</summary>
        <p className="mt-1">{t('semantic.ask.vocabMeasures', { list: s.measures.map((m) => m.label).join(', ') || '—' })}</p>
        <p>{t('semantic.ask.vocabColumns', { list: s.entities.flatMap((e) => e.columns.map((c) => `${e.key}.${c.name}`)).slice(0, 40).join(', ') || '—' })}</p>
      </details>
      {ask.isError && !unavailable ? (
        <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
          {errorMessage(ask.error)}
        </p>
      ) : null}
      {answer && answer.error_code === 'ask_unanswerable' ? (
        <div role="status" className="space-y-1 rounded-lg border border-amber-300 p-3 text-[13px] dark:border-amber-500/40" data-testid="ask-unanswerable">
          <p className="font-medium">{t('semantic.ask.unanswerable')}</p>
          {answer.summary ? <p>{answer.summary}</p> : null}
        </div>
      ) : null}
      {answer && !answer.error_code ? (
        <div className="space-y-3" data-testid="ask-answer">
          {answer.summary ? <p className="text-[14px] font-medium">{answer.summary}</p> : null}
          {answer.request ? (
            <details className="rounded-lg border border-ink-200 p-2 dark:border-ink-700">
              <summary className="flex cursor-pointer items-center gap-1 text-[13px] font-medium">
                {t('semantic.ask.request')} <HelpTip id="bisem.askRequest" />
              </summary>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[13px]">
                {describeRequest(answer.request, labels, words).map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
              <pre className="mt-2 overflow-x-auto rounded bg-ink-50 p-2 text-[12px] dark:bg-ink-900">{JSON.stringify(answer.request, null, 2)}</pre>
              <div className="mt-2 flex items-center gap-1">
                <Button onClick={() => onOpenInBuilder(answer.request as SemanticQuery)}>{t('semantic.ask.openBuilder')}</Button>
                <HelpTip id="bisem.askOpenBuilder" />
              </div>
              <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('semantic.ask.advisory')}</p>
            </details>
          ) : null}
          {answer.result ? <ResultView res={answer.result} /> : null}
        </div>
      ) : null}
    </Card>
  );
}

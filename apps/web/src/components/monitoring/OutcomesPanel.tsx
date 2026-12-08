/**
 * Real results of a deployment: what really happened to the ids its batch files and
 * scheduled lists scored, sent later by the same id. Per list: how often the model was
 * right and, with the action rule, the acted / not acted / control groups side by side.
 */
import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FileUp, Target } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { OUTCOMES_PER_CALL, outcomesApi, type OutcomeGroup, type OutcomeList } from '@/api/outcomes';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDate, formatFixed, formatInteger, formatPercent } from '@/i18n/format';
import { chunks, parseOutcomes } from './outcomes.helpers';

export function OutcomesPanel({ deploymentId, canWrite }: { deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('monitoring');
  const qc = useQueryClient();
  const inputId = useId();
  const [note, setNote] = useState<string | null>(null);
  const key = ['deployment-outcomes', deploymentId] as const;
  const results = useQuery({ queryKey: key, queryFn: () => outcomesApi.list(deploymentId) });
  const send = useMutation({
    mutationFn: async (file: File) => {
      const { items, error } = parseOutcomes(await file.text());
      if (error) throw new Error(t(`outcomes.parse.${error}` as 'outcomes.parse.empty'));
      let accepted = 0;
      let matched = 0;
      for (const part of chunks(items, OUTCOMES_PER_CALL)) {
        const r = await outcomesApi.send(deploymentId, part);
        accepted += r.accepted;
        matched += r.matched;
      }
      return { accepted, matched };
    },
    onMutate: () => setNote(null),
    onSuccess: (r) => {
      setNote(t('outcomes.sent', { accepted: formatInteger(r.accepted), matched: formatInteger(r.matched) }));
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const data = results.data;
  return (
    <Card
      header={
        <>
          <Target className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>{t('outcomes.title')}</span>
          <HelpTip id="deploy.realResults" />
        </>
      }
    >
      <div className="space-y-3 text-[13px] text-ink-700 dark:text-ink-200">
        <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('outcomes.about')}</p>
        {canWrite && (
          <div>
            <label
              htmlFor={inputId}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-ink-200 px-3 py-1.5 text-[13px] font-medium text-ink-800 hover:bg-ink-50 focus-within:ring-2 focus-within:ring-accent-500 dark:border-ink-700 dark:text-ink-100 dark:hover:bg-ink-800/40"
            >
              <FileUp className="h-4 w-4" aria-hidden />
              {send.isPending ? t('outcomes.sending') : t('outcomes.upload')}
              <input
                id={inputId}
                type="file"
                accept=".csv,.txt,text/csv"
                className="sr-only"
                disabled={send.isPending}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) send.mutate(f);
                  e.target.value = '';
                }}
              />
            </label>
            <p className="mt-1 text-[12px] text-ink-500">{t('outcomes.uploadHint')}</p>
            {note && (
              <p role="status" className="mt-1 text-[12px] text-success-700 dark:text-success-500">
                {note}
              </p>
            )}
            {send.isError && (
              <p role="alert" className="mt-1 text-[12px] text-danger-600 dark:text-danger-400">
                {errorMessage(send.error)}
              </p>
            )}
          </div>
        )}
        {results.isError ? (
          <p role="alert" className="text-danger-600 dark:text-danger-400">
            {errorMessage(results.error)}
          </p>
        ) : !data ? null : data.lists.length === 0 ? (
          <EmptyState icon={Target} title={t('outcomes.emptyTitle')} description={t('outcomes.empty')} />
        ) : (
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {data.lists.map((l) => (
              <ListRow key={l.source_id} list={l} positive={data.positive_class} />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function rate(g: OutcomeGroup): string {
  return g.rate == null ? '-' : formatPercent(g.rate, 0);
}

function ListRow({ list, positive }: { list: OutcomeList; positive: string | null }) {
  const { t } = useTranslation('monitoring');
  const g = list.groups;
  return (
    <li className="py-2.5">
      <p className="font-medium text-ink-900 dark:text-ink-50">
        {t(list.source === 'batch' ? 'outcomes.listBatch' : 'outcomes.listSchedule', {
          date: formatDate(list.scored_at),
        })}
      </p>
      <p className="text-[12px] text-ink-600 dark:text-ink-300">
        {t('outcomes.counts', {
          scored: formatInteger(list.scored),
          withOutcome: formatInteger(list.with_outcome),
        })}
        {list.accuracy != null && ` ${t('outcomes.accuracy', { pct: formatPercent(list.accuracy, 0) })}`}
        {list.mae != null && ` ${t('outcomes.mae', { mae: formatFixed(list.mae, 2) })}`}
      </p>
      {g && positive && g.acted.with_outcome + g.not_acted.with_outcome + g.control.with_outcome > 0 && (
        <p className="mt-0.5 text-[12px] text-ink-700 dark:text-ink-200">
          {t('outcomes.groups', {
            positive,
            acted: formatInteger(g.acted.n),
            actedRate: rate(g.acted),
            notActedRate: rate(g.not_acted),
          })}
          {g.control.n > 0 &&
            ` ${t('outcomes.control', { n: formatInteger(g.control.n), rate: rate(g.control) })}`}
        </p>
      )}
    </li>
  );
}

/** One recommender: its offline test against best sellers, a "try it" box and the endpoint to call. */

import { useState, type ReactNode } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { recommendersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDate, formatDecimal, formatInteger, formatPercent } from '@/i18n/format';
import { RecommenderRules } from './RecommenderRules';
import type { Recommender } from './recsysTypes';

function Bar({ label, value, tone }: { label: string; value: number; tone: 'model' | 'base' }) {
  const width = `${Math.max(2, Math.min(100, value * 100))}%`;
  return (
    <div className="flex items-center gap-2 text-[12.5px]">
      <span className="w-24 shrink-0 text-ink-600 dark:text-ink-300">{label}</span>
      <div className="h-2 flex-1 rounded-full bg-ink-100 dark:bg-ink-800" aria-hidden>
        <div
          className={`h-2 rounded-full ${tone === 'model' ? 'bg-accent-600' : 'bg-ink-400'}`}
          style={{ width }}
        />
      </div>
      <span className="w-14 shrink-0 text-right font-mono tabular-nums">{formatPercent(value, 1)}</span>
    </div>
  );
}

function Metric({
  title,
  model,
  base,
}: {
  title: ReactNode;
  model: number;
  base: number;
}) {
  const { t } = useTranslation('deploy');
  return (
    <div className="space-y-1.5">
      <p className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">{title}</p>
      <Bar label={t('recsys.eval.model')} value={model} tone="model" />
      <Bar label={t('recsys.eval.popular')} value={base} tone="base" />
    </div>
  );
}

function Suggestions({ items }: { items: { item: string; score: number; source?: string }[] }) {
  const { t } = useTranslation('deploy');
  if (items.length === 0) return <p className="text-[12.5px] text-ink-500">{t('recsys.try.none')}</p>;
  return (
    <ol className="space-y-1">
      {items.map((x, i) => (
        <li
          key={x.item}
          className="flex items-center justify-between gap-3 rounded-md bg-ink-50 px-2.5 py-1 text-[12.5px] dark:bg-ink-800/60"
        >
          <span className="truncate">
            <span className="mr-2 text-ink-400 tabular-nums">{i + 1}</span>
            {x.item}
            {x.source === 'new' && (
              <span className="ml-2 rounded-full bg-accent-50 px-1.5 py-0.5 text-[11px] text-accent-700 dark:bg-accent-500/15 dark:text-accent-200">
                {t('recsys.try.newBadge')}
              </span>
            )}
          </span>
          <span className="shrink-0 font-mono text-ink-500">
            {t('recsys.try.score', { score: formatDecimal(x.score, 2) })}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function RecommenderCard({
  rec,
  canWrite,
  onDelete,
}: {
  rec: Recommender;
  canWrite: boolean;
  onDelete: (rec: Recommender) => void;
}) {
  const { t } = useTranslation('deploy');
  const [customer, setCustomer] = useState('');
  const [product, setProduct] = useState('');
  const ev = rec.metrics.evaluation;
  const k = ev?.k ?? rec.k;

  const suggest = useMutation({ mutationFn: () => recommendersApi.recommend(rec.id, customer.trim(), 5) });
  const alsoBought = useMutation({ mutationFn: () => recommendersApi.similar(rec.id, product.trim(), 5) });

  const note = (code: string) => (code === 'time_ignored' || code.endsWith('_sampled') ? code : null);
  const notes = rec.metrics.notes.map(note).filter((c): c is string => c !== null);
  const sampling = rec.metrics.sampling;
  const methodLabel = rec.method === 'als' ? t('recsys.card.methodAls') : t('recsys.card.methodSvd');
  const snippet = `curl -X POST ${window.location.origin}${rec.endpoint} \\\n  -H "Authorization: Bearer $API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"user": "C123", "k": 10}'`;

  return (
    <article
      aria-label={rec.name}
      className="space-y-4 rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-ink-900 dark:text-ink-50">{rec.name}</h3>
          <p className="mt-0.5 text-[12.5px] text-ink-500">
            {t('recsys.card.summary', {
              users: formatInteger(rec.n_users),
              products: formatInteger(rec.n_items),
              rows: formatInteger(rec.n_interactions),
            })}
          </p>
          <p className="text-[12px] text-ink-500">
            {t('recsys.card.columns', { user: rec.user_column, item: rec.item_column })}{' '}
            {t('recsys.card.method', { method: methodLabel })} · {formatDate(rec.created_at)}
          </p>
        </div>
        {canWrite && (
          <Button variant="ghost" icon={Trash2} onClick={() => onDelete(rec)} aria-label={`${t('recsys.delete.action')}: ${rec.name}`}>
            {t('recsys.delete.action')}
          </Button>
        )}
      </header>

      <section aria-label={t('recsys.eval.title')} className="space-y-3">
        <h4 className="text-[12.5px] font-semibold uppercase tracking-wide text-ink-500">{t('recsys.eval.title')}</h4>
        {ev ? (
          <>
            <p
              className={`rounded-lg px-3 py-2 text-[13px] ${
                ev.beats_popularity
                  ? 'bg-success-50 text-success-700 dark:bg-success-500/15 dark:text-success-300'
                  : 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
              }`}
            >
              {ev.beats_popularity
                ? t('recsys.eval.good', {
                    model: formatPercent(ev.model.precision, 1),
                    base: formatPercent(ev.popularity.precision, 1),
                  })
                : t('recsys.eval.bad')}
            </p>
            <div className="grid gap-4 sm:grid-cols-2">
              <Metric
                title={<WithHelp id="deploy.recsysPrecision">{t('recsys.eval.precision', { k })}</WithHelp>}
                model={ev.model.precision}
                base={ev.popularity.precision}
              />
              <Metric
                title={<WithHelp id="deploy.recsysRecall">{t('recsys.eval.recall', { k })}</WithHelp>}
                model={ev.model.recall}
                base={ev.popularity.recall}
              />
              <Metric title={t('recsys.eval.hit')} model={ev.model.hit_rate} base={ev.popularity.hit_rate} />
              <Metric
                title={<WithHelp id="deploy.recsysCoverage">{t('recsys.eval.coverage')}</WithHelp>}
                model={ev.model.coverage}
                base={ev.popularity.coverage}
              />
            </div>
            <p className="flex items-center gap-1 text-[12px] text-ink-500">
              <WithHelp id="deploy.recsysBestSellers">
                {ev.split === 'time'
                  ? t('recsys.eval.testedTime', { n: formatInteger(ev.test_users) })
                  : t('recsys.eval.testedRandom', { n: formatInteger(ev.test_users) })}
              </WithHelp>
            </p>
          </>
        ) : (
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('recsys.eval.none')}</p>
        )}
        {sampling && (
          <p className="text-[12px] text-ink-500">
            {t('recsys.notes.sampled', {
              usersBefore: formatInteger(sampling.before.users),
              usersAfter: formatInteger(sampling.after.users),
              itemsBefore: formatInteger(sampling.before.items),
              itemsAfter: formatInteger(sampling.after.items),
            })}
          </p>
        )}
        {notes.map((code) => (
          <p key={code} className="text-[12px] text-ink-500">
            {t(`recsys.notes.${code}` as 'recsys.notes.time_ignored')}
          </p>
        ))}
      </section>

      <section aria-label={t('recsys.try.title')} className="space-y-3">
        <h4 className="text-[12.5px] font-semibold uppercase tracking-wide text-ink-500">{t('recsys.try.title')}</h4>
        <div className="grid gap-4 sm:grid-cols-2">
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (customer.trim()) suggest.mutate();
            }}
          >
            <span className="inline-flex items-center gap-1"><label className="block text-[12.5px] font-medium" htmlFor={`rc-${rec.id}`}>
              {t('recsys.try.customer')}</label><HelpTip id="deploy.recsysColdStart" /></span>
            <div className="flex gap-2">
              <input
                id={`rc-${rec.id}`}
                className="input min-w-0 flex-1"
                value={customer}
                maxLength={200}
                placeholder={t('recsys.try.customerPlaceholder')}
                onChange={(e) => setCustomer(e.target.value)}
              />
              <Button type="submit" variant="primary" disabled={!customer.trim() || suggest.isPending}>
                {t('recsys.try.suggest')}
              </Button>
            </div>
            {suggest.data && (
              <div className="space-y-1.5" aria-live="polite">
                <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
                  {suggest.data.known ? t('recsys.try.known', { user: suggest.data.user }) : t('recsys.try.cold')}
                </p>
                <Suggestions items={suggest.data.items} />
              </div>
            )}
            {suggest.error && (
              <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
                {errorMessage(suggest.error)}
              </p>
            )}
          </form>

          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (product.trim()) alsoBought.mutate();
            }}
          >
            <label className="block text-[12.5px] font-medium" htmlFor={`rp-${rec.id}`}>
              {t('recsys.try.product')}
            </label>
            <div className="flex gap-2">
              <input
                id={`rp-${rec.id}`}
                className="input min-w-0 flex-1"
                value={product}
                maxLength={200}
                placeholder={t('recsys.try.productPlaceholder')}
                onChange={(e) => setProduct(e.target.value)}
              />
              <Button type="submit" disabled={!product.trim() || alsoBought.isPending}>
                {t('recsys.try.similar')}
              </Button>
            </div>
            {alsoBought.data && (
              <div className="space-y-1.5" aria-live="polite">
                <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
                  {t('recsys.try.similarTo', { item: alsoBought.data.item })}
                </p>
                <Suggestions items={alsoBought.data.items} />
              </div>
            )}
            {alsoBought.error && (
              <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
                {errorMessage(alsoBought.error)}
              </p>
            )}
          </form>
        </div>
      </section>

      <RecommenderRules rec={rec} canWrite={canWrite} />

      <section aria-label={t('recsys.endpoint.title')} className="space-y-2">
        <h4 className="text-[12.5px] font-semibold uppercase tracking-wide text-ink-500">
          {t('recsys.endpoint.title')}
        </h4>
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('recsys.endpoint.body')}</p>
        <CodeBox raw compact>
          {snippet}
        </CodeBox>
      </section>
    </article>
  );
}

/**
 * The trained model as a chain of steps: what happens to a row from the raw
 * input to the prediction. Parallel branches (columns handled differently)
 * sit side by side; click a step for its settings and columns.
 */

import { useQuery } from '@tanstack/react-query';
import {
  ArrowDown,
  Binary,
  Brain,
  Combine,
  Eraser,
  Filter,
  LogIn,
  LogOut,
  Ruler,
  Scale,
  Shuffle,
  Sparkles,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { automlApi, type BlueprintKind, type BlueprintNode } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { Card } from '@/components/ui/Card';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { layers, paramText } from './automl.helpers';

const ICON: Record<BlueprintKind, typeof Brain> = {
  input: LogIn,
  impute: Eraser,
  encode: Binary,
  scale: Ruler,
  features: Sparkles,
  select: Filter,
  resample: Scale,
  transform: Shuffle,
  model: Brain,
  output: LogOut,
};

export function BlueprintView({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('automl');
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ['automl', 'blueprint', runId, trialId],
    queryFn: () => automlApi.blueprint(runId, trialId),
    enabled: open,
    retry: false,
  });
  const rows = useMemo(() => (q.data ? layers(q.data) : []), [q.data]);
  const node = q.data?.nodes.find((n) => n.id === picked) ?? null;
  return (
    <Card
      header={
        <>
          <Combine className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span className="inline-flex items-center gap-1.5">
            {t('blueprint.title')}
            <HelpTip id={'automl.blueprint' as HelpId} />
          </span>
          <button
            type="button"
            className="btn-ghost ml-auto text-[12.5px]"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? t('blueprint.hide') : t('blueprint.show')}
          </button>
        </>
      }
    >
      {!open && <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('blueprint.closed')}</p>}
      {open && q.isLoading && <p className="text-[13px]">{t('loading')}</p>}
      {open && q.error && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(q.error)}
        </p>
      )}
      {open && q.data && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
          <ol className="flex flex-col items-center gap-1" data-testid="blueprint-graph">
            {rows.map((layer, i) => (
              <li key={i} className="flex w-full flex-col items-center gap-1">
                {i > 0 && <ArrowDown className="h-4 w-4 text-ink-400" aria-hidden />}
                <div className="flex w-full flex-wrap justify-center gap-2">
                  {layer.map((n) => (
                    <NodeButton key={n.id} n={n} on={n.id === picked} onPick={() => setPicked(n.id === picked ? null : n.id)} />
                  ))}
                </div>
              </li>
            ))}
            {q.data.truncated && <li className="text-[12px] text-ink-500">{t('blueprint.truncated')}</li>}
          </ol>
          <div className="rounded-[10px] border border-[#ececef] p-3 text-[12.5px] dark:border-ink-800" aria-live="polite">
            {node ? <NodeDetail n={node} /> : <p className="text-ink-500 dark:text-ink-400">{t('blueprint.pickHint')}</p>}
          </div>
        </div>
      )}
    </Card>
  );
}

function NodeButton({ n, on, onPick }: { n: BlueprintNode; on: boolean; onPick: () => void }) {
  const { t } = useTranslation('automl');
  const Icon = ICON[n.kind] ?? Brain;
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onPick}
      data-testid={`bp-node-${n.id}`}
      className={`flex max-w-[16rem] items-center gap-2 rounded-[10px] border px-3 py-2 text-left text-[12.5px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
        on
          ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/40'
          : 'border-ink-200 bg-white hover:border-accent-400 dark:border-ink-700 dark:bg-ink-900'
      }`}
    >
      <Icon className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
      <span className="min-w-0">
        <span className="block truncate font-medium" data-i18n-ignore>
          {n.label}
        </span>
        <span className="block text-[11.5px] text-ink-500 dark:text-ink-400">{t(`blueprint.kind.${n.kind}`)}</span>
      </span>
    </button>
  );
}

function NodeDetail({ n }: { n: BlueprintNode }) {
  const { t } = useTranslation('automl');
  const params = Object.entries(n.params ?? {});
  return (
    <div>
      <p className="font-semibold text-ink-900 dark:text-ink-50" data-i18n-ignore>
        {n.cls}
      </p>
      {n.columns && n.columns.length > 0 && (
        <p className="mt-1">
          <span className="font-medium">{t('blueprint.columns')}</span>{' '}
          <span data-i18n-ignore>{n.columns.join(', ')}</span>
        </p>
      )}
      {params.length === 0 ? (
        <p className="mt-1 text-ink-500 dark:text-ink-400">{t('blueprint.noParams')}</p>
      ) : (
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          {params.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-ink-500 dark:text-ink-400" data-i18n-ignore>
                {k}
              </dt>
              <dd className="break-all tabular-nums" data-i18n-ignore>
                {paramText(v)}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

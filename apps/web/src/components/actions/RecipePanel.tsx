/**
 * Copy-paste setup for the tools that consume webhooks (Zapier, Make, n8n) and
 * the way to check the signature of a generic webhook. The sample payload is the
 * one "send test event" delivers, so people can map fields before the first real one.
 */

import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { actionsApi } from '@/api/endpoints';
import type { ActionKind, ActionTrigger } from '@/api/types';
import { CopyField } from '@/components/deploy/CopyField';
import { VERIFY_SNIPPET, dyn } from './actions.helpers';

export function RecipePanel({ kind, trigger }: { kind: ActionKind; trigger: ActionTrigger }) {
  const { t } = useTranslation('deploy');
  const catalog = useQuery({ queryKey: ['actions', 'catalog'], queryFn: actionsApi.catalog, staleTime: 600_000 });
  const sample = catalog.data?.samples[trigger];
  if (kind !== 'zapier' && kind !== 'make' && kind !== 'n8n' && kind !== 'webhook') return null;
  return (
    <div className="space-y-2 rounded-lg border border-ink-200 bg-ink-50 p-3 text-[12px] dark:border-ink-700 dark:bg-ink-900/40">
      <p className="font-medium text-ink-800 dark:text-ink-100">{dyn(t, `actions.recipe.${kind}.title`)}</p>
      <ol className="list-decimal space-y-1 pl-4 text-ink-600 dark:text-ink-300">
        {[1, 2, 3, 4].map((n) => (
          <li key={n}>{dyn(t, `actions.recipe.${kind}.step${n}`)}</li>
        ))}
      </ol>
      {kind === 'webhook' && (
        <>
          <p className="text-ink-600 dark:text-ink-300">{t('actions.recipe.verify')}</p>
          <CopyField label={t('actions.recipe.verifyCode')} value={VERIFY_SNIPPET} multiline />
        </>
      )}
      {sample && (
        <CopyField label={t('actions.recipe.sample')} value={JSON.stringify(sample, null, 2)} multiline />
      )}
    </div>
  );
}

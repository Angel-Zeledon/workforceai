import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { complianceApi } from '@/api/endpoints';
import type { ComplianceState } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { INPUT, MUTED_ERROR } from './shared';

const SUBHEAD = 'mb-1 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100';
const splitList = (text: string, pattern: RegExp) => text.split(pattern).filter((v) => v.trim() !== '');

/** The workspace opt-out list (GDPR Article 21): people left out of every output. */
export function OptOutCard({ state }: { state: ComplianceState }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [text, setText] = useState('');
  const [columns, setColumns] = useState((state.opt_out?.columns ?? []).join(', '));
  const ws = state.workspace_id;
  const refresh = () => void qc.invalidateQueries({ queryKey: ['compliance', state.deployment_id] });
  const add = useMutation({
    mutationFn: () => complianceApi.addOptOuts(ws as string, splitList(text, /[\s,;]+/)),
    onSuccess: () => {
      setText('');
      refresh();
    },
  });
  const saveColumns = useMutation({
    mutationFn: () => complianceApi.saveOptOutColumns(ws as string, splitList(columns, /[,;\n]+/).map((c) => c.trim())),
    onSuccess: refresh,
  });
  if (!ws) return null;
  const error = add.error ?? saveColumns.error;
  return (
    <div className="space-y-1.5 border-t border-ink-100 pt-3 dark:border-ink-800" data-testid="optout-card">
      <WithHelp id="deploy.optOutList">
        <span className={SUBHEAD}>{t('compliance.optOut.title')}</span>
      </WithHelp>
      <p className="max-w-3xl text-[12.5px] text-ink-500">{t('compliance.optOut.hint')}</p>
      <p className="text-[13px]" data-testid="optout-counts">
        {t('compliance.optOut.counts', {
          count: state.opt_out?.count ?? 0,
          excluded: state.opt_out?.excluded_rows ?? 0,
        })}
      </p>
      {state.can_edit && (
        <>
          <div className="flex flex-wrap items-start gap-2">
            <textarea
              className={`${INPUT} max-w-md`}
              rows={2}
              value={text}
              aria-label={t('compliance.optOut.title')}
              placeholder={t('compliance.optOut.placeholder')}
              onChange={(e) => setText(e.target.value)}
            />
            <Button data-testid="optout-add" disabled={add.isPending || text.trim() === ''} onClick={() => add.mutate()}>
              {t('compliance.optOut.add')}
            </Button>
          </div>
          <p className="max-w-3xl text-[12.5px] text-ink-500">{t('compliance.optOut.columnsHint')}</p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              className={`${INPUT} max-w-sm`}
              value={columns}
              aria-label={t('compliance.optOut.columnsLabel')}
              placeholder={t('compliance.optOut.columnsPlaceholder')}
              onChange={(e) => setColumns(e.target.value)}
            />
            <Button data-testid="optout-columns-save" disabled={saveColumns.isPending} onClick={() => saveColumns.mutate()}>
              {t('compliance.optOut.columnsSave')}
            </Button>
          </div>
        </>
      )}
      {error != null && (
        <span role="alert" className={MUTED_ERROR}>
          {errorMessage(error)}
        </span>
      )}
    </div>
  );
}

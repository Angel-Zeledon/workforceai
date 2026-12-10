/** Line-by-line comparison of two prompt versions, plus variable and model setting changes. */

import { useTranslation } from 'react-i18next';
import type { DiffOp, PromptDiff } from '@/api/genai';
import { braced, showValue } from './helpers';

const LINE_CLASS: Record<DiffOp, string> = {
  add: 'bg-success-50 text-success-800 dark:bg-success-500/15 dark:text-success-300',
  remove: 'bg-danger-50 text-danger-800 dark:bg-danger-500/15 dark:text-danger-300',
  equal: 'text-ink-700 dark:text-ink-300',
};

const SIGN: Record<DiffOp, string> = { add: '+', remove: '-', equal: ' ' };

export function PromptDiffView({ diff }: { diff: PromptDiff }) {
  const { t } = useTranslation('genai');
  const changed = diff.added > 0 || diff.removed > 0;
  return (
    <div className="space-y-3">
      <p className="text-xs text-ink-600 dark:text-ink-300">
        <span className="font-medium">
          v{diff.from} {'->'} v{diff.to}
        </span>{' '}
        {changed ? t('diff.summary', { added: diff.added, removed: diff.removed }) : t('diff.same')}
      </p>
      {diff.kind_changed && <p className="pill-warn">{t('diff.kindChanged')}</p>}
      <div
        className="max-h-96 overflow-auto rounded-lg border border-ink-200 bg-white font-mono text-xs dark:border-ink-800 dark:bg-ink-950"
        data-i18n-ignore
      >
        {diff.lines.map((l, i) => (
          <div key={i} data-op={l.op} className={`flex gap-2 whitespace-pre-wrap break-words px-2 py-0.5 ${LINE_CLASS[l.op]}`}>
            <span aria-hidden className="w-3 shrink-0 select-none text-center opacity-70">
              {SIGN[l.op]}
            </span>
            {l.op !== 'equal' && (
              <span className="sr-only">{l.op === 'add' ? t('diff.lineAdded') : t('diff.lineRemoved')}</span>
            )}
            <span className="min-w-0 flex-1">{l.text || ' '}</span>
          </div>
        ))}
      </div>
      {(diff.variables_added.length > 0 || diff.variables_removed.length > 0) && (
        <div className="flex flex-wrap gap-4 text-xs">
          {diff.variables_added.length > 0 && (
            <div className="space-y-1">
              <p className="font-medium">{t('diff.variablesAdded')}</p>
              <ul className="flex flex-wrap gap-1" data-i18n-ignore>
                {diff.variables_added.map((v) => (
                  <li key={v} className="pill-success font-mono">
                    +{braced(v)}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {diff.variables_removed.length > 0 && (
            <div className="space-y-1">
              <p className="font-medium">{t('diff.variablesRemoved')}</p>
              <ul className="flex flex-wrap gap-1" data-i18n-ignore>
                {diff.variables_removed.map((v) => (
                  <li key={v} className="pill-danger font-mono">
                    -{braced(v)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {diff.model_settings_changes.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium">{t('diff.settings')}</p>
          <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-ink-50 dark:bg-ink-900">
                <tr>
                  <th scope="col" className="px-3 py-1.5 font-medium">{t('diff.key')}</th>
                  <th scope="col" className="px-3 py-1.5 font-medium">{t('diff.before')}</th>
                  <th scope="col" className="px-3 py-1.5 font-medium">{t('diff.after')}</th>
                </tr>
              </thead>
              <tbody>
                {diff.model_settings_changes.map((c) => (
                  <tr key={c.key} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="px-3 py-1.5 font-mono" data-i18n-ignore>{c.key}</td>
                    <td className="break-all px-3 py-1.5 font-mono text-danger-700 dark:text-danger-400">
                      {c.before === undefined || c.before === null ? t('diff.unset') : <span data-i18n-ignore>{showValue(c.before)}</span>}
                    </td>
                    <td className="break-all px-3 py-1.5 font-mono text-success-700 dark:text-success-400">
                      {c.after === undefined || c.after === null ? t('diff.unset') : <span data-i18n-ignore>{showValue(c.after)}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

/** Datasets a run used (its inputs): name, short digest, context and a link to the dataset. */
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { TrackingInput, TrackingRunV2 } from '@/api/tracking';
import { WithHelp } from '@/components/ui/HelpTip';
import { EMPTY_VALUE } from '@/i18n/format';

/** First characters of a digest: enough to tell two versions apart. */
// eslint-disable-next-line react-refresh/only-export-components
export function shortDigest(d: string | null | undefined): string {
  return d ? d.slice(0, 8) : EMPTY_VALUE;
}

function datasetHref(run: TrackingRunV2, i: TrackingInput): string | null {
  if (!i.dataset_id) return null;
  return i.data_source_id
    ? `/workspaces/${run.workspace_id}/datasets/${i.data_source_id}`
    : `/workspaces/${run.workspace_id}/datasets`;
}

export function RunInputs({ run }: { run: TrackingRunV2 }) {
  const { t } = useTranslation('tracking');
  const inputs = run.inputs ?? [];
  if (inputs.length === 0)
    return (
      <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
        <p className="text-sm font-semibold">{t('inputs.emptyTitle')}</p>
        <p className="mt-1 text-sm text-ink-500">{t('inputs.emptyBody')}</p>
      </div>
    );
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
          <tr>
            <th className="px-4 py-2 text-left font-medium">
              <WithHelp id="runs.trackingInputs">{t('inputs.name')}</WithHelp>
            </th>
            <th className="px-4 py-2 text-left font-medium">
              <WithHelp id="runs.trackingDigest">{t('inputs.digest')}</WithHelp>
            </th>
            <th className="px-4 py-2 text-left font-medium">{t('inputs.context')}</th>
            <th className="px-4 py-2 text-left font-medium">{t('inputs.sourceType')}</th>
          </tr>
        </thead>
        <tbody>
          {inputs.map((i, n) => {
            const href = datasetHref(run, i);
            const name = i.name || t('inputs.unnamed');
            return (
              <tr key={`${i.name}-${i.digest}-${i.context}-${n}`} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                <td className="px-4 py-2">
                  {href ? (
                    <Link to={href} className="font-medium text-accent-600 hover:underline dark:text-accent-400">
                      {name}
                    </Link>
                  ) : (
                    name
                  )}
                </td>
                <td className="px-4 py-2 font-mono text-xs" title={i.digest ?? undefined}>
                  {shortDigest(i.digest)}
                </td>
                <td className="px-4 py-2">{i.context || EMPTY_VALUE}</td>
                <td className="px-4 py-2">{i.source_type || EMPTY_VALUE}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

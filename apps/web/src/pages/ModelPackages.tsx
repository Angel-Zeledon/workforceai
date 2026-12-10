/**
 * /workspaces/:wsId/model-packages — models trained from code (by a training
 * job) or imported, with their framework, origin and serving status; "Import
 * a model" brings in one trained elsewhere.
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Package, Upload } from 'lucide-react';
import { modelPackagesApi, type ServingStatus } from '@/api/training';
import { ImportPackageDialog } from '@/components/training/ImportPackageDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatBytes, formatDate } from '@/i18n/format';

const SERVING_TONE: Record<ServingStatus, string> = {
  off: 'pill-neutral',
  starting: 'pill-accent',
  ready: 'pill-success',
  failed: 'pill-danger',
};

export function ServingPill({ status }: { status: ServingStatus }) {
  const { t } = useTranslation('training');
  return <span className={SERVING_TONE[status] ?? 'pill-neutral'}>{t(`pkg.serving.${status}`)}</span>;
}

export function ModelPackages() {
  const { t } = useTranslation('training');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const navigate = useNavigate();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [importing, setImporting] = useState(false);

  const list = useQuery({
    queryKey: ['model-packages', wsId],
    queryFn: () => modelPackagesApi.list(wsId),
    enabled: !!wsId,
  });
  const rows = list.data ?? [];
  const importAction = canWrite ? { label: t('pkg.import'), icon: Upload, onClick: () => setImporting(true) } : undefined;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('pkg.title')}
        meta={
          <>
            {t('pkg.subtitle')} <HelpTip id="training.modelPackage" />
          </>
        }
        primary={importAction}
      />

      {list.isLoading && <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}
      {list.isError && <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && rows.length === 0 && (
        <EmptyState
          icon={Package}
          title={t('pkg.emptyTitle')}
          description={t('pkg.emptyBody')}
          action={importAction ? { label: importAction.label, icon: Upload, onClick: importAction.onClick } : undefined}
        />
      )}
      {rows.length > 0 && (
        <section aria-label={t('pkg.listLabel')} className="card overflow-hidden p-0">
          <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-ink-50 text-left text-xs text-ink-500 dark:bg-ink-950 dark:text-ink-400">
                <tr>
                  <th className="px-4 py-2 font-medium">{t('pkg.columns.name')}</th>
                  <th className="px-4 py-2 font-medium">{t('pkg.columns.flavor')}</th>
                  <th className="px-4 py-2 font-medium">{t('pkg.columns.origin')}</th>
                  <th className="px-4 py-2 font-medium">{t('pkg.columns.serving')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('pkg.columns.size')}</th>
                  <th className="px-4 py-2 font-medium">{t('pkg.columns.created')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
                {rows.map((p) => (
                  <tr key={p.id} className="hover:bg-ink-50 dark:hover:bg-ink-800/40">
                    <td className="px-4 py-2.5">
                      <Link
                        to={`/workspaces/${wsId}/model-packages/${p.id}`}
                        className="font-medium text-accent-700 hover:underline dark:text-accent-300"
                      >
                        {p.name}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5">{t(`pkg.flavors.${p.flavor}`)}</td>
                    <td className="px-4 py-2.5 text-ink-600 dark:text-ink-300">{t(`pkg.origin.${p.origin}`)}</td>
                    <td className="px-4 py-2.5">
                      <ServingPill status={p.serving.status} />
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatBytes(p.size_bytes)}</td>
                    <td className="px-4 py-2.5 text-ink-600 dark:text-ink-300">{formatDate(p.created_at, 'date')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {importing && (
        <ImportPackageDialog
          open
          wsId={wsId}
          onClose={() => setImporting(false)}
          onImported={(pkg) => {
            setImporting(false);
            navigate(`/workspaces/${wsId}/model-packages/${pkg.id}`);
          }}
        />
      )}
    </div>
  );
}

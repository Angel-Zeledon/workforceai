/**
 * /workspaces/:wsId/datasets — workspace-level list of every DataSource.
 *
 * DataSources are workspace-scoped (db/models.py:161 — "Registered
 * CSV/S3/Postgres source a Project can point at"). They're shared across
 * projects; this page is the canonical "browse all data" entry point.
 *
 * The per-source version history + EDA still live under
 * /workspaces/:wsId/datasets/:dataSourceId{,/profile}. This page is the
 * index that links into both.
 *
 * Implementation is a thin wrapper over the existing DataSourcesSection
 * component (already used inside ProjectDetail) so behaviour stays in
 * lockstep with the project-page version.
 */

import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { workspacesApi } from '@/api/endpoints';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { PageHeader } from '@/components/ui/PageHeader';

export function AllDatasets() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('data');

  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('allDatasets.title')}
        subtitle={t('allDatasets.subtitle')}
        breadcrumb={
          <nav className="text-xs text-ink-500 mb-2">
              <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
                {t('allDatasets.breadcrumbWorkspaces')}
              </Link>
              <span className="mx-1">/</span>
              <Link
                to={`/workspaces/${wsId}`}
                className="hover:text-ink-900 dark:hover:text-ink-50"
              >
                {ws.data?.name ?? '…'}
              </Link>
              <span className="mx-1">/</span>
              <span>{t('allDatasets.title')}</span>
            </nav>
        }
      />

      <DataSourcesSection workspaceId={wsId} />
    </div>
  );
}

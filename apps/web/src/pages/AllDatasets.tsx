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

import { WithHelp } from '@/components/ui/HelpTip';
import { useParams } from 'react-router-dom';
import { Layers, Tags, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { DataQualityOverviewCard } from '@/components/restgaps/DataQualityOverviewCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { PageTour } from '@/components/onboarding/PageTour';

export function AllDatasets() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('data');

  return (
    <div className="space-y-6">
      <PageHeader
        title={<WithHelp id="data.dataSource">{t('allDatasets.title')}</WithHelp>}
        meta={<span>{t('allDatasets.subtitle')}</span>}
        secondary={[
          { label: t('customers.open'), icon: Users, to: `/workspaces/${wsId}/customers` },
          { label: t('labeling.title'), icon: Tags, to: `/workspaces/${wsId}/labeling` },
          { label: t('featureStore.open'), icon: Layers, to: `/workspaces/${wsId}/feature-store` },
        ]}
      />
      <PageTour id="datasets" />

      <DataQualityOverviewCard wsId={wsId} />
      <DataSourcesSection workspaceId={wsId} />
    </div>
  );
}

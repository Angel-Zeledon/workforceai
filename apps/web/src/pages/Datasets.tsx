/**
 * /workspaces/:wsId/datasets/:dataSourceId — Phase 4 dataset version
 * history.
 *
 * Each DataSource accumulates Datasets (immutable snapshots) over
 * time. The "Refresh" button re-introspects the DataSource via its
 * driver and writes a new version row with the captured schema +
 * sample.
 */

import { AccessButton } from '@/components/access/AccessPanel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { Camera, RefreshCw } from 'lucide-react';
import { Trans, useTranslation } from 'react-i18next';
import { Card } from '@/components/ui/Card';
import { DerivationCard } from '@/components/dataprep/DerivationCard';
import { EmptyState } from '@/components/ui/EmptyState';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, datasetsApi } from '@/api/endpoints';
import type { Dataset } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { DataRefreshCard, SchemaChangeList } from '@/components/DataRefreshCard';
import { DatasetCatalogCard } from '@/components/catalog/DatasetCatalogCard';
import { DataContractCard } from '@/components/contracts/DataContractCard';
import { DataSyncCard } from '@/components/contracts/DataSyncCard';
import { WithHelp } from '@/components/ui/HelpTip';
import { ResourceLoadError } from '@/components/ResourceLoadError';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { useKindLabel } from '@/components/connectionForm.helpers';
import { useConnectionTestError } from '@/components/connectionTestError';
import { formatBytes, formatDateTime, formatInteger } from '@/i18n/format';
import { useUrlState } from '@/nav/useUrlState';

export function Datasets() {
  const { wsId = '', dataSourceId = '' } = useParams<{
    wsId: string;
    dataSourceId: string;
  }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const kindLabel = useKindLabel();
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const warningText = useConnectionTestError();
  // Version and page live in the URL: leaving and coming back keeps them.
  const { params, patch, page: versionsPageRaw, setPage: setVersionsPage } = useUrlState();
  const selectedVersion = params.get('version');
  const setSelectedVersion = (id: string) => patch({ version: id });

  const dataSource = useQuery({
    queryKey: ['data-source', dataSourceId],
    queryFn: () => dataSourcesApi.get(dataSourceId),
    enabled: !!dataSourceId,
  });

  const versions = useQuery({
    queryKey: ['datasets', 'for-source', dataSourceId],
    queryFn: () => datasetsApi.list(dataSourceId),
    enabled: !!dataSourceId,
  });

  const refresh = useMutation({
    mutationFn: () => datasetsApi.refresh(dataSourceId),
    onSuccess: (data) => {
      setSelectedVersion(data.id);
      qc.invalidateQueries({ queryKey: ['auto-refresh', dataSourceId] });
      // A refresh changes the underlying table, so every cache derived from
      // it (versions, profile, explore) must refetch, not just the versions.
      qc.invalidateQueries({ queryKey: ['datasets', 'for-source', dataSourceId] });
      qc.invalidateQueries({ queryKey: ['datasets', dataSourceId] });
      qc.invalidateQueries({ queryKey: ['data-source', dataSourceId] });
    },
  });

  const versionsPage = clampPage(versionsPageRaw, versions.data?.length ?? 0);
  const active =
    versions.data?.find((v) => v.id === selectedVersion) ??
    versions.data?.[0] ??
    null;

  // Deleted (or never existed): a stale link or an old tab. Say so and offer the way out.
  const sourceStatus = (dataSource.error as { response?: { status?: number } } | null)?.response?.status;
  if (sourceStatus === 404) {
    return (
      <ResourceLoadError
        title={t('datasets.goneTitle')}
        error={dataSource.error}
        backTo={`/workspaces/${wsId}/datasets`}
        backLabel={t('datasets.goneBack')}
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        actions={<AccessButton wsId={wsId} kind="data_source" resourceId={dataSourceId} />}
        title={dataSource.data?.name ?? t('datasets.fallbackTitle')}
        meta={
          <>
            <Trans
              t={t}
              i18nKey="datasets.sourceId"
              values={{ id: dataSourceId.slice(0, 8) }}
              components={{ code: <code /> }}
            />{' '}
            ·{' '}
            {dataSource.data?.kind && (
              <span className="pill-neutral">{kindLabel(dataSource.data.kind)}</span>
            )}
          </>
        }
        primary={
          canWrite
            ? {
                label: refresh.isPending ? t('datasets.refreshing') : t('datasets.refresh'),
                icon: RefreshCw,
                onClick: () => refresh.mutate(),
                disabled: refresh.isPending,
              }
            : undefined
        }
      />

      {dataSource.error && (
        <Card>
          <p role="alert" className="text-sm text-red-600 dark:text-red-400">
            {t('datasets.sourceError', { error: errorMessage(dataSource.error) })}
          </p>
        </Card>
      )}

      {(dataSource.data?.warnings ?? []).map((w) => (
        <p
          key={w.code}
          role="status"
          data-testid="data-source-warning"
          className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
        >
          {warningText(w.code, w.message)}
        </p>
      ))}

      {refresh.error && (
        <Card>
          <p className="text-sm text-red-600 dark:text-red-400">
            {t('datasets.refreshError', { error: errorMessage(refresh.error) })}
          </p>
        </Card>
      )}

      {refresh.data?.refresh && (
        <p role="status" className="text-sm text-ink-600 dark:text-ink-300">
          {refresh.data.refresh.status === 'unchanged'
            ? t('datasets.refreshedUnchanged')
            : refresh.data.refresh.status === 'held'
              ? t('datasets.refreshedHeld')
              : t('datasets.refreshedNow')}
        </p>
      )}

      <DatasetCatalogCard wsId={wsId} dataSourceId={dataSourceId} />

      <DataRefreshCard wsId={wsId} dataSourceId={dataSourceId} />

      <DataSyncCard dataSourceId={dataSourceId} canWrite={canWrite} />

      <DataContractCard dataSourceId={dataSourceId} canWrite={canWrite} />

      <DerivationCard wsId={wsId} dataSourceId={dataSourceId} canWrite={canWrite} />

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <section className="md:col-span-1">
          <h2 className="h-section mb-3">
            <WithHelp id="data.version">
              {t('datasets.versionsTitle', { total: formatInteger(versions.data?.length ?? 0) })}
            </WithHelp>
          </h2>
          {versions.isLoading && (
            <Card>
              <p className="text-sm text-ink-500">{t('datasets.versionsLoading')}</p>
            </Card>
          )}
          {versions.error && (
            <Card>
              <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                {t('datasets.versionsError', { error: errorMessage(versions.error) })}
              </p>
              <button
                type="button"
                className="btn-secondary mt-2"
                onClick={() => void versions.refetch()}
              >
                {t('datasets.retry')}
              </button>
            </Card>
          )}
          {versions.data && versions.data.length === 0 && (
            <EmptyState
              icon={Camera}
              title={t('datasets.versionsEmptyTitle')}
              description={t('datasets.versionsEmptyBody')}
              action={
                canWrite
                  ? {
                      label: t('datasets.refresh'),
                      onClick: () => refresh.mutate(),
                      disabled: refresh.isPending,
                    }
                  : undefined
              }
              nextStep={{ label: t('datasets.emptyNextStep'), to: `/workspaces/${wsId}` }}
            />
          )}
          {versions.data && versions.data.length > 0 && (
            <ul className="space-y-2">
              {paginate(versions.data, versionsPage).map((v) => (
                <li key={v.id}>
                  <button
                    type="button"
                    className={`w-full rounded-xl border bg-white p-3 text-left transition-colors dark:bg-ink-900 ${
                      active?.id === v.id
                        ? 'border-accent-500 ring-1 ring-accent-500'
                        : 'border-[#ececef] hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/50'
                    }`}
                    onClick={() => setSelectedVersion(v.id)}
                  >
                    <p className="text-sm font-medium">
                      {t('datasets.versionLabel', { version: v.version })}
                      {v.status === 'held' && (
                        <span className="pill-warn ml-1.5">{t('datasets.statusHeld')}</span>
                      )}
                    </p>
                    <p className="text-xs text-ink-500 mt-1">
                      {v.row_count != null
                        ? t('datasets.rows', { count: v.row_count, n: formatInteger(v.row_count) })
                        : t('datasets.rowsUnknown')}{' '}
                      ·{' '}
                      {v.byte_count != null
                        ? formatBytes(v.byte_count)
                        : t('datasets.sizeUnknown')}
                    </p>
                    <p className="text-xs text-ink-500 mt-1">
                      {v.created_at ? formatDateTime(v.created_at) : t('datasets.dateUnknown')}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Pagination
            page={versionsPage}
            total={versions.data?.length ?? 0}
            onPage={setVersionsPage}
            className="mt-3"
          />
        </section>

        <section className="md:col-span-2">
          {active ? (
            <DatasetDetail dataset={active} />
          ) : (
            <EmptyBox title={t('datasets.pickTitle')} description={t('datasets.pickBody')} />
          )}
        </section>
      </div>
    </div>
  );
}

/** Cell value as text: objects/arrays as JSON, never "[object Object]". */
function cellText(v: unknown): string {
  if (v == null) return '';
  if (typeof v === 'object') {
    try {
      return JSON.stringify(v);
    } catch {
      return '';
    }
  }
  return String(v);
}

function EmptyBox({ title, description }: { title: string; description: string }) {
  return (
    <div className="rounded-xl border border-dashed border-ink-300 bg-white p-6 text-center dark:border-ink-700 dark:bg-ink-900">
      <Camera className="mx-auto mb-2 h-5 w-5 text-ink-500 dark:text-ink-400" aria-hidden />
      <p className="text-sm font-medium text-ink-900 dark:text-ink-50">{title}</p>
      <p className="mt-0.5 text-xs text-ink-500">{description}</p>
    </div>
  );
}

function DatasetDetail({ dataset }: { dataset: Dataset }) {
  const { t } = useTranslation('data');
  const columns = dataset.schema_json?.columns ?? [];
  const sample = dataset.schema_json?.sample_rows ?? [];

  return (
    <div className="space-y-4">
      {(dataset.schema_changes?.length ?? 0) > 0 && (
        <Card header={<WithHelp id="data.schemaChanges">{t('datasets.changesTitle')}</WithHelp>}>
          <SchemaChangeList changes={dataset.schema_changes ?? []} />
        </Card>
      )}
      <Card header={<WithHelp id="data.schema">{t('datasets.schemaTitle')}</WithHelp>}>
        {columns.length === 0 ? (
          <p className="text-xs text-ink-500">{t('datasets.schemaEmpty')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-ink-500">
                <tr>
                  <th className="text-left px-2 py-1 font-medium">{t('fields.name', { ns: 'common' })}</th>
                  <th className="text-left px-2 py-1 font-medium">
                    <WithHelp id="data.dtype">{t('datasets.colDtype')}</WithHelp>
                  </th>
                  <th className="text-left px-2 py-1 font-medium">
                    <WithHelp id="data.nullable">{t('datasets.colNullable')}</WithHelp>
                  </th>
                  <th className="text-left px-2 py-1 font-medium">{t('datasets.colSample')}</th>
                </tr>
              </thead>
              <tbody>
                {columns.map((c, i) => (
                  <tr
                    key={i}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-2 py-1 font-medium" data-i18n-ignore>{c.name}</td>
                    <td className="px-2 py-1">
                      <code className="text-xs">{c.dtype}</code>
                    </td>
                    <td className="px-2 py-1">
                      {c.nullable ? t('datasets.nullableYes') : t('datasets.nullableNo')}
                    </td>
                    <td className="px-2 py-1 text-ink-500 truncate max-w-[200px]" data-i18n-ignore>
                      {cellText(c.sample)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {sample.length > 0 && (
        <Card header={t('datasets.sampleTitle', { total: formatInteger(sample.length) })}>
          <div className="overflow-x-auto" data-i18n-ignore>
            <table className="w-full text-xs">
              <thead className="text-ink-500">
                <tr>
                  {Object.keys(sample[0]).map((k) => (
                    <th key={k} className="text-left px-2 py-1 font-medium">
                      {k}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sample.map((row, i) => (
                  <tr
                    key={i}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    {Object.keys(sample[0]).map((k) => (
                      <td
                        key={k}
                        className="px-2 py-1 truncate max-w-[160px]"
                      >
                        {cellText((row as Record<string, unknown>)[k])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}

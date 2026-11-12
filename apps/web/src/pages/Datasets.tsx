/**
 * /workspaces/:wsId/datasets/:dataSourceId — Phase 4 dataset version
 * history.
 *
 * Each DataSource accumulates Datasets (immutable snapshots) over
 * time. The "Refresh" button re-introspects the DataSource via its
 * driver and writes a new version row with the captured schema +
 * sample.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Camera, RefreshCw } from 'lucide-react';
import { BackButton } from '@/components/BackButton';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, datasetsApi } from '@/api/endpoints';
import type { Dataset } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';

export function Datasets() {
  const { dataSourceId = '' } = useParams<{
    wsId: string;
    dataSourceId: string;
  }>();
  const qc = useQueryClient();
  const [selectedVersion, setSelectedVersion] = useState<string | null>(null);
  const [versionsPageRaw, setVersionsPage] = useState(0);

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
      qc.invalidateQueries({ queryKey: ['datasets', 'for-source', dataSourceId] });
    },
  });

  const versionsPage = clampPage(versionsPageRaw, versions.data?.length ?? 0);
  const active =
    versions.data?.find((v) => v.id === selectedVersion) ??
    versions.data?.[0] ??
    null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={dataSource.data?.name ?? 'Dataset versions'}
        subtitle={
          <>
            Data source <code>{dataSourceId.slice(0, 8)}…</code> ·{' '}
            <span className="pill-neutral">{dataSource.data?.kind}</span>
          </>
        }
        actions={
          <Button
            variant="primary"
            icon={RefreshCw}
            onClick={() => refresh.mutate()}
            disabled={refresh.isPending}
          >
            {refresh.isPending ? 'Refreshing...' : 'Refresh now'}
          </Button>
        }
        breadcrumb={<BackButton />}
      />

      {refresh.error && (
        <Card>
          <p className="text-sm text-red-600 dark:text-red-400">
            Refresh failed: {errorMessage(refresh.error)}
          </p>
        </Card>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <section className="md:col-span-1">
          <h2 className="h-section mb-3">
            Versions ({versions.data?.length ?? 0})
          </h2>
          {versions.isLoading && (
            <Card>
              <p className="text-sm text-ink-500">Loading versions...</p>
            </Card>
          )}
          {versions.data && versions.data.length === 0 && (
            <EmptyBox
              title="No snapshots yet"
              description="Refresh now to capture the first version of this data source."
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
                    <p className="text-sm font-medium">v{v.version}</p>
                    <p className="text-xs text-ink-500 mt-1">
                      {v.row_count != null ? `${v.row_count} rows` : 'rows unknown'} ·{' '}
                      {v.byte_count != null
                        ? `${Math.round(v.byte_count / 1024)} kB`
                        : 'size unknown'}
                    </p>
                    <p className="text-xs text-ink-500 mt-1">
                      {v.created_at
                        ? new Date(v.created_at).toLocaleString()
                        : 'unknown'}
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
            <EmptyBox title="Pick a version" description="Select a version to inspect its schema and sample rows." />
          )}
        </section>
      </div>
    </div>
  );
}

function EmptyBox({ title, description }: { title: string; description: string }) {
  return (
    <div className="rounded-xl border border-dashed border-ink-300 bg-white p-6 text-center dark:border-ink-700 dark:bg-ink-900">
      <Camera className="mx-auto mb-2 h-5 w-5 text-ink-400" aria-hidden />
      <p className="text-sm font-medium text-ink-900 dark:text-ink-50">{title}</p>
      <p className="mt-0.5 text-xs text-ink-500">{description}</p>
    </div>
  );
}

function DatasetDetail({ dataset }: { dataset: Dataset }) {
  const columns = dataset.schema_json?.columns ?? [];
  const sample = dataset.schema_json?.sample_rows ?? [];

  return (
    <div className="space-y-4">
      <Card header="Schema">
        {columns.length === 0 ? (
          <p className="text-xs text-ink-500">No columns captured.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-ink-500">
                <tr>
                  <th className="text-left px-2 py-1 font-medium">Name</th>
                  <th className="text-left px-2 py-1 font-medium">Dtype</th>
                  <th className="text-left px-2 py-1 font-medium">Nullable</th>
                  <th className="text-left px-2 py-1 font-medium">Sample</th>
                </tr>
              </thead>
              <tbody>
                {columns.map((c, i) => (
                  <tr
                    key={i}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-2 py-1 font-medium">{c.name}</td>
                    <td className="px-2 py-1">
                      <code className="text-xs">{c.dtype}</code>
                    </td>
                    <td className="px-2 py-1">
                      {c.nullable ? 'yes' : 'no'}
                    </td>
                    <td className="px-2 py-1 text-ink-500 truncate max-w-[200px]">
                      {String(c.sample ?? '')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {sample.length > 0 && (
        <Card header={`Sample rows (${sample.length})`}>
          <div className="overflow-x-auto">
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
                        {String((row as Record<string, unknown>)[k] ?? '')}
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

/**
 * Workspace-scoped data-sources section. Replaces the legacy
 * "DataSourcesCard" sidebar widget — now a full-width section with
 * a single "Add data" CTA (upload a file or connect a database), plus a
 * clean list of existing data sources.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { BarChart3, Database, History, Plus, Sparkles, Trash2 } from 'lucide-react';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from './Dialog';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import { AddDataDialog } from './AddDataDialog';
import { kindLabel } from './connectionForm.helpers';
import { AnalyzeDatasetModal } from './AnalyzeDatasetModal';
import { DatasetExploreModal } from './DatasetExploreModal';
import { SampleDatasetsBrowserModal } from './SampleDatasetsBrowserModal';

export interface DataSourcesSectionProps {
  workspaceId: string;
}

const ROW_ACTION =
  'inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-ink-600 transition-colors hover:bg-ink-100 disabled:opacity-50 dark:text-ink-300 dark:hover:bg-ink-800';

function fmtBytes(n: number | null | undefined): string {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} kB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function DataSourcesSection({ workspaceId }: DataSourcesSectionProps) {
  const qc = useQueryClient();

  const list = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: !!workspaceId,
  });

  const remove = useMutation({
    mutationFn: (id: string) => dataSourcesApi.remove(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] }),
  });

  const [addOpen, setAddOpen] = useState(false);
  const [deleting, setDeleting] = useState<{ id: string; name: string } | null>(null);
  const [sampleBrowserOpen, setSampleBrowserOpen] = useState(false);
  const [analyzing, setAnalyzing] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [exploring, setExploring] = useState<{ id: string; name: string } | null>(
    null,
  );

  const csvs = list.data ?? [];

  return (
    <section>
      <header className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="h-section">Data sources</h2>
          <p className="mt-0.5 text-sm text-ink-500">
            Files and database tables available to experiments in this workspace.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            icon={Sparkles}
            onClick={() => setSampleBrowserOpen(true)}
            title="Browse bundled sample datasets"
          >
            Browse samples
          </Button>
          {csvs.length > 0 && (
            <Button variant="primary" icon={Plus} onClick={() => setAddOpen(true)}>
              Add data
            </Button>
          )}
        </div>
      </header>

      {list.isLoading && (
        <Card>
          <p className="text-sm text-ink-500">Loading data sources...</p>
        </Card>
      )}
      {list.error && (
        <Card>
          <p className="text-sm text-red-600 dark:text-red-400">{errorMessage(list.error)}</p>
        </Card>
      )}

      {list.data && csvs.length === 0 && (
        <EmptyState
          icon={Database}
          title="No data sources yet"
          description="Upload a CSV, Excel or Parquet file, or connect a database. Experiments can then reference it from the data-source picker."
          cta={{ label: 'Add data', onClick: () => setAddOpen(true) }}
        />
      )}

      {csvs.length > 0 && (
        <ul className="divide-y divide-[#f1f1f3] rounded-xl border border-[#ececef] bg-white dark:divide-ink-800 dark:border-ink-800 dark:bg-ink-900">
          {csvs.map((d) => {
            const cfg = d.config as {
              rows?: number;
              size_bytes?: number;
              columns?: string[];
            };
            return (
              <li
                key={d.id}
                className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-3.5 py-3"
              >
                <button
                  type="button"
                  className="min-w-0 flex items-center gap-3 text-left flex-1 rounded-lg -mx-2 px-2 py-1 hover:bg-ink-50 dark:hover:bg-ink-800 transition-colors"
                  onClick={() => setExploring({ id: d.id, name: d.name })}
                  title="Open interactive EDA modal"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
                    <Database className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-ink-900 dark:text-ink-50 truncate">
                      {d.name}
                    </p>
                    <p className="text-xs text-ink-500 mt-0.5">
                      {cfg.rows != null && (
                        <>{cfg.rows.toLocaleString()} rows · </>
                      )}
                      {cfg.size_bytes != null ? fmtBytes(cfg.size_bytes) : kindLabel(d.kind)}
                      {cfg.columns?.length != null && (
                        <> · {cfg.columns.length} columns</>
                      )}
                    </p>
                  </div>
                </button>
                <div className="flex shrink-0 items-center gap-1">
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}/profile`}
                    className={ROW_ACTION}
                    title="Open EDA dashboard"
                  >
                    <BarChart3 className="h-3.5 w-3.5" aria-hidden />
                    Explore
                  </Link>
                  <Link
                    to={`/workspaces/${workspaceId}/datasets/${d.id}`}
                    className={ROW_ACTION}
                    title="Dataset versions and schema"
                  >
                    <History className="h-3.5 w-3.5" aria-hidden />
                    Versions
                  </Link>
                  <button
                    type="button"
                    className={ROW_ACTION}
                    onClick={() => setAnalyzing({ id: d.id, name: d.name })}
                    title="Analyze with AI"
                  >
                    <Sparkles className="h-3.5 w-3.5" aria-hidden />
                    AI
                  </button>
                  <button
                    type="button"
                    className={`${ROW_ACTION} hover:!text-red-600`}
                    onClick={() => setDeleting({ id: d.id, name: d.name })}
                    disabled={remove.isPending}
                    title="Delete"
                    aria-label={`Delete ${d.name}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden />
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <AddDataDialog
        workspaceId={workspaceId}
        open={addOpen}
        onClose={() => setAddOpen(false)}
      />

      <Dialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title="Delete data source"
        description={
          deleting
            ? `Delete "${deleting.name}"? Uploaded files are removed from disk; database tables are not touched.`
            : undefined
        }
        size="sm"
      >
        {remove.error && <p className="error mb-3">{errorMessage(remove.error)}</p>}
        <div className="flex items-center justify-end gap-2">
          <Button variant="ghost" onClick={() => setDeleting(null)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={remove.isPending}
            onClick={() => {
              if (deleting) {
                remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) });
              }
            }}
          >
            {remove.isPending ? 'Deleting...' : 'Delete'}
          </Button>
        </div>
      </Dialog>

      {analyzing && (
        <AnalyzeDatasetModal
          workspaceId={workspaceId}
          dataSourceId={analyzing.id}
          dataSourceName={analyzing.name}
          open
          onClose={() => setAnalyzing(null)}
        />
      )}

      {exploring && (
        <DatasetExploreModal
          dataSourceId={exploring.id}
          dataSourceName={exploring.name}
          open
          onClose={() => setExploring(null)}
        />
      )}

      <SampleDatasetsBrowserModal
        workspaceId={workspaceId}
        open={sampleBrowserOpen}
        onClose={() => setSampleBrowserOpen(false)}
      />
    </section>
  );
}

// ─── Empty-state primitive ─────────────────────────────────────────

function EmptyState({
  icon: Icon,
  title,
  description,
  cta,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
  cta: { label: string; onClick: () => void };
}) {
  return (
    <div className="rounded-xl border border-dashed border-ink-300 bg-white px-6 py-10 text-center dark:border-ink-700 dark:bg-ink-900">
      <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
      <p className="mx-auto mt-1 max-w-md text-sm text-ink-500">{description}</p>
      <Button variant="primary" icon={Plus} onClick={cta.onClick} className="mt-5">
        {cta.label}
      </Button>
    </div>
  );
}

/**
 * /workspaces/:wsId/models — Phase 7 model registry list.
 *
 * Sister page to ``/workspaces/:wsId/models/:id`` for version
 * history. Lists every RegisteredModel in the workspace with a
 * "current version" pill (production / staging / archived).
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { BackButton } from '@/components/BackButton';
import { Dialog } from '@/components/Dialog';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { registryApi } from '@/api/endpoints';
import { Boxes } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';

export function RegisteredModels() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const [newOpen, setNewOpen] = useState(false);
  const [rawPage, setPage] = useState(0);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  const list = useQuery({
    queryKey: ['registered-models', wsId],
    queryFn: () => registryApi.list(wsId),
    enabled: !!wsId,
  });
  const page = clampPage(rawPage, list.data?.length ?? 0);

  const create = useMutation({
    mutationFn: () =>
      registryApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || undefined,
      }),
    onSuccess: () => {
      setNewOpen(false);
      setName('');
      setDescription('');
      qc.invalidateQueries({ queryKey: ['registered-models', wsId] });
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumb={<BackButton />}
        title="Registered models"
        subtitle="Named, versioned references a Deployment points at."
        actions={
          <button type="button" className="btn-primary" onClick={() => setNewOpen(true)}>
            New model
          </button>
        }
      />

      {list.isLoading && (
        <div className="card text-sm text-ink-500">Loading…</div>
      )}
      {list.data && list.data.length === 0 && (
        <EmptyState
          icon={Boxes}
          title="No registered models yet"
          description="Register a model to version it, track governance, and deploy it."
          action={{ label: 'New model', onClick: () => setNewOpen(true) }}
        />
      )}
      {list.data && list.data.length > 0 && (
        <div className="card overflow-hidden p-0">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">Name</th>
                <th className="px-4 py-2 text-left font-medium">
                  Description
                </th>
                <th className="px-4 py-2 text-left font-medium">
                  Current version
                </th>
                <th className="px-4 py-2 text-left font-medium">Created</th>
                <th className="px-4 py-2 text-right" />
              </tr>
            </thead>
            <tbody>
              {paginate(list.data, page).map((m) => (
                <tr
                  key={m.id}
                  className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                >
                  <td className="px-4 py-2 font-medium">
                    <Link
                      to={`/workspaces/${wsId}/models/${m.id}`}
                      className="hover:underline"
                    >
                      {m.name}
                    </Link>
                  </td>
                  <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                    {m.description ?? <span className="text-ink-400">—</span>}
                  </td>
                  <td className="px-4 py-2">
                    {m.current_version_id ? (
                      <code className="text-xs">
                        {m.current_version_id.slice(0, 8)}…
                      </code>
                    ) : (
                      <span className="text-ink-400">—</span>
                    )}
                  </td>
                  <td className="px-4 py-2 text-xs text-ink-500">
                    {m.created_at
                      ? new Date(m.created_at).toLocaleDateString()
                      : '—'}
                  </td>
                  <td className="px-4 py-2 text-right">
                    <Link
                      to={`/workspaces/${wsId}/models/${m.id}`}
                      className="text-accent-700 hover:text-accent-800 dark:text-accent-300"
                    >
                      Open →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pagination
            page={page}
            total={list.data.length}
            onPage={setPage}
            className="border-t border-ink-200 dark:border-ink-800 px-4 py-2"
          />
        </div>
      )}

      <Dialog
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New registered model"
        size="sm"
      >
        <div className="space-y-3">
          <label className="field">
            <span className="muted small">Name</span>
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="iris-classifier"
              autoFocus
            />
          </label>
          <label className="field">
            <span className="muted small">Description (optional)</span>
            <textarea
              className="input w-full"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setNewOpen(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={!name.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? 'Creating…' : 'Create'}
            </button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}

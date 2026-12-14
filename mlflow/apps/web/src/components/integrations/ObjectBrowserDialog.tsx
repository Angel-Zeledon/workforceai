/**
 * Browse a bucket (S3, GCS, Azure Blob) or a Databricks catalog, pick a file, a partitioned folder or a
 * table, preview its first rows and turn it into a data source. Listings are cursor-paged ("Load more").
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useState } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRight, File as FileIcon, Folder, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi, dataSourcesApi } from '@/api/endpoints';
import type { ConnectionPreview } from '@/api/endpoints';
import { integrationsApi } from '@/api/integrations';
import type { BrowseEntry } from '@/api/integrations';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { nameProblemFor } from '@/components/addData.helpers';
import { formatInteger } from '@/i18n/format';
import { crumbs, formatBytes } from './integrations.helpers';

export interface ObjectBrowserDialogProps {
  workspaceId: string;
  connectionId: string;
  /** `s3`, `gcs`, `azure_blob` or `databricks`. */
  kind: string;
  open: boolean;
  onClose: () => void;
  /** Called with the new data source's name. */
  onCreated?: (name: string) => void;
}

type Picked = { path: string; folder: boolean; delta: boolean; format: string | null };

export function ObjectBrowserDialog({
  workspaceId,
  connectionId,
  kind,
  open,
  onClose,
  onCreated,
}: ObjectBrowserDialogProps) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const catalog = kind === 'databricks';
  const sep = catalog ? '.' : '/';
  const [path, setPath] = useState('');
  const [picked, setPicked] = useState<Picked | null>(null);
  const [preview, setPreview] = useState<ConnectionPreview | null>(null);
  const [name, setName] = useState('');

  useEffect(() => {
    if (open) {
      setPath('');
      setPicked(null);
      setPreview(null);
      setName('');
    }
  }, [open, connectionId]);

  const listing = useInfiniteQuery({
    queryKey: ['browse', workspaceId, connectionId, path],
    queryFn: ({ pageParam }) =>
      integrationsApi.browse(workspaceId, connectionId, { path, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: open,
  });
  const pages = listing.data?.pages ?? [];
  const first = pages[0];
  const prefixes = pages.flatMap((p) => p.prefixes);
  const objects = pages.flatMap((p) => p.objects);
  const here = first?.path ?? path;
  const isDelta = !!first?.delta;

  const existing = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open,
  });
  // Last path segment without its extension: reports/top.csv -> top, sales/ -> sales.
  const suggested = picked
    ? (picked.path.replace(/\/$/, '').split('/').filter(Boolean).pop() ?? '').replace(/\.[A-Za-z0-9]{1,8}$/, '')
    : '';
  const finalName = name.trim() || suggested;
  const problem = picked ? nameProblemFor(finalName, existing.data, t) : null;

  const previewMut = useMutation({
    mutationFn: () =>
      connectionsApi.preview(workspaceId, connectionId, { table: picked?.path, limit: 50 }),
    onSuccess: setPreview,
  });
  const create = useMutation({
    mutationFn: () =>
      connectionsApi.registerAsDataSource(workspaceId, {
        connection_id: connectionId,
        table: picked?.path,
        name: finalName || undefined,
        snapshot: true,
      }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onCreated?.(created.name);
      onClose();
    },
  });

  const go = (next: string) => {
    setPath(next);
    setPicked(null);
    setPreview(null);
  };
  const pick = (p: Picked) => {
    setPicked(p);
    setPreview(null);
    setName('');
  };
  const steps = useMemo(() => crumbs(here, sep), [here, sep]);

  const pickFile = (o: BrowseEntry) =>
    pick({ path: o.path, folder: false, delta: false, format: o.format });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={catalog ? t('integrations.browser.titleCatalog') : t('integrations.browser.titleBucket')}
      description={t('integrations.browser.description')}
      size="lg"
    >
      <div className="space-y-4">
        <nav aria-label={t('integrations.browser.crumbsAria')} className="flex flex-wrap items-center gap-1 text-sm">
          <button type="button" className="text-accent-700 hover:underline dark:text-accent-300" onClick={() => go('')}>
            {catalog ? t('integrations.browser.catalogs') : t('integrations.browser.root')}
          </button>
          {steps.map((c) => (
            <span key={c.path} className="inline-flex items-center gap-1">
              <ChevronRight className="h-3.5 w-3.5 text-ink-400" aria-hidden />
              <button
                type="button"
                className="text-accent-700 hover:underline dark:text-accent-300"
                onClick={() => go(c.path)}
              >
                {c.name}
              </button>
            </span>
          ))}
        </nav>

        {listing.isLoading && <p className="text-sm text-ink-500">{t('integrations.browser.loading')}</p>}
        {listing.error && (
          <p role="alert" className="error">
            {errorMessage(listing.error)}
          </p>
        )}

        {listing.data && (
          <div className="max-h-64 overflow-auto rounded-lg border border-[#ececef] dark:border-ink-800">
            <ul className="divide-y divide-[#f1f1f3] text-sm dark:divide-ink-800">
              {isDelta && !catalog && (
                <li className="flex items-center justify-between gap-2 bg-accent-50 px-3 py-2 dark:bg-accent-500/10">
                  <span>{t('integrations.browser.deltaHere')}</span>
                  <Button
                    onClick={() => pick({ path: here, folder: true, delta: true, format: 'delta' })}
                  >
                    {t('integrations.browser.useDelta')}
                  </Button>
                </li>
              )}
              {prefixes.map((p) => (
                <li key={p.path} className="flex items-center justify-between gap-2 px-3 py-1.5">
                  <button
                    type="button"
                    className="inline-flex min-w-0 items-center gap-2 text-left hover:underline"
                    onClick={() => go(p.path)}
                    aria-label={t('integrations.browser.open', { name: p.name })}
                  >
                    <Folder className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                    <span className="truncate" data-i18n-ignore>
                      {p.name}
                    </span>
                  </button>
                  {!catalog && (
                    <Button
                      aria-label={t('integrations.browser.useFolderAria', { name: p.name })}
                      onClick={() =>
                        pick({ path: p.path, folder: true, delta: false, format: null })
                      }
                    >
                      {t('integrations.browser.useFolder')}
                    </Button>
                  )}
                </li>
              ))}
              {objects.map((o) => (
                <li key={o.path} className="flex items-center justify-between gap-2 px-3 py-1.5">
                  <span className="inline-flex min-w-0 items-center gap-2">
                    {catalog ? (
                      <Table2 className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                    ) : (
                      <FileIcon className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                    )}
                    <span className="truncate" data-i18n-ignore>
                      {o.name}
                    </span>
                    <span className="shrink-0 text-xs text-ink-500">{formatBytes(o.size)}</span>
                  </span>
                  <Button
                    disabled={!catalog && !o.format}
                    title={!catalog && !o.format ? t('integrations.browser.unsupportedFile') : undefined}
                    aria-label={t('integrations.browser.pickAria', { name: o.name })}
                    onClick={() => pickFile(o)}
                  >
                    {t('integrations.browser.pick')}
                  </Button>
                </li>
              ))}
              {prefixes.length === 0 && objects.length === 0 && (
                <li className="px-3 py-3 text-ink-500">{t('integrations.browser.empty')}</li>
              )}
            </ul>
            {listing.hasNextPage && (
              <div className="border-t border-[#f1f1f3] p-2 dark:border-ink-800">
                <Button onClick={() => void listing.fetchNextPage()} disabled={listing.isFetchingNextPage}>
                  {listing.isFetchingNextPage
                    ? t('integrations.browser.loading')
                    : t('integrations.browser.loadMore')}
                </Button>
              </div>
            )}
          </div>
        )}

        {picked && (
          <section aria-label={t('integrations.browser.selectedAria')} className="space-y-3">
            <p className="text-sm">
              <WithHelp id="data.bucketPath">{t('integrations.browser.selected')}</WithHelp>{' '}
              <code className="font-mono text-xs" data-i18n-ignore>
                {picked.path}
              </code>
              {picked.folder && !picked.delta && (
                <span className="ml-2 text-xs text-ink-500">{t('integrations.browser.folderNote')}</span>
              )}
              {picked.delta && (
                <span className="ml-2 text-xs text-ink-500">{t('integrations.browser.deltaNote')}</span>
              )}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <Button onClick={() => previewMut.mutate()} disabled={previewMut.isPending}>
                {previewMut.isPending ? t('addData.previewLoading') : t('addData.preview')}
              </Button>
            </div>
            {previewMut.error && (
              <p role="alert" className="error">
                {errorMessage(previewMut.error)}
              </p>
            )}
            {preview && <BrowserPreview preview={preview} />}
            <HelpLabel help="data.hfName" label=<span className="field">{t('addData.dataSourceName')}</span> className="block">
              <input
                className="input w-full"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={suggested}
              />
            </HelpLabel>
            {problem && <p className="error">{problem}</p>}
            {create.isPending && <p className="text-xs text-ink-500">{t('addData.copying')}</p>}
            {create.error && (
              <p role="alert" className="error">
                {errorMessage(create.error)}
              </p>
            )}
          </section>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="primary"
            disabled={!picked || !!problem || create.isPending}
            title={!picked ? t('integrations.browser.needPick') : (problem ?? undefined)}
            onClick={() => create.mutate()}
          >
            {create.isPending ? t('addData.adding') : t('addData.add')}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function BrowserPreview({ preview }: { preview: ConnectionPreview }) {
  const { t } = useTranslation('data');
  const cols = preview.columns.map((c) => c.name);
  return (
    <div>
      <p className="mb-1 text-xs text-ink-500">
        {t('addData.previewCount', { shown: formatInteger(preview.sample_rows.length) })}
      </p>
      <div className="max-h-48 overflow-auto rounded-lg border border-[#ececef] dark:border-ink-800" data-i18n-ignore>
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-ink-50 dark:bg-ink-800">
            <tr>
              {cols.map((c, i) => (
                <th key={`${i}-${c}`} className="whitespace-nowrap px-2.5 py-1.5 font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.sample_rows.map((row, i) => (
              <tr key={i} className="border-t border-[#f1f1f3] dark:border-ink-800">
                {cols.map((c, j) => (
                  <td key={`${j}-${c}`} className="whitespace-nowrap px-2.5 py-1.5 font-mono">
                    {row[c] == null ? '' : String(row[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

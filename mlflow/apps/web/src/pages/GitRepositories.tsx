/**
 * /workspaces/:wsId/git — Phase 5 Git repository management.
 *
 * Per-workspace list of linked Git repos with an inline "Publish"
 * button that fires ``POST /git-repositories/{id}/publish`` and shows
 * the resulting commit SHA inline.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { Dialog } from '@/components/Dialog';
import { gitApi, projectsApi, secretsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { ConfirmDeleteDialog } from '@/components/automation/ConfirmDeleteDialog';
import type { GitProvider, GitRepository, PublishResult } from '@/api/types';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { HelpTip } from '@/components/ui/HelpTip';

const PROVIDER_OPTIONS: { value: GitProvider; label: string }[] = [
  { value: 'github', label: 'GitHub' },
  { value: 'gitlab', label: 'GitLab' },
  { value: 'gitea', label: 'Gitea' },
  { value: 'bitbucket', label: 'Bitbucket' },
];

const PUSH_ERROR_CODES = ['git_no_token', 'git_commit_failed', 'git_push_failed', 'git_publish_failed'];

/** Sentence for a failed push; falls back to the server's text for unknown codes. */
function pushErrorText(
  t: TFunction<'automation'>,
  code: string | null | undefined,
  raw: string | null | undefined,
): string | null {
  if (!raw && !code) return null;
  if (code && PUSH_ERROR_CODES.includes(code)) {
    return t(`gitRepositories.errors.${code}` as 'gitRepositories.errors.git_push_failed');
  }
  return raw ?? null;
}

export function GitRepositories() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  // Linking, editing and unlinking repositories are refused for read-only roles.
  const { canWrite } = useWorkspaceAccess(wsId);
  const [createOpen, setCreateOpen] = useState(false);
  const [lastPublish, setLastPublish] = useState<PublishResult | null>(null);
  const [unlinking, setUnlinking] = useState<GitRepository | null>(null);

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId,
  });
  const projectName = (id: string): string | null =>
    projects.data ? (projects.data.find((p) => p.id === id)?.name ?? null) : null;

  const list = useQuery({
    queryKey: ['git-repos', wsId],
    queryFn: () => gitApi.list(wsId),
    enabled: !!wsId,
  });

  const remove = useMutation({
    mutationFn: (id: string) => gitApi.delete(wsId, id),
    onSuccess: () => {
      setUnlinking(null);
      return qc.invalidateQueries({ queryKey: ['git-repos', wsId] });
    },
  });

  const publish = useMutation({
    mutationFn: (id: string) => gitApi.publish(id),
    onSuccess: (data) => {
      setLastPublish(data);
      qc.invalidateQueries({ queryKey: ['git-repos', wsId] });
    },
  });

  const patch = useMutation({
    mutationFn: (vars: { id: string; body: Parameters<typeof gitApi.patch>[2] }) =>
      gitApi.patch(wsId, vars.id, vars.body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['git-repos', wsId] }),
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="space-y-6">
      <SectionHeader help={<HelpTip id="workspace.gitRepository" />} title={t('gitRepositories.title')} description={t('gitRepositories.subtitle')} action={
          canWrite ? (
            <button type="button" className="btn-primary" onClick={() => setCreateOpen(true)}>
              {t('gitRepositories.linkButton')}
            </button>
          ) : undefined
        } />

      {(publish.error || patch.error) && (
        <p role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(publish.error ?? patch.error)}
        </p>
      )}

      {lastPublish && (
        <div
          className={`card text-sm ${
            lastPublish.ok
              ? 'border-success-400'
              : 'border-danger-400'
          }`}
        >
          {lastPublish.ok ? (
            <p>
              <Trans
                t={t}
                i18nKey="gitRepositories.publishedTo"
                values={{ sha: lastPublish.sha?.slice(0, 12) ?? '' }}
                components={{ sha: <code /> }}
              />
            </p>
          ) : (
            <p className="text-danger-700 dark:text-danger-400">
              {t('gitRepositories.publishFailed', {
                error: pushErrorText(t, lastPublish.error_code, lastPublish.error) ?? '',
              })}
            </p>
          )}
        </div>
      )}

      {list.isLoading && (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      )}
      {list.error && (
        <div className="card flex flex-wrap items-center gap-3 text-sm text-danger-700 dark:text-danger-400">
          <span>{errorMessage(list.error)}</span>
          <button type="button" className="btn-secondary" onClick={() => list.refetch()}>
            {t('actions.retry', { ns: 'common' })}
          </button>
        </div>
      )}
      {list.data && list.data.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
          <h2 className="text-base font-semibold">{t('gitRepositories.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">
            {t('gitRepositories.emptyBody')}
          </p>
        </div>
      )}
      {list.data && list.data.length > 0 && (
        <ul className="space-y-2">
          {paginate(list.data, page).map((r) => (
            <RepoRow
              key={r.id}
              repo={r}
              onPublish={() => {
                setLastPublish(null);
                publish.mutate(r.id);
              }}
              projectName={r.project_id ? projectName(r.project_id) : null}
              onDelete={() => {
                remove.reset();
                setUnlinking(r);
              }}
              onToggleAutoPublish={(value) =>
                patch.mutate({ id: r.id, body: { auto_publish: value } })
              }
              publishing={publish.isPending && publish.variables === r.id}
              patching={patch.isPending && patch.variables?.id === r.id}
              canWrite={canWrite}
            />
          ))}
        </ul>
      )}
      <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} />

      <ConfirmDeleteDialog
        open={unlinking !== null}
        title={t('gitRepositories.unlinkTitle')}
        body={unlinking ? t('gitRepositories.unlinkConfirm', { url: unlinking.url }) : null}
        confirmLabel={t('gitRepositories.unlink')}
        pendingLabel={t('gitRepositories.unlinking')}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => unlinking && remove.mutate(unlinking.id)}
        onClose={() => setUnlinking(null)}
      />

      <NewRepoDialog
        open={createOpen}
        wsId={wsId}
        onClose={() => setCreateOpen(false)}
        onSaved={() => {
          setCreateOpen(false);
          qc.invalidateQueries({ queryKey: ['git-repos', wsId] });
        }}
      />
    </div>
  );
}

function RepoRow({
  repo,
  onPublish,
  onDelete,
  projectName,
  onToggleAutoPublish,
  publishing,
  patching,
  canWrite,
}: {
  repo: GitRepository;
  onPublish: () => void;
  onDelete: () => void;
  projectName: string | null;
  onToggleAutoPublish: (value: boolean) => void;
  publishing: boolean;
  patching: boolean;
  canWrite: boolean;
}) {
  const { t } = useTranslation('automation');
  return (
    <li className="card flex items-start gap-4">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-medium truncate">{repo.url}</span>
          <span className="pill-neutral">{PROVIDER_OPTIONS.find((o) => o.value === repo.provider)?.label ?? repo.provider}</span>
          {!repo.enabled && <span className="pill-neutral">{t('gitRepositories.disabled')}</span>}
          {repo.auto_publish && (
            <span className="pill bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300">
              {t('gitRepositories.autoPublishPill')}
            </span>
          )}
          {repo.last_push_status === 'ok' && (
            <span className="pill-success">{t('gitRepositories.lastOk')}</span>
          )}
          {repo.last_push_status === 'error' && (
            <span className="pill bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">
              {t('gitRepositories.lastError')}
            </span>
          )}
        </div>
        <p className="text-xs text-ink-500 mt-1">
          <Trans
            t={t}
            i18nKey="gitRepositories.branch"
            values={{ branch: repo.default_branch }}
            components={{ code: <code /> }}
          />
          {repo.path_prefix ? t('gitRepositories.prefix', { prefix: repo.path_prefix }) : ''}
          {repo.project_id
            ? projectName
              ? t('gitRepositories.projectNamed', { name: projectName })
              : t('gitRepositories.project', { id: repo.project_id.slice(0, 8) })
            : ''}
        </p>
        {repo.last_push_at && (
          <p className="text-xs text-ink-500 mt-1">
            {repo.last_push_sha
              ? t('gitRepositories.lastPushedSha', {
                  when: formatDateTime(repo.last_push_at),
                  sha: repo.last_push_sha.slice(0, 12),
                })
              : t('gitRepositories.lastPushed', { when: formatDateTime(repo.last_push_at) })}
          </p>
        )}
        {repo.last_push_error && (
          <p
            className="text-xs text-danger-700 dark:text-danger-400 mt-1 break-words"
            title={repo.last_push_error}
          >
            {pushErrorText(t, repo.last_push_error_code, repo.last_push_error)}
          </p>
        )}
        <div className="flex items-center gap-1">
          <label className="mt-2 inline-flex items-center gap-2 text-xs text-ink-600 dark:text-ink-400">
          <input
            type="checkbox"
            aria-label={t('gitRepositories.autoPublishAria', { url: repo.url })}
            checked={repo.auto_publish}
            disabled={patching || !repo.project_id || !repo.enabled || !canWrite}
            onChange={(e) => onToggleAutoPublish(e.target.checked)}
          />
          {t('gitRepositories.autoPublishLabel')}
          {!repo.project_id && (
            <span className="text-ink-500 dark:text-ink-400">{t('gitRepositories.needsProject')}</span>
          )}
        </label>
          <HelpTip id="workspace.gitAutoPublish" />
        </div>
      </div>
      {canWrite && (
      <div className="flex flex-col gap-1 shrink-0">
        <button
          type="button"
          className="btn-secondary text-xs"
          onClick={onPublish}
          disabled={publishing || !repo.project_id || !repo.enabled}
          title={
            !repo.project_id
              ? t('gitRepositories.publishNeedsProject')
              : !repo.enabled
                ? t('gitRepositories.publishDisabled')
                : t('gitRepositories.publishNow')
          }
        >
          {publishing ? t('gitRepositories.publishing') : t('gitRepositories.publish')}
        </button>
        <button
          type="button"
          className="text-xs text-danger-700 dark:text-danger-400 hover:underline"
          aria-label={t('gitRepositories.unlinkAria', { url: repo.url })}
          onClick={onDelete}
        >
          {t('gitRepositories.unlink')}
        </button>
      </div>
      )}
    </li>
  );
}

function NewRepoDialog({
  open,
  wsId,
  onClose,
  onSaved,
}: {
  open: boolean;
  wsId: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useTranslation('automation');
  const [provider, setProvider] = useState<GitProvider>('github');
  const [url, setUrl] = useState('');
  const [defaultBranch, setDefaultBranch] = useState('main');
  const [pathPrefix, setPathPrefix] = useState('');
  const [projectId, setProjectId] = useState('');
  const [secretId, setSecretId] = useState('');
  const [autoPublish, setAutoPublish] = useState(true);

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId && open,
  });
  const secrets = useQuery({
    queryKey: ['secrets', wsId],
    queryFn: () => secretsApi.list(wsId),
    enabled: !!wsId && open,
  });

  const save = useMutation({
    mutationFn: () =>
      gitApi.create(wsId, {
        provider,
        url: url.trim(),
        default_branch: defaultBranch.trim() || 'main',
        path_prefix: pathPrefix.trim() || undefined,
        project_id: projectId || undefined,
        secret_id: secretId || undefined,
        auto_publish: autoPublish && !!projectId,
      }),
    onSuccess: () => {
      setUrl('');
      setPathPrefix('');
      setProjectId('');
      setSecretId('');
      setAutoPublish(true);
      onSaved();
    },
  });

  return (
    <Dialog open={open} onClose={onClose} title={t('gitRepositories.dialogTitle')} size="md">
      <div className="space-y-3">
        <HelpLabel help="workspace.gitProvider" label=<span className="muted small">{t('gitRepositories.providerLabel')}</span> className="field">
          <select
            className="input w-full"
            value={provider}
            onChange={(e) => setProvider(e.target.value as GitProvider)}
          >
            {PROVIDER_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </HelpLabel>
        <HelpLabel help="workspace.gitUrl" label=<span className="muted small">{t('gitRepositories.urlLabel')}</span> className="field">
          <input
            className="input w-full"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={t('gitRepositories.urlPlaceholder')}
            autoFocus
          />
        </HelpLabel>
        <div className="grid grid-cols-2 gap-2">
          <HelpLabel help="workspace.gitBranch" label=<span className="muted small">{t('gitRepositories.branchLabel')}</span> className="field">
            <input
              className="input w-full"
              value={defaultBranch}
              onChange={(e) => setDefaultBranch(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="workspace.gitPrefix" label=<span className="muted small">{t('gitRepositories.prefixLabel')}</span> className="field">
            <input
              className="input w-full"
              value={pathPrefix}
              onChange={(e) => setPathPrefix(e.target.value)}
              placeholder={t('gitRepositories.prefixPlaceholder')}
            />
          </HelpLabel>
        </div>
        <HelpLabel help="workspace.project" label=<span className="muted small">{t('gitRepositories.projectLabel')}</span> className="field">
          <select
            className="input w-full"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
          >
            <option value="">{t('gitRepositories.projectNone')}</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </HelpLabel>
        <HelpLabel help="data.credentials" label=<span className="muted small">{t('gitRepositories.secretLabel')}</span> className="field">
          <select
            className="input w-full"
            value={secretId}
            onChange={(e) => setSecretId(e.target.value)}
          >
            <option value="">{t('gitRepositories.secretNone')}</option>
            {(secrets.data ?? [])
              .filter((s) => s.kind === 'git_pat' || s.kind === 'opaque')
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
          </select>
        </HelpLabel>
        <label className="inline-flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={autoPublish}
            disabled={!projectId}
            onChange={(e) => setAutoPublish(e.target.checked)}
          />
          {t('gitRepositories.autoPublishLabel')}
          {!projectId && (
            <span className="text-xs text-ink-500 dark:text-ink-400">
              {t('gitRepositories.selectProjectHint')}
            </span>
          )}
        </label>
        {save.error && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
            {errorMessage(save.error)}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={!url.trim() || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? t('gitRepositories.submitting') : t('gitRepositories.submit')}
          </button>
        </div>
      </div>
    </Dialog>
  );
}

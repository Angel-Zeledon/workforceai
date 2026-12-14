import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { govern2Api, type CiLink } from '@/api/govern2';
import { gitApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDateTime } from '@/i18n/format';
import { CI_EVENTS, isCommitSha } from './govern2.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

/** GitHub commit status links: registry events reported next to the commit a model came from. */
export function CiLinksCard({
  wsId,
  modelId,
  canAdmin,
}: {
  wsId: string;
  modelId: string;
  canAdmin: boolean;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const key = ['registry-ci-links', wsId];
  const links = useQuery({ queryKey: key, queryFn: () => govern2Api.ci.list(wsId) });
  const repos = useQuery({ queryKey: ['git-repositories', wsId], queryFn: () => gitApi.list(wsId), enabled: canAdmin });
  const github = (repos.data ?? []).filter((r) => r.provider === 'github');

  const [repoId, setRepoId] = useState('');
  const [scope, setScope] = useState<'model' | 'all'>('model');
  const [context, setContext] = useState('registry');
  const [events, setEvents] = useState<string[]>(['registry.stage_changed', 'registry.approval_decided']);
  const [testing, setTesting] = useState<string | null>(null);
  const [sha, setSha] = useState('');
  const [testMsg, setTestMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const create = useMutation({
    mutationFn: () =>
      govern2Api.ci.create(wsId, {
        git_repository_id: repoId || github[0]!.id,
        registered_model_id: scope === 'model' ? modelId : null,
        context: context.trim() || 'registry',
        events,
      }),
    onSuccess: refresh,
  });
  const patch = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => govern2Api.ci.patch(v.id, { enabled: v.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => govern2Api.ci.remove(id), onSuccess: refresh });
  const test = useMutation({
    mutationFn: (id: string) => govern2Api.ci.test(id, sha.trim()),
    onSuccess: (r) => {
      setTestMsg({ ok: r.ok, text: r.ok ? t('govern2.ci.testOk') : t('govern2.ci.testFail', { error: r.error ?? '' }) });
      void refresh();
    },
  });

  const repoName = (l: CiLink) => github.find((r) => r.id === l.git_repository_id)?.url.replace(/^https?:\/\/github\.com\//, '') ?? l.git_repository_id;
  const visible = (links.data ?? []).filter((l) => !l.registered_model_id || l.registered_model_id === modelId);
  const err = create.error ?? patch.error ?? remove.error ?? test.error ?? links.error;

  return (
    <>
      {dialog}
    <section aria-labelledby="g2-ci" className="space-y-3">
      <SectionHeader id="g2-ci" title={t('govern2.ci.title')} description={t('govern2.ci.subtitle')} />
      {visible.length === 0 && <p className="text-sm text-ink-500">{t('govern2.ci.empty')}</p>}
      {visible.length > 0 && (
        <ul aria-label={t('govern2.ci.listAria')} className="space-y-1.5">
          {visible.map((l) => (
            <li
              key={l.id}
              className="space-y-1.5 rounded-xl border border-[#ececef] bg-white px-3.5 py-2.5 dark:border-ink-800 dark:bg-ink-900"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] font-medium">{repoName(l)}</span>
                <code className="text-xs text-ink-500">{l.context}</code>
                {canAdmin && (
                  <>
                    <span className="ml-auto flex items-center gap-1.5 text-xs">
                      {t('govern2.ci.enabled')}
                      <Switch
                        aria-label={t('govern2.ci.enabled')}
                        checked={l.enabled}
                        onChange={(v) => patch.mutate({ id: l.id, enabled: v })}
                      />
                    </span>
                    <Button variant="ghost" onClick={() => { setTesting(testing === l.id ? null : l.id); setTestMsg(null); }}>
                      {t('govern2.ci.test')}
                    </Button>
                    <Button
                      variant="ghost"
                      aria-label={t('govern2.ci.removeAria', { repo: repoName(l) })}
                      onClick={() => ask({ kind: 'remove', name: repoName(l), onConfirm: () => remove.mutate(l.id) })}
                    >
                      {t('govern2.ci.remove')}
                    </Button>
                  </>
                )}
              </div>
              <p className="text-xs text-ink-500">{l.events.join(', ')}</p>
              <p className="text-xs text-ink-500">
                {l.last_at && l.last_state
                  ? t('govern2.ci.last', { state: l.last_state, sha: (l.last_sha ?? '').slice(0, 7) }) + ` · ${formatDateTime(l.last_at)}`
                  : t('govern2.ci.lastNone')}
              </p>
              {l.last_error && (
                <p className="text-xs text-red-600 dark:text-red-400">{t('govern2.ci.lastError', { error: l.last_error })}</p>
              )}
              {testing === l.id && (
                <div className="flex flex-wrap items-end gap-2 pt-1">
                  <div>
                    <label className="field" htmlFor={`g2-ci-sha-${l.id}`}>
                      {t('govern2.ci.testSha')}
                    </label>
                    <input
                      id={`g2-ci-sha-${l.id}`}
                      className="input w-64 font-mono"
                      value={sha}
                      onChange={(e) => setSha(e.target.value)}
                      aria-describedby={`g2-ci-sha-hint-${l.id}`}
                    />
                    <p id={`g2-ci-sha-hint-${l.id}`} className="hint mt-1">{t('govern2.ci.testShaHint')}</p>
                  </div>
                  <Button disabled={!isCommitSha(sha) || test.isPending} onClick={() => test.mutate(l.id)}>
                    {t('govern2.ci.testSend')}
                  </Button>
                  {testMsg && (
                    <p role="status" className={`text-xs ${testMsg.ok ? 'text-success-700 dark:text-success-500' : 'text-red-600 dark:text-red-400'}`}>
                      {testMsg.text}
                    </p>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {canAdmin && (
        <div className="space-y-2 rounded-xl border border-dashed border-ink-300 p-3 dark:border-ink-700">
          <h3 className="text-[13px] font-medium">{t('govern2.ci.add')}</h3>
          {github.length === 0 ? (
            <p className="text-sm text-ink-500">{t('govern2.ci.noRepos')}</p>
          ) : (
            <form
              className="grid gap-2 md:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (events.length > 0) create.mutate();
              }}
            >
              <div>
                <label className="field" htmlFor="g2-ci-repo">{t('govern2.ci.repo')}</label>
                <Select
                  id="g2-ci-repo"
                  options={github.map((r) => ({ value: r.id, label: r.url.replace(/^https?:\/\/github\.com\//, '') }))}
                  value={repoId || github[0]!.id}
                  onChange={setRepoId}
                />
              </div>
              <div>
                <label className="field" htmlFor="g2-ci-scope">{t('govern2.ci.model')}</label>
                <Select
                  id="g2-ci-scope"
                  options={[
                    { value: 'model', label: t('govern2.ci.thisModel') },
                    { value: 'all', label: t('govern2.ci.allModels') },
                  ]}
                  value={scope}
                  onChange={(v) => setScope(v as 'model' | 'all')}
                />
              </div>
              <div>
                <label className="field" htmlFor="g2-ci-context">{t('govern2.ci.context')}</label>
                <input id="g2-ci-context" className="input" value={context} maxLength={64} onChange={(e) => setContext(e.target.value)} />
              </div>
              <fieldset className="md:col-span-2">
                <legend className="field">{t('govern2.ci.events')}</legend>
                <div className="flex flex-wrap gap-x-4 gap-y-1">
                  {CI_EVENTS.map((ev) => (
                    <label key={ev} className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={events.includes(ev)}
                        onChange={() => setEvents(events.includes(ev) ? events.filter((x) => x !== ev) : [...events, ev])}
                      />
                      <code>{ev}</code>
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="md:col-span-2">
                <Button type="submit" variant="primary" disabled={create.isPending || events.length === 0}>
                  {t('govern2.ci.create')}
                </Button>
              </div>
            </form>
          )}
          <p className="hint">{t('govern2.ci.needsCommit')}</p>
        </div>
      )}
      {err && (
        <ErrorBanner error={err} />
      )}
    </section>
    </>
  );
}

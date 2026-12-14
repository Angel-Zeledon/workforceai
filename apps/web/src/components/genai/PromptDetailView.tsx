/** One prompt: versions, the content of a version, aliases, comparison, a fill-in preview, lineage and the load call. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, GitCompare, Plus, Trash2, X } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { CopyField } from '@/components/deploy/CopyField';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { genaiApi } from '@/api/genai';
import type { PromptDetail, PromptVersion } from '@/api/genai';
import { formatDateTime, formatRelativeTime } from '@/i18n/format';
import { PromptDiffView } from './PromptDiffView';
import { PromptEditorDialog } from './PromptEditorDialog';
import { braced, loadCurl } from './helpers';
import { useConfirmAction } from '@/components/useConfirmAction';

const ALIAS_RE = /^[a-z][a-z0-9_-]{0,39}$/;
const QUICK_ALIASES = ['production', 'staging'] as const;

function AliasChips({ aliases }: { aliases: string[] }) {
  if (!aliases.length) return null;
  return (
    <span className="inline-flex flex-wrap gap-1" data-i18n-ignore>
      {aliases.map((a) => (
        <span key={a} className="pill-accent font-mono">
          {a}
        </span>
      ))}
    </span>
  );
}

function VersionContent({ promptId, version }: { promptId: string; version: number }) {
  const { t } = useTranslation('genai');
  const q = useQuery({
    queryKey: ['genai-prompt-version', promptId, version],
    queryFn: () => genaiApi.version(promptId, version),
  });
  if (q.isError) return <p role="alert" className="error">{errorMessage(q.error)}</p>;
  const v = q.data;
  if (!v) return <p className="hint">{t('detail.loading')}</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
        <span className="font-semibold text-ink-900 dark:text-ink-50">{t('detail.versionTitle', { version: v.version })}</span>
        <span>{t(`kind.${v.kind}`)}</span>
        <span>{formatDateTime(v.created_at)}</span>
        {v.created_by_name && <span data-i18n-ignore>{v.created_by_name}</span>}
        <AliasChips aliases={v.aliases} />
      </div>
      {v.commit_message && (
        <p className="text-sm" data-i18n-ignore>
          {v.commit_message}
        </p>
      )}
      {v.kind === 'text' ? (
        <CodeBox raw className="max-h-80 whitespace-pre-wrap break-words">
          {v.template}
        </CodeBox>
      ) : (
        <ol className="space-y-2">
          {(v.messages ?? []).map((m, i) => (
            <li key={i} className="space-y-1">
              <span className="pill-neutral">{t(`role.${m.role}`)}</span>
              <CodeBox raw className="max-h-60 whitespace-pre-wrap break-words">
                {m.content}
              </CodeBox>
            </li>
          ))}
        </ol>
      )}
      <dl className="grid gap-2 text-xs sm:grid-cols-[auto_1fr]">
        <dt className="font-medium">{t('detail.variables')}</dt>
        <dd className="flex flex-wrap gap-1" data-i18n-ignore>
          {v.variables.length ? (
            v.variables.map((name) => (
              <span key={name} className="pill-accent font-mono">
                {braced(name)}
              </span>
            ))
          ) : (
            <span>-</span>
          )}
        </dd>
        <dt className="font-medium">
          {t('detail.settings')} <HelpTip id="workspace.genaiModelSettings" />
        </dt>
        <dd>
          {v.model_settings ? (
            <CodeBox raw compact>
              {JSON.stringify(v.model_settings, null, 2)}
            </CodeBox>
          ) : (
            t('detail.noSettings')
          )}
        </dd>
        <dt className="font-medium">{t('detail.uri')}</dt>
        <dd className="font-mono" data-i18n-ignore>
          {v.uri}
        </dd>
      </dl>
    </div>
  );
}

function AliasSection({ prompt, canWrite }: { prompt: PromptDetail; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const [alias, setAlias] = useState('production');
  const [version, setVersion] = useState(prompt.latest_version);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['genai-prompt', prompt.id] });
    void qc.invalidateQueries({ queryKey: ['genai-prompts', prompt.workspace_id] });
    void qc.invalidateQueries({ queryKey: ['genai-prompt-version', prompt.id] });
  };
  const put = useMutation({
    mutationFn: () => genaiApi.setAlias(prompt.id, alias.trim(), version),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (name: string) => genaiApi.deleteAlias(prompt.id, name),
    onSuccess: refresh,
  });
  const entries = Object.entries(prompt.aliases).sort(([a], [b]) => a.localeCompare(b));
  const valid = ALIAS_RE.test(alias.trim()) && alias.trim() !== 'latest';
  return (
    <>
      {dialog}
    <section aria-labelledby="genai-aliases-h" className="card space-y-3">
      <div>
        <h3 id="genai-aliases-h" className="text-sm font-semibold">
          {t('aliases.title')} <HelpTip id="workspace.genaiAlias" />
        </h3>
        <p className="hint">{t('aliases.intro')}</p>
      </div>
      {entries.length === 0 ? (
        <p className="hint">{t('aliases.none')}</p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {entries.map(([name, v]) => (
            <li
              key={name}
              className="inline-flex items-center gap-1 rounded-full border border-ink-200 py-0.5 pl-2.5 pr-1 text-xs dark:border-ink-700"
            >
              <span className="font-mono" data-i18n-ignore>
                {name}
              </span>
              <span className="text-ink-500 dark:text-ink-400">{t('prompts.version', { version: v })}</span>
              {canWrite && (
                <button
                  type="button"
                  className="rounded-full p-0.5 text-ink-500 hover:bg-ink-100 hover:text-danger-700 dark:hover:bg-ink-800"
                  aria-label={t('aliases.remove', { alias: name })}
                  disabled={remove.isPending}
                  onClick={() => ask({ kind: 'delete', name: name, onConfirm: () => remove.mutate(name) })}
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {remove.isError && <p role="alert" className="error">{errorMessage(remove.error)}</p>}
      {canWrite && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) put.mutate();
          }}
        >
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('aliases.name')}
            <input
              className="input mt-1 w-40 font-mono"
              value={alias}
              maxLength={40}
              spellCheck={false}
              onChange={(e) => setAlias(e.target.value.toLowerCase())}
            />
          </label>
            <HelpTip id="workspace.genaiAlias" />
          </div>
          <div className="flex gap-1">
            {QUICK_ALIASES.map((q) => (
              <button
                key={q}
                type="button"
                className={`btn-ghost text-xs ${alias === q ? 'text-accent-700 dark:text-accent-300' : ''}`}
                aria-pressed={alias === q}
                onClick={() => setAlias(q)}
              >
                <span data-i18n-ignore>{q}</span>
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('aliases.version')}
            <select className="input mt-1" value={version} onChange={(e) => setVersion(Number(e.target.value))}>
              {prompt.versions.map((v) => (
                <option key={v.version} value={v.version}>
                  {t('prompts.version', { version: v.version })}
                </option>
              ))}
            </select>
          </label>
            <HelpTip id="workspace.genaiAlias" />
          </div>
          <button type="submit" className="btn-primary" disabled={!valid || put.isPending}>
            {t('aliases.set')}
          </button>
          {!valid && alias.trim() !== '' && <p className="error w-full">{t('aliases.invalid')}</p>}
          {put.isError && (
            <p role="alert" className="error w-full">
              {errorMessage(put.error)}
            </p>
          )}
        </form>
      )}
    </section>
    </>
  );
}

function DiffSection({ prompt }: { prompt: PromptDetail }) {
  const { t } = useTranslation('genai');
  const numbers = prompt.versions.map((v) => v.version);
  const [from, setFrom] = useState(numbers[1] ?? numbers[0] ?? 1);
  const [to, setTo] = useState(numbers[0] ?? 1);
  const [asked, setAsked] = useState<{ from: number; to: number } | null>(null);
  const diff = useQuery({
    queryKey: ['genai-prompt-diff', prompt.id, asked?.from, asked?.to],
    queryFn: () => genaiApi.diff(prompt.id, asked!.from, asked!.to),
    enabled: !!asked,
  });
  return (
    <section aria-labelledby="genai-diff-h" className="card space-y-3">
      <h3 id="genai-diff-h" className="text-sm font-semibold">
        {t('diff.title')} <HelpTip id="workspace.genaiDiff" />
      </h3>
      {numbers.length < 2 ? (
        <p className="hint">{t('diff.needTwo')}</p>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('diff.from')}
            <select className="input mt-1" value={from} onChange={(e) => setFrom(Number(e.target.value))}>
              {numbers.map((n) => (
                <option key={n} value={n}>
                  {t('prompts.version', { version: n })}
                </option>
              ))}
            </select>
          </label>
            <HelpTip id="workspace.genaiDiff" />
          </div>
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('diff.to')}
            <select className="input mt-1" value={to} onChange={(e) => setTo(Number(e.target.value))}>
              {numbers.map((n) => (
                <option key={n} value={n}>
                  {t('prompts.version', { version: n })}
                </option>
              ))}
            </select>
          </label>
            <HelpTip id="workspace.genaiDiff" />
          </div>
          <button type="button" className="btn-secondary" disabled={from === to} onClick={() => setAsked({ from, to })}>
            <GitCompare className="mr-1 inline h-4 w-4" aria-hidden />
            {t('diff.compare')}
          </button>
        </div>
      )}
      {diff.isError && <p role="alert" className="error">{errorMessage(diff.error)}</p>}
      {diff.data && <PromptDiffView diff={diff.data} />}
    </section>
  );
}

function RenderSection({ prompt }: { prompt: PromptDetail }) {
  const { t } = useTranslation('genai');
  const [version, setVersion] = useState(prompt.latest_version);
  const [values, setValues] = useState<Record<string, string>>({});
  const variables = prompt.versions.find((v) => v.version === version)?.variables ?? [];
  const render = useMutation({
    mutationFn: () =>
      genaiApi.render(prompt.id, {
        version,
        variables: Object.fromEntries(variables.filter((n) => values[n] !== undefined && values[n] !== '').map((n) => [n, values[n] ?? ''])),
      }),
  });
  const result = render.data;
  return (
    <section aria-labelledby="genai-render-h" className="card space-y-3">
      <div>
        <h3 id="genai-render-h" className="text-sm font-semibold">
          {t('render.title')}
        </h3>
        <p className="hint">{t('render.intro')}</p>
      </div>
      <HelpLabel help="workspace.genaiPrompt" label={t('render.version')} className="block text-xs">
        <select
          className="input mt-1"
          value={version}
          onChange={(e) => {
            setVersion(Number(e.target.value));
            render.reset();
          }}
        >
          {prompt.versions.map((v) => (
            <option key={v.version} value={v.version}>
              {t('prompts.version', { version: v.version })}
            </option>
          ))}
        </select>
      </HelpLabel>
      {variables.length === 0 ? (
        <p className="hint">{t('render.noVariables')}</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2">
          {variables.map((name) => (
            <label key={name} className="block text-xs">
              <span className="font-mono" data-i18n-ignore>
                {braced(name)}
              </span>
              <textarea
                className="input mt-1 w-full text-xs"
                rows={2}
                value={values[name] ?? ''}
                onChange={(e) => setValues((cur) => ({ ...cur, [name]: e.target.value }))}
              />
            </label>
          ))}
        </div>
      )}
      <button type="button" className="btn-secondary" disabled={render.isPending} onClick={() => render.mutate()}>
        {t('render.run')}
      </button>
      {render.isError && <p role="alert" className="error">{errorMessage(render.error)}</p>}
      {result && (
        <div className="space-y-2">
          <p className="text-xs font-medium">{t('render.result')}</p>
          {result.kind === 'text' ? (
            <CodeBox raw className="max-h-80 whitespace-pre-wrap break-words">
              {result.text}
            </CodeBox>
          ) : (
            <ol className="space-y-2">
              {(result.messages ?? []).map((m, i) => (
                <li key={i} className="space-y-1">
                  <span className="pill-neutral">{t(`role.${m.role}`)}</span>
                  <CodeBox raw className="whitespace-pre-wrap break-words">
                    {m.content}
                  </CodeBox>
                </li>
              ))}
            </ol>
          )}
          {result.missing.length > 0 && (
            <p className="pill-warn">{t('render.missing', { names: result.missing.map(braced).join(', ') })}</p>
          )}
        </div>
      )}
    </section>
  );
}

function LineageSection({ promptId }: { promptId: string }) {
  const { t } = useTranslation('genai');
  const q = useQuery({ queryKey: ['genai-prompt-lineage', promptId], queryFn: () => genaiApi.lineage(promptId) });
  return (
    <section aria-labelledby="genai-lineage-h" className="card space-y-3">
      <div>
        <h3 id="genai-lineage-h" className="text-sm font-semibold">
          {t('lineage.title')} <HelpTip id="workspace.genaiLineage" />
        </h3>
        <p className="hint">{t('lineage.intro')}</p>
      </div>
      {q.isError && <p role="alert" className="error">{errorMessage(q.error)}</p>}
      {q.data && q.data.length === 0 && <p className="hint">{t('lineage.empty')}</p>}
      {q.data && q.data.length > 0 && (
        <ul className="divide-y divide-ink-100 text-sm dark:divide-ink-800">
          {q.data.map((l) => (
            <li key={`${l.kind}-${l.ref}-${l.version}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0">
                <span className="pill-neutral mr-2">{t(`lineage.kind.${l.kind}`)}</span>
                <span className="break-all font-medium" data-i18n-ignore>
                  {l.label || l.ref}
                </span>
                {l.label && l.label !== l.ref && (
                  <span className="ml-2 break-all font-mono text-xs text-ink-500" data-i18n-ignore>
                    {l.ref}
                  </span>
                )}
              </span>
              <span className="flex items-center gap-2 text-xs text-ink-500 dark:text-ink-400">
                <span className="tabular-nums">{t('prompts.version', { version: l.version })}</span>
                <span>{t('lineage.lastSeen', { when: formatRelativeTime(l.last_seen_at) })}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CodeSection({ wsId, name }: { wsId: string; name: string }) {
  const { t } = useTranslation('genai');
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  return (
    <section aria-labelledby="genai-code-h" className="card space-y-3">
      <div>
        <h3 id="genai-code-h" className="text-sm font-semibold">
          {t('code.title')}
        </h3>
        <p className="hint">{t('code.intro')}</p>
      </div>
      <CopyField label={t('code.curl')} value={loadCurl(origin, wsId, name, 'production')} multiline />
      <p className="hint">{t('code.response')}</p>
    </section>
  );
}

export interface PromptDetailViewProps {
  wsId: string;
  promptId: string;
  canWrite: boolean;
  onBack: () => void;
}

export function PromptDetailView({ wsId, promptId, canWrite, onBack }: PromptDetailViewProps) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const detail = useQuery({ queryKey: ['genai-prompt', promptId], queryFn: () => genaiApi.prompt(promptId) });
  const [viewing, setViewing] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const remove = useMutation({
    mutationFn: () => genaiApi.deletePrompt(promptId),
    onSuccess: () => {
      setRemoving(false);
      void qc.invalidateQueries({ queryKey: ['genai-prompts', wsId] });
      qc.removeQueries({ queryKey: ['genai-prompt', promptId] });
      onBack();
    },
  });
  const p = detail.data;
  const latest = p?.latest_version;
  useEffect(() => {
    // A new version becomes the one shown.
    if (latest != null) setViewing(latest);
  }, [latest]);

  const back = (
    <button type="button" className="btn-ghost text-sm" onClick={onBack}>
      <ArrowLeft className="mr-1 inline h-4 w-4" aria-hidden />
      {t('detail.back')}
    </button>
  );
  if (detail.isError) {
    return (
      <div className="space-y-3">
        {back}
        <div className="card space-y-3" role="alert">
          <p className="error">{errorMessage(detail.error)}</p>
          <button type="button" className="btn-secondary" onClick={() => void detail.refetch()}>
            {t('actions.retry')}
          </button>
        </div>
      </div>
    );
  }
  if (!p) {
    return (
      <div className="space-y-3">
        {back}
        <p className="hint">{t('detail.loading')}</p>
      </div>
    );
  }
  const shown = viewing ?? p.latest_version;
  const latestVersion: PromptVersion | null = p.latest;

  return (
    <div className="space-y-5">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="break-all font-mono text-lg font-semibold" data-i18n-ignore>
            {p.name}
          </h2>
          {p.description && (
            <p className="text-sm text-ink-600 dark:text-ink-300" data-i18n-ignore>
              {p.description}
            </p>
          )}
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-500 dark:text-ink-400">
            <span>{t('detail.latest', { version: p.latest_version })}</span>
            <AliasChips aliases={Object.keys(p.aliases).sort()} />
          </p>
        </div>
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-primary" onClick={() => setEditing(true)}>
              <Plus className="mr-1 inline h-4 w-4" aria-hidden />
              {t('detail.newVersion')}
            </button>
            <button
              type="button"
              className="btn-ghost text-danger-700 dark:text-danger-400"
              onClick={() => setRemoving(true)}
            >
              <Trash2 className="mr-1 inline h-4 w-4" aria-hidden />
              {t('detail.delete')}
            </button>
          </div>
        )}
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section aria-labelledby="genai-versions-h" className="card space-y-3 p-0">
          <h3 id="genai-versions-h" className="px-4 pt-4 text-sm font-semibold">
            {t('detail.versions')} <HelpTip id="workspace.genaiPrompt" />
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-ink-200 text-xs text-ink-500 dark:border-ink-800">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">{t('detail.colVersion')}</th>
                  <th scope="col" className="px-4 py-2 font-medium">{t('detail.colMessage')}</th>
                  <th scope="col" className="px-4 py-2 font-medium">{t('detail.colAuthor')}</th>
                  <th scope="col" className="px-4 py-2 font-medium">{t('detail.colDate')}</th>
                  <th scope="col" className="px-4 py-2 font-medium">{t('detail.colAliases')}</th>
                </tr>
              </thead>
              <tbody>
                {p.versions.map((v) => {
                  const current = v.version === shown;
                  return (
                    <tr
                      key={v.version}
                      className={`border-t border-ink-100 align-top dark:border-ink-800 ${current ? 'bg-accent-50/60 dark:bg-accent-950/30' : ''}`}
                    >
                      <td className="px-4 py-2">
                        <button
                          type="button"
                          className="font-mono font-medium text-accent-700 hover:underline dark:text-accent-300"
                          aria-pressed={current}
                          aria-label={t('detail.view', { version: v.version })}
                          onClick={() => setViewing(v.version)}
                        >
                          {t('prompts.version', { version: v.version })}
                        </button>
                      </td>
                      <td className="max-w-[16rem] px-4 py-2">
                        {v.commit_message ? (
                          <span className="break-words" data-i18n-ignore>
                            {v.commit_message}
                          </span>
                        ) : (
                          <span className="text-ink-400">-</span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-xs" data-i18n-ignore>
                        {v.created_by_name ?? '-'}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2 text-xs text-ink-500">{formatDateTime(v.created_at)}</td>
                      <td className="px-4 py-2">
                        <AliasChips aliases={v.aliases} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
        <section aria-label={t('detail.versionTitle', { version: shown })} className="card">
          <VersionContent promptId={p.id} version={shown} />
        </section>
      </div>

      <AliasSection key={`${p.id}-${p.latest_version}`} prompt={p} canWrite={canWrite} />
      <DiffSection key={`diff-${p.latest_version}`} prompt={p} />
      <RenderSection key={`render-${p.latest_version}`} prompt={p} />
      <LineageSection promptId={p.id} />
      <CodeSection wsId={wsId} name={p.name} />

      {editing && (
        <PromptEditorDialog
          open
          onClose={() => setEditing(false)}
          wsId={wsId}
          prompt={{ id: p.id, name: p.name }}
          initial={latestVersion}
          onSaved={() => undefined}
        />
      )}
      <ConfirmDialog
        open={removing}
        title={t('detail.deleteTitle')}
        body={t('detail.deleteBody')}
        confirmLabel={t('detail.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => {
          setRemoving(false);
          remove.reset();
        }}
      />
    </div>
  );
}

/**
 * Account > Connect your editor (`/account?tab=editor`): one key with the right
 * scopes and the copy-paste setup for Claude Code, Cursor and VS Code.
 *
 * The key is created here and kept only in this component's memory, so the
 * snippets can carry it; it is never stored. Without a fresh key they show the
 * placeholder.
 */

import { Check, Copy, PlugZap } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { apiKeysApi, workspacesApi } from '@/api/endpoints';
import { CodeBox } from '@/components/ui/CodeBox';
import { WithHelp } from '@/components/ui/HelpTip';
import {
  EDITOR_CLIENTS,
  EDITOR_KEY_SCOPES,
  editorConfig,
  mcpUrl,
  type EditorClient,
} from './connectEditor.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { copyText } from '@/lib/copyText';

function CopyButton({ text }: { text: string }) {
  const { t } = useTranslation('common');
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn-secondary"
      onClick={() => {
        void copyText(text).then(setDone);
        window.setTimeout(() => setDone(false), 2000);
      }}
    >
      {done ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
      {done ? t('actions.copied') : t('actions.copy')}
    </button>
  );
}

export function ConnectEditorPanel() {
  const { t } = useTranslation('account');
  const qc = useQueryClient();
  const workspaces = useQuery({ queryKey: ['workspaces'], queryFn: () => workspacesApi.list() });
  const [workspaceId, setWorkspaceId] = useState('');
  const [client, setClient] = useState<EditorClient>('claude');
  const [token, setToken] = useState<string | null>(null);
  const url = mcpUrl(window.location.origin);

  const create = useMutation({
    mutationFn: () =>
      apiKeysApi.create({
        name: `editor-${new Date().toISOString().slice(0, 10)}`,
        scopes: [...EDITOR_KEY_SCOPES],
        ...(workspaceId ? { workspace_id: workspaceId } : {}),
      }),
    onSuccess: (resp) => {
      setToken(resp.token);
      void qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });

  const config = editorConfig(client, url, token);

  return (
    <div className="space-y-5">
      <p className="hint">{t('connect.subtitle')}</p>
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="card space-y-4">
          <h2 className="flex items-center gap-1.5 text-sm font-medium text-ink-900 dark:text-ink-50">
            <PlugZap size={14} aria-hidden />
            <WithHelp id="workspace.mcpServer">{t('connect.keyTitle')}</WithHelp>
          </h2>
          <p className="hint">{t('connect.keyBody')}</p>
          <div>
            <label className="field" htmlFor="editor-workspace">
              {t('connect.workspaceLabel')}
            </label>
            <select
              id="editor-workspace"
              className="input"
              value={workspaceId}
              onChange={(e) => setWorkspaceId(e.target.value)}
            >
              <option value="">{t('connect.workspaceAll')}</option>
              {(workspaces.data ?? []).map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </div>
          <p className="hint">{t('connect.scopes')}</p>
          {create.error && <ErrorBanner error={create.error} />}
          {token && (
            <p className="hint" role="status">
              {t('connect.created')}
            </p>
          )}
          <button
            type="button"
            className="btn-primary"
            disabled={create.isPending}
            onClick={() => create.mutate()}
          >
            {create.isPending ? t('connect.creating') : token ? t('connect.createAnother') : t('connect.create')}
          </button>
          <p className="hint">{t('connect.existingKey')}</p>
        </div>

        <div className="card space-y-4">
          <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('connect.configTitle')}</h2>
          <div role="group" aria-label={t('connect.clientLabel')} className="flex flex-wrap gap-2">
            {EDITOR_CLIENTS.map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={client === c}
                className={client === c ? 'btn-primary' : 'btn-secondary'}
                onClick={() => setClient(c)}
              >
                {t(`connect.client.${c}`)}
              </button>
            ))}
          </div>
          <p className="hint">
            {config.file ? t('connect.intoFile', { file: config.file }) : t('connect.intoTerminal')}
          </p>
          <CodeBox raw>{config.text}</CodeBox>
          {!token && <p className="hint">{t('connect.placeholderHint')}</p>}
          <div className="flex justify-end">
            <CopyButton text={config.text} />
          </div>
          <div className="space-y-1 border-t border-ink-200 pt-3 dark:border-ink-800">
            <h3 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('connect.tryTitle')}</h3>
            <p className="hint">{t('connect.tryBody')}</p>
            <p className="font-mono text-xs text-ink-700 dark:text-ink-300">{t('connect.tryPrompt')}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

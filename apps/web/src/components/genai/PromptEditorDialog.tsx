/** Create a prompt (its version 1) or save a new version of one. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { errorMessage } from '@/api/client';
import { genaiApi } from '@/api/genai';
import type { PromptContent, PromptKind, PromptMessage, PromptRole, PromptVersion } from '@/api/genai';
import { braced, contentVariables, parseSettings } from './helpers';
import { HelpLabel } from '@/components/deploy/HelpLabel';

const ROLES: PromptRole[] = ['system', 'user', 'assistant', 'tool'];

export interface PromptEditorDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  /** Absent: create a new prompt. Present: save a new version of it. */
  prompt?: { id: string; name: string };
  /** Content the form starts from (the latest version when adding one). */
  initial?: PromptVersion | null;
  onSaved: (promptId: string) => void;
}

export function PromptEditorDialog({ open, onClose, wsId, prompt, initial, onSaved }: PromptEditorDialogProps) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const creating = !prompt;
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [kind, setKind] = useState<PromptKind>(initial?.kind ?? 'text');
  const [template, setTemplate] = useState(initial?.template ?? '');
  const [messages, setMessages] = useState<PromptMessage[]>(
    initial?.messages && initial.messages.length
      ? initial.messages.map((m) => ({ role: m.role, content: m.content }))
      : [
          { role: 'system', content: '' },
          { role: 'user', content: '' },
        ],
  );
  const [settings, setSettings] = useState(
    initial?.model_settings ? JSON.stringify(initial.model_settings, null, 2) : '',
  );
  const [commit, setCommit] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const variables = contentVariables(kind, template, messages);
  const hasContent = kind === 'text' ? template.trim() !== '' : messages.some((m) => m.content.trim() !== '');

  const save = useMutation({
    mutationFn: async () => {
      const parsed = parseSettings(settings);
      if (!parsed.ok) throw new Error(t('editor.settingsInvalid'));
      const content: PromptContent = {
        kind,
        ...(kind === 'text' ? { template } : { messages: messages.filter((m) => m.content.trim() !== '') }),
        ...(parsed.value ? { model_settings: parsed.value } : {}),
        ...(commit.trim() ? { commit_message: commit.trim() } : {}),
      };
      if (prompt) {
        await genaiApi.createVersion(prompt.id, content);
        return prompt.id;
      }
      const created = await genaiApi.createPrompt(wsId, {
        name: name.trim(),
        ...(description.trim() ? { description: description.trim() } : {}),
        ...content,
      });
      return created.id;
    },
    onSuccess: (id) => {
      void qc.invalidateQueries({ queryKey: ['genai-prompts', wsId] });
      void qc.invalidateQueries({ queryKey: ['genai-prompt', id] });
      onSaved(id);
      onClose();
    },
    onError: (e) => setFormError(errorMessage(e)),
  });

  const setMessage = (i: number, patch: Partial<PromptMessage>) =>
    setMessages((cur) => cur.map((m, j) => (j === i ? { ...m, ...patch } : m)));

  const canSave = hasContent && (!creating || name.trim() !== '') && !save.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={prompt ? t('editor.versionTitle', { name: prompt.name }) : t('editor.createTitle')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={!canSave}
            onClick={() => {
              setFormError(null);
              save.mutate();
            }}
          >
            {save.isPending ? t('editor.saving') : creating ? t('editor.create') : t('editor.saveVersion')}
          </button>
        </>
      }
    >
      <div className="space-y-4">
        {creating && (
          <>
            <HelpLabel help="deploy.genaiPromptName" label={t('editor.name')} className="block text-xs font-medium">
              <input
                className="input mt-1 w-full font-mono"
                value={name}
                maxLength={80}
                autoFocus
                spellCheck={false}
                onChange={(e) => setName(e.target.value.toLowerCase())}
              />
              <span className="hint mt-1 block">{t('editor.nameHint')}</span>
            </HelpLabel>
            <HelpLabel help="deploy.genaiPromptDescription" label={t('editor.description')} className="block text-xs font-medium">
              <input
                className="input mt-1 w-full"
                value={description}
                maxLength={500}
                onChange={(e) => setDescription(e.target.value)}
              />
            </HelpLabel>
          </>
        )}

        <div className="space-y-1">
          <span className="block text-xs font-medium">{t('editor.format')}</span>
          <SegmentedControl<PromptKind>
            aria-label={t('editor.format')}
            value={kind}
            onChange={setKind}
            options={[
              { value: 'text', label: t('kind.text') },
              { value: 'chat', label: t('kind.chat') },
            ]}
          />
        </div>

        {kind === 'text' ? (
          <HelpLabel help="deploy.genaiTemplate" label={t('editor.template')} className="block text-xs font-medium">
            <textarea
              className="input mt-1 min-h-[8rem] w-full font-mono text-xs"
              rows={8}
              value={template}
              spellCheck={false}
              onChange={(e) => setTemplate(e.target.value)}
            />
            <span className="hint mt-1 block">{t('editor.templateHint')}</span>
          </HelpLabel>
        ) : (
          <fieldset className="space-y-2">
            <legend className="text-xs font-medium">{t('editor.messages')}</legend>
            {messages.map((m, i) => (
              <div key={i} className="card-tight space-y-2">
                <div className="flex flex-wrap items-end gap-2">
                  <div className="flex items-center gap-1">
                    <label className="text-xs">
                    {t('editor.role')}
                    <select
                      className="input mt-1"
                      value={m.role}
                      aria-label={t('editor.roleOf', { n: i + 1 })}
                      onChange={(e) => setMessage(i, { role: e.target.value as PromptRole })}
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>
                          {t(`role.${r}`)}
                        </option>
                      ))}
                    </select>
                  </label>
                    <HelpTip id="deploy.genaiRole" />
                  </div>
                  {messages.length > 1 && (
                    <button
                      type="button"
                      className="btn-ghost ml-auto"
                      aria-label={t('editor.removeMessage', { n: i + 1 })}
                      onClick={() => setMessages((cur) => cur.filter((_, j) => j !== i))}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </button>
                  )}
                </div>
                <textarea
                  className="input min-h-[4rem] w-full font-mono text-xs"
                  rows={3}
                  value={m.content}
                  spellCheck={false}
                  aria-label={t('editor.contentOf', { n: i + 1 })}
                  onChange={(e) => setMessage(i, { content: e.target.value })}
                />
              </div>
            ))}
            {messages.length < 50 && (
              <button
                type="button"
                className="btn-secondary text-xs"
                onClick={() => setMessages((cur) => [...cur, { role: 'user', content: '' }])}
              >
                <Plus className="mr-1 inline h-3.5 w-3.5" aria-hidden />
                {t('editor.addMessage')}
              </button>
            )}
            <p className="hint">{t('editor.templateHint')}</p>
          </fieldset>
        )}

        <div className="space-y-1">
          <span className="block text-xs font-medium">
            {t('editor.variables')} <HelpTip id="workspace.genaiVariables" />
          </span>
          {variables.length ? (
            <ul className="flex flex-wrap gap-1.5" data-i18n-ignore>
              {variables.map((v) => (
                <li key={v} className="pill-accent font-mono">
                  {braced(v)}
                </li>
              ))}
            </ul>
          ) : (
            <p className="hint">{t('editor.noVariables')}</p>
          )}
        </div>

        <HelpLabel help="workspace.genaiModelSettings" label={<span className="inline-flex items-center gap-1">{t('editor.settings')}</span>} className="block text-xs font-medium">
          <textarea
            className="input mt-1 w-full font-mono text-xs"
            rows={3}
            value={settings}
            spellCheck={false}
            placeholder={'{"temperature": 0.2, "max_tokens": 400}'}
            onChange={(e) => setSettings(e.target.value)}
          />
          {!parseSettings(settings).ok && (
            <span className="error mt-1 block">{t('editor.settingsInvalid')}</span>
          )}
        </HelpLabel>

        <HelpLabel help="deploy.genaiCommit" label={t('editor.commit')} className="block text-xs font-medium">
          <input
            className="input mt-1 w-full"
            value={commit}
            maxLength={500}
            placeholder={t('editor.commitPlaceholder')}
            onChange={(e) => setCommit(e.target.value)}
          />
        </HelpLabel>

        {formError && (
          <p role="alert" className="error">
            {formError}
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** Create a destination (admins): the fields depend on the kind. Secrets are never shown again. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { actionsApi, predSchedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ActionDestination, ActionKind, ActionTrigger } from '@/api/types';
import { CopyField } from '@/components/deploy/CopyField';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { destinationValid, dyn, kindFields } from './actions.helpers';
import { RecipePanel } from './RecipePanel';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300';
const KINDS: ActionKind[] = ['slack', 'teams', 'pagerduty', 'telegram', 'zapier', 'make', 'n8n', 'webhook', 'email'];

export function DestinationForm({
  workspaceId,
  trigger,
  onCreated,
  onCancel,
}: {
  workspaceId: string;
  trigger: ActionTrigger;
  onCreated: (d: ActionDestination) => void;
  onCancel?: () => void;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [kind, setKind] = useState<ActionKind>('slack');
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [secret, setSecret] = useState('');
  const [botToken, setBotToken] = useState('');
  const [chatId, setChatId] = useState('');
  const [routingKey, setRoutingKey] = useState('');
  const [userIds, setUserIds] = useState<string[]>([]);
  const [created, setCreated] = useState<ActionDestination | null>(null);
  const fields = kindFields(kind);
  const members = useQuery({
    queryKey: ['pred-recipients', workspaceId],
    queryFn: () => predSchedulesApi.recipients(workspaceId),
    enabled: kind === 'email',
  });

  const save = useMutation({
    mutationFn: () =>
      actionsApi.createDestination(workspaceId, {
        name: name.trim(),
        kind,
        url: fields.includes('url') ? url.trim() : undefined,
        secret: secret.trim() || undefined,
        bot_token: fields.includes('bot_token') ? botToken.trim() : undefined,
        routing_key: fields.includes('routing_key') ? routingKey.trim() : undefined,
        chat_id: fields.includes('chat_id') ? chatId.trim() : undefined,
        user_ids: fields.includes('user_ids') ? userIds : undefined,
      }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['actions', 'destinations'] });
      if (d.signing_secret) setCreated(d);
      else onCreated(d);
    },
  });

  if (created?.signing_secret) {
    return (
      <div className="space-y-2" data-testid="destination-created">
        <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('actions.destination.secretOnce')}</p>
        <CopyField label={t('actions.destination.signingSecret')} value={created.signing_secret} />
        <Button variant="primary" onClick={() => onCreated(created)}>
          {t('actions.destination.done')}
        </Button>
      </div>
    );
  }

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (destinationValid(kind, name, { url, bot_token: botToken, chat_id: chatId, user_ids: userIds, routing_key: routingKey }))
          save.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="dest-kind" className={LABEL}>
            {t('actions.destination.kind')}
          </label>
            <HelpTip id="deploy.actDestKind" />
          </div>
          <Select
            id="dest-kind"
            value={kind}
            onChange={(v) => setKind(v as ActionKind)}
            options={KINDS.map((k) => ({ value: k, label: dyn(t, `actions.kind.${k}`) }))}
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="dest-name" className={LABEL}>
            {t('actions.destination.name')}
          </label>
            <HelpTip id="deploy.actDestName" />
          </div>
          <input id="dest-name" className={FIELD} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </div>
      </div>
      {fields.includes('url') && (
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="dest-url" className={LABEL}>
            {dyn(t, `actions.destination.url.${kind}`)}
          </label>
            <HelpTip id="deploy.actDestUrl" />
          </div>
          <input
            id="dest-url"
            className={FIELD}
            value={url}
            inputMode="url"
            autoComplete="off"
            placeholder="https://"
            onChange={(e) => setUrl(e.target.value)}
          />
          <p className="mt-1 text-[11px] text-ink-500">{t('actions.destination.publicOnly')}</p>
        </div>
      )}
      {fields.includes('secret') && (
        <div>
          <span className="inline-flex items-center gap-1"><label htmlFor="dest-secret" className={`${LABEL} inline-flex items-center gap-1`}>
            {t('actions.destination.secret')}</label><HelpTip id="deploy.actionSignature" /></span>
          <input
            id="dest-secret"
            type="password"
            className={FIELD}
            autoComplete="new-password"
            value={secret}
            placeholder={t('actions.destination.secretAuto')}
            onChange={(e) => setSecret(e.target.value)}
          />
        </div>
      )}
      {fields.includes('routing_key') && (
        <div>
          <label htmlFor="dest-routing-key" className={LABEL}>
            {t('actions.destination.routingKey')}
          </label>
          <input
            id="dest-routing-key"
            type="password"
            className={FIELD}
            autoComplete="off"
            value={routingKey}
            onChange={(e) => setRoutingKey(e.target.value)}
          />
          <p className="mt-1 text-[11px] text-ink-500">{t('actions.destination.routingKeyHint')}</p>
        </div>
      )}
      {fields.includes('bot_token') && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="dest-token" className={LABEL}>
              {t('actions.destination.botToken')}
            </label>
              <HelpTip id="deploy.actBotToken" />
            </div>
            <input
              id="dest-token"
              type="password"
              className={FIELD}
              autoComplete="off"
              value={botToken}
              onChange={(e) => setBotToken(e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="dest-chat" className={LABEL}>
              {t('actions.destination.chatId')}
            </label>
              <HelpTip id="deploy.actChatId" />
            </div>
            <input id="dest-chat" className={FIELD} value={chatId} onChange={(e) => setChatId(e.target.value)} />
          </div>
        </div>
      )}
      {fields.includes('user_ids') && (
        <fieldset>
          <legend className={LABEL}>{t('actions.destination.members')}</legend>
          <div className="max-h-40 space-y-1 overflow-auto">
            {(members.data?.items ?? []).map((m) => (
              <label key={m.id} className="flex items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  checked={userIds.includes(m.id)}
                  onChange={(e) =>
                    setUserIds((cur) => (e.target.checked ? [...cur, m.id] : cur.filter((x) => x !== m.id)))
                  }
                />
                <span className="min-w-0 truncate">
                  {m.name} <span className="text-ink-500">{m.email}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <RecipePanel kind={kind} trigger={trigger} />
      {save.isError && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(save.error)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          variant="primary"
          disabled={
            save.isPending ||
            !destinationValid(kind, name, { url, bot_token: botToken, chat_id: chatId, user_ids: userIds, routing_key: routingKey })
          }
        >
          {t('actions.destination.save')}
        </Button>
        {onCancel && <Button onClick={onCancel}>{t('actions.cancel')}</Button>}
      </div>
    </form>
  );
}

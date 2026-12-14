/**
 * Stream consumers: read messages from a queue (the app's own, Redis Streams
 * or Kafka), score them with this deployment and write the answers back.
 * Passwords are sent once and never shown again (`has_secret` only).
 */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Play, Plus, Radio, Square, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { streamConsumersApi } from '@/api/endpoints';
import type { StreamConsumer, StreamConsumerCreate, StreamKind } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { settingsPath } from '@/nav/settingsSections';
import { HINT, INPUT, LABEL, NUM_INPUT, numOrNull, streamTone } from './servingUi';

export interface StreamsCardProps {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
}

export function StreamsCard({ deploymentId, workspaceId, canWrite }: StreamsCardProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['stream-consumers', deploymentId] as const;
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<StreamConsumer | null>(null);
  const list = useQuery({
    queryKey: key,
    queryFn: () => streamConsumersApi.list(deploymentId),
    refetchInterval: (q) => (q.state.status === 'error' ? false : 15_000),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const toggle = useMutation({
    mutationFn: (c: StreamConsumer) =>
      c.enabled ? streamConsumersApi.stop(c.id) : streamConsumersApi.start(c.id),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => streamConsumersApi.remove(id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });

  const data = list.data;
  const cap = data?.limits.max_stream_consumers ?? null;
  const full = data != null && cap != null && data.limits.consumers >= cap;

  return (
    <Card
      header={
        <>
          <Radio className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.streamConsumer">{t('serving.streams.title')}</WithHelp>
          {canWrite && (
            <Button className="ml-auto" icon={Plus} disabled={!data || full} onClick={() => setAdding(true)}>
              {t('serving.streams.add')}
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-3">
        <p className={HINT}>{t('serving.streams.hint')}</p>
        {data && cap != null && (
          <p className={HINT}>
            {t('serving.streams.limits', { used: data.limits.consumers, max: cap })}{' '}
            <Link
              to={settingsPath(workspaceId, 'usage')}
              className="text-accent-600 hover:underline dark:text-accent-400"
            >
              {t('serving.limitsLink')}
            </Link>
          </p>
        )}
        {list.isError && (
          <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
            {errorMessage(list.error)}
          </p>
        )}
        {data && data.items.length === 0 && <p className={HINT}>{t('serving.streams.empty')}</p>}
        {data && data.items.length > 0 && (
          <ul className="space-y-2.5" aria-label={t('serving.streams.title')}>
            {data.items.map((c) => (
              <li
                key={c.id}
                className="rounded-xl border border-[#ececef] bg-white p-3 dark:border-ink-800 dark:bg-ink-900"
              >
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                  <span className="min-w-0 break-words text-[13.5px] font-medium text-ink-900 dark:text-ink-50">
                    {c.name}
                  </span>
                  <StatusChip tone={streamTone[c.state]}>{t(`serving.streamState.${c.state}`)}</StatusChip>
                  <span className={HINT}>{t(`serving.streams.kind.${c.kind}`)}</span>
                </div>
                <p className="mt-1 break-all font-mono text-[12px] text-ink-600 dark:text-ink-300">
                  {c.input}
                  {' -> '}
                  {c.output ?? t('serving.streams.tableOnly')}
                </p>
                <p className={`mt-1 ${HINT}`}>
                  {t('serving.streams.counters', {
                    messages: formatInteger(c.processed_messages),
                    rows: formatInteger(c.processed_rows),
                    errors: formatInteger(c.error_count),
                  })}
                  {c.last_message_at
                    ? ` · ${t('serving.streams.lastMessage', { date: formatDateTime(c.last_message_at) })}`
                    : ''}
                </p>
                {c.last_error && (
                  <p className="mt-1 break-words text-[12px] text-danger-700 dark:text-danger-500">{c.last_error}</p>
                )}
                {canWrite && (
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    <Button
                      icon={c.enabled ? Square : Play}
                      disabled={toggle.isPending}
                      onClick={() => toggle.mutate(c)}
                    >
                      {c.enabled ? t('serving.streams.stop') : t('serving.streams.start')}
                    </Button>
                    <Button
                      variant="ghost"
                      icon={Trash2}
                      onClick={() => {
                        remove.reset();
                        setRemoving(c);
                      }}
                    >
                      {t('serving.streams.remove')}
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {toggle.error && (
          <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
            {errorMessage(toggle.error)}
          </p>
        )}
      </div>
      {adding && data && (
        <AddConsumerDialog
          deploymentId={deploymentId}
          platformAvailable={data.platform_available}
          kafkaAvailable={data.kafka_available}
          onClose={() => setAdding(false)}
          onDone={() => {
            setAdding(false);
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={t('serving.streams.removeTitle')}
        body={t('serving.streams.removeBody', { name: removing?.name ?? '' })}
        confirmLabel={t('serving.streams.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => setRemoving(null)}
      />
    </Card>
  );
}

function AddConsumerDialog({
  deploymentId,
  platformAvailable,
  kafkaAvailable,
  onClose,
  onDone,
}: {
  deploymentId: string;
  platformAvailable: boolean;
  kafkaAvailable: boolean;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [kind, setKind] = useState<StreamKind>(platformAvailable ? 'platform' : 'redis_streams');
  const [name, setName] = useState('');
  const [input, setInput] = useState('');
  const [output, setOutput] = useState('');
  const [group, setGroup] = useState('');
  const [start, setStart] = useState<'latest' | 'earliest'>('latest');
  const [url, setUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [maxBatch, setMaxBatch] = useState('');
  const [maxPerSecond, setMaxPerSecond] = useState('');
  const external = kind !== 'platform';
  const valid = name.trim() !== '' && input.trim() !== '' && (!external || url.trim() !== '');

  const create = useMutation({
    mutationFn: () => {
      const body: StreamConsumerCreate = { name: name.trim(), kind, input: input.trim(), start };
      if (output.trim()) body.output = output.trim();
      if (group.trim()) body.group = group.trim();
      const b = numOrNull(maxBatch);
      const r = numOrNull(maxPerSecond);
      if (b != null) body.max_batch = Math.round(b);
      if (r != null) body.max_per_second = r;
      if (external) {
        body.url = url.trim();
        if (username.trim()) body.username = username.trim();
        if (password) body.password = password;
      }
      return streamConsumersApi.create(deploymentId, body);
    },
    onSuccess: () => {
      // The password leaves the browser once; do not keep it in memory.
      setPassword('');
      onDone();
    },
  });

  const field = (id: string, label: string, value: string, set: (v: string) => void, extra?: { type?: string; placeholder?: string; hint?: string }) => (
    <div className="space-y-1">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        type={extra?.type ?? 'text'}
        autoComplete={extra?.type === 'password' ? 'new-password' : 'off'}
        placeholder={extra?.placeholder}
        className={INPUT}
        value={value}
        onChange={(e) => set(e.target.value)}
      />
      {extra?.hint && <p className={HINT}>{extra.hint}</p>}
    </div>
  );

  return (
    <Dialog
      open
      onClose={onClose}
      title={t('serving.streams.addTitle')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!valid || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? t('serving.streams.adding') : t('serving.streams.add')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {field('sc-name', t('serving.streams.name'), name, setName)}
        <div className="space-y-1">
          <span className={LABEL}>{t('serving.streams.source')}</span>
          <SegmentedControl
            aria-label={t('serving.streams.source')}
            value={kind}
            onChange={setKind}
            options={[
              {
                value: 'platform',
                label: t('serving.streams.kind.platform'),
                disabled: !platformAvailable,
                title: platformAvailable ? undefined : t('serving.streams.platformOff'),
              },
              { value: 'redis_streams', label: t('serving.streams.kind.redis_streams') },
              {
                value: 'kafka',
                label: t('serving.streams.kind.kafka'),
                disabled: !kafkaAvailable,
                title: kafkaAvailable ? undefined : t('serving.streams.kafkaOff'),
              },
            ]}
          />
          <p className={HINT}>{t(`serving.streams.kindHint.${kind}`)}</p>
        </div>
        {field('sc-input', t('serving.streams.input'), input, setInput, {
          placeholder: kind === 'kafka' ? 'orders' : 'orders:in',
        })}
        {field('sc-output', t('serving.streams.output'), output, setOutput, {
          hint: t('serving.streams.outputHint'),
        })}
        {external &&
          field('sc-url', t(kind === 'kafka' ? 'serving.streams.bootstrap' : 'serving.streams.redisUrl'), url, setUrl, {
            placeholder: kind === 'kafka' ? 'broker1.example.com:9092' : 'rediss://redis.example.com:6380/0',
            hint: t('serving.streams.hostsHint'),
          })}
        {external && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {field('sc-user', t('serving.streams.username'), username, setUsername)}
            {field('sc-pass', t('serving.streams.password'), password, setPassword, { type: 'password' })}
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1"><label htmlFor="sc-group" className={LABEL}>
              {t('serving.streams.group')}</label><HelpTip id="deploy.consumerGroup" /></span>
            <input id="sc-group" className={INPUT} value={group} onChange={(e) => setGroup(e.target.value)} />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="sc-start" className={LABEL}>
              {t('serving.streams.startFrom')}
            </label>
              <HelpTip id="deploy.srvStartFrom" />
            </div>
            <Select
              id="sc-start"
              value={start}
              onChange={(v) => setStart(v as 'latest' | 'earliest')}
              options={[
                { value: 'latest', label: t('serving.streams.startLatest') },
                { value: 'earliest', label: t('serving.streams.startEarliest') },
              ]}
            />
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="sc-batch" className={LABEL}>
              {t('serving.streams.maxBatch')}
            </label>
              <HelpTip id="deploy.srvMaxBatch" />
            </div>
            <input
              id="sc-batch"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={maxBatch}
              onChange={(e) => setMaxBatch(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="sc-rate" className={LABEL}>
              {t('serving.streams.maxPerSecond')}
            </label>
              <HelpTip id="deploy.srvMaxRate" />
            </div>
            <input
              id="sc-rate"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={maxPerSecond}
              onChange={(e) => setMaxPerSecond(e.target.value)}
            />
          </div>
        </div>
        {create.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(create.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

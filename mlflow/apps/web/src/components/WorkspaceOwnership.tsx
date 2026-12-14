import { HelpLabel } from '@/components/ui/HelpLabel';
import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { KeyRound, Send, UserCog } from 'lucide-react';
import { membersApi, ownershipApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useAuthStore } from '@/state/auth';

function fmtDate(iso: string): string {
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

/**
 * Settings > General: who owns the workspace, hand it to someone else
 * (member or email, accepted by the recipient within 7 days), cancel an
 * offer, and the superuser path when the owner's account is gone.
 */
export function WorkspaceOwnership({ wsId }: { wsId: string }) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const me = useAuthStore((s) => s.user);
  const own = useQuery({
    queryKey: ['ownership', wsId],
    queryFn: () => ownershipApi.get(wsId),
    enabled: !!wsId,
    retry: false,
  });
  const members = useQuery({
    queryKey: ['members', wsId],
    queryFn: () => membersApi.list(wsId),
    enabled: !!wsId,
    retry: false,
  });
  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const [open, setOpen] = useState(false);
  const cancel = useMutation({
    mutationFn: (id: string) => ownershipApi.cancel(wsId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ownership', wsId] }),
  });

  if (!own.data) return null;
  const o = own.data;
  const candidates = (members.data ?? []).filter((m) => m.is_active && m.user_id !== o.owner_user_id);

  return (
    <section className="space-y-4" aria-labelledby={`own-${wsId}`}>
      <SectionHeader
        id={`own-${wsId}`}
        title={t('ownership.title')}
        description={t('ownership.subtitle')}
        help={<HelpTip id="workspace.owner" />}
      />
      <div className="card space-y-3">
        {o.owner_active ? (
          <p className="text-sm text-ink-900 dark:text-ink-50">
            {o.you_are_owner
              ? t('ownership.ownerYou')
              : t('ownership.ownerIs', { name: o.owner_name ?? o.owner_email ?? '' })}
          </p>
        ) : (
          <div role="status">
            <h3 className="text-sm font-medium text-danger-700 dark:text-danger-500">
              {t('ownership.ownerGoneTitle')}
            </h3>
            {o.can_recover ? <p className="hint">{t('ownership.ownerGoneBody')}</p> : null}
          </div>
        )}

        {o.pending ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
            <div className="min-w-0">
              <h3 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('ownership.pendingTitle')}</h3>
              <p className="hint">
                {t('ownership.pendingBody', { who: o.pending.to_email, date: fmtDate(o.pending.expires_at) })}
              </p>
              {cancel.error ? (
                <p role="alert" className="error">
                  {errorMessage(cancel.error)}
                </p>
              ) : null}
            </div>
            {o.can_transfer ? (
              <Button disabled={cancel.isPending} onClick={() => cancel.mutate(o.pending!.id)}>
                {cancel.isPending ? t('ownership.cancelling') : t('ownership.cancelButton')}
              </Button>
            ) : null}
          </div>
        ) : o.can_transfer ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="hint min-w-0 flex-1">{t('ownership.transferBody')}</p>
            <Button icon={UserCog} onClick={() => setOpen(true)}>
              {t('ownership.transferButton')}
            </Button>
          </div>
        ) : null}

        {o.can_recover && me?.is_superuser ? <RecoverForm wsId={wsId} candidates={candidates} /> : null}
      </div>
      {open ? <TransferDialog wsId={wsId} wsName={ws.data?.name ?? ''} candidates={candidates} onClose={() => setOpen(false)} /> : null}
    </section>
  );
}

interface Candidate {
  user_id: string;
  email: string;
  display_name: string | null;
}

function label(m: Candidate): string {
  return m.display_name ? `${m.display_name} (${m.email})` : m.email;
}

function TransferDialog({
  wsId,
  wsName,
  candidates,
  onClose,
}: {
  wsId: string;
  wsName: string;
  candidates: Candidate[];
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const memberId = useId();
  const emailId = useId();
  const [member, setMember] = useState('');
  const [email, setEmail] = useState('');
  const [leave, setLeave] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const impact = useQuery({
    queryKey: ['ownership-impact', wsId],
    queryFn: () => ownershipApi.impact(wsId),
    retry: false,
  });
  const send = useMutation({
    mutationFn: () =>
      ownershipApi.propose(wsId, {
        ...(member ? { to_user_id: member } : { to_email: email.trim() }),
        leave_workspace: leave,
        confirm_impact: confirmed,
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['ownership', wsId] });
      onClose();
    },
  });
  const hasRecipient = !!member || email.trim().includes('@');
  const imp = impact.data;
  const redo = imp ? [...imp.connections_to_reconnect, ...imp.secrets_to_replace] : [];

  return (
    <Dialog open onClose={onClose} title={t('ownership.dialogTitle', { name: wsName })} description={t('ownership.dialogIntro')}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (hasRecipient && confirmed) send.mutate();
        }}
      >
        <div>
          <HelpLabel htmlFor={memberId} help="workspace.woNewOwner">
            {t('ownership.memberLabel')}
          </HelpLabel>
          <Select
            id={memberId}
            value={member}
            onChange={(v) => {
              setMember(v);
              if (v) setEmail('');
            }}
            options={[
              { value: '', label: t('ownership.memberPlaceholder') },
              ...candidates.map((m) => ({ value: m.user_id, label: label(m) })),
            ]}
          />
        </div>
        <div>
          <HelpLabel htmlFor={emailId} help="workspace.woInviteEmail">
            {t('ownership.emailLabel')}
          </HelpLabel>
          <input
            id={emailId}
            type="email"
            className="input"
            value={email}
            placeholder={t('ownership.emailPlaceholder')}
            onChange={(e) => {
              setEmail(e.target.value);
              if (e.target.value) setMember('');
            }}
          />
          <p className="hint">{t('ownership.emailHint')}</p>
        </div>
        <span className="inline-flex items-center gap-1.5"><label className="flex items-start gap-2 text-sm text-ink-800 dark:text-ink-100">
          <Checkbox checked={leave} onChange={setLeave} aria-label={t('ownership.leaveLabel')} />
          <span>{t('ownership.leaveLabel')}</span>
        </label><HelpTip id="workspace.woLeave" /></span>

        <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-700" aria-live="polite">
          <h3 className="flex items-center gap-1.5 text-sm font-medium text-ink-900 dark:text-ink-50">
            <KeyRound className="h-4 w-4" aria-hidden />
            {t('ownership.impactTitle')}
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px] text-ink-700 dark:text-ink-200">
            <li>{t('ownership.impactOwner')}</li>
            {imp ? (
              <li>
                {imp.api_keys_to_revoke.length
                  ? t('ownership.impactKeys', { count: imp.api_keys_to_revoke.length })
                  : t('ownership.impactNoKeys')}
              </li>
            ) : null}
            {redo.length ? (
              <li>
                {t('ownership.impactReconnect')}{' '}
                <strong>{redo.map((i) => i.name).join(', ')}</strong>
              </li>
            ) : null}
          </ul>
        </div>
        <span className="inline-flex items-center gap-1.5"><label className="flex items-start gap-2 text-sm text-ink-800 dark:text-ink-100">
          <Checkbox checked={confirmed} onChange={setConfirmed} aria-label={t('ownership.impactConfirm')} />
          <span>{t('ownership.impactConfirm')}</span>
        </label><HelpTip id="workspace.woConfirm" /></span>
        {send.error ? (
          <p role="alert" className="error">
            {errorMessage(send.error)}
          </p>
        ) : null}
        <div className="flex items-center justify-end gap-2 pt-2">
          <button type="button" className="btn-ghost" onClick={onClose}>
            {t('common:cancel', { defaultValue: 'Cancel' })}
          </button>
          <Button
            type="submit"
            variant="primary"
            icon={Send}
            disabled={!hasRecipient || !confirmed || send.isPending}
          >
            {send.isPending ? t('ownership.sending') : t('ownership.send')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function RecoverForm({ wsId, candidates }: { wsId: string; candidates: Candidate[] }) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const memberId = useId();
  const reasonId = useId();
  const [member, setMember] = useState('');
  const [reason, setReason] = useState('');
  const recover = useMutation({
    mutationFn: () => ownershipApi.recover(wsId, { user_id: member, reason: reason.trim() }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ownership', wsId] }),
  });
  return (
    <form
      className="space-y-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700"
      onSubmit={(e) => {
        e.preventDefault();
        if (member && reason.trim().length >= 10) recover.mutate();
      }}
    >
      <h3 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('ownership.recoverTitle')}</h3>
      <div>
        <HelpLabel htmlFor={memberId} help="workspace.woNewOwner">
          {t('ownership.recoverMember')}
        </HelpLabel>
        <Select
          id={memberId}
          value={member}
          onChange={setMember}
          options={[
            { value: '', label: t('ownership.memberPlaceholder') },
            ...candidates.map((m) => ({ value: m.user_id, label: label(m) })),
          ]}
        />
      </div>
      <div>
        <HelpLabel htmlFor={reasonId} help="workspace.woRecoverReason">
          {t('ownership.recoverReason')}
        </HelpLabel>
        <input
          id={reasonId}
          className="input"
          value={reason}
          maxLength={500}
          onChange={(e) => setReason(e.target.value)}
        />
        <p className="hint">{t('ownership.recoverReasonHint')}</p>
      </div>
      {recover.error ? (
        <p role="alert" className="error">
          {errorMessage(recover.error)}
        </p>
      ) : null}
      <Button type="submit" variant="primary" disabled={!member || reason.trim().length < 10 || recover.isPending}>
        {recover.isPending ? t('ownership.recovering') : t('ownership.recoverButton')}
      </Button>
    </form>
  );
}

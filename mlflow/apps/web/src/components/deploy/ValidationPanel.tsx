/**
 * Independent model validation: the "Validation" panel of an endpoint (status,
 * findings, decision), the emergency-override banner, and the workspace inbox
 * of validations (Models > Approvals).
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CircleAlert, ClipboardCheck, ShieldAlert } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { validationApi } from '@/api/endpoints';
import type {
  FindingSeverity,
  ModelValidation,
  ValidationDecision,
  ValidationFinding,
  ValidationOverride,
  ValidationState,
} from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatDateTime } from '@/i18n/format';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

const STATE_TONE: Record<ValidationState | 'none' | 'not_required', ChipTone> = {
  not_required: 'neutral',
  none: 'warn',
  open: 'accent',
  approved: 'success',
  approved_conditions: 'warn',
  rejected: 'danger',
};
const SEVERITY_TONE: Record<FindingSeverity, ChipTone> = {
  high: 'danger',
  medium: 'warn',
  low: 'neutral',
};

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ['validation'] });
    void qc.invalidateQueries({ queryKey: ['deployments'] });
  };
}

/** Red banner while an emergency override flags the endpoint. */
export function ValidationOverrideBanner({ override }: { override: ValidationOverride | null | undefined }) {
  const { t } = useTranslation('deploy');
  if (!override) return null;
  return (
    <div
      role="alert"
      data-testid="validation-override-banner"
      className="flex items-start gap-2 rounded-xl border border-danger-300 bg-danger-50 px-3.5 py-3 text-[13px] text-danger-800 dark:border-danger-700 dark:bg-danger-950 dark:text-danger-200"
    >
      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0">
        <p className="font-semibold">
          <WithHelp id="deploy.emergencyOverride">{t('validation.overrideTitle')}</WithHelp>
        </p>
        <p>
          {t('validation.overrideBody', {
            name: override.by?.name ?? '-',
            when: formatDateTime(override.at),
          })}
        </p>
        <p className="mt-0.5 break-words">{t('validation.overrideReason', { reason: override.reason ?? '' })}</p>
      </div>
    </div>
  );
}

type TextDialogProps = {
  title: string;
  label: string;
  hint?: string;
  min: number;
  confirm: string;
  onSubmit: (text: string) => Promise<unknown>;
  onClose: () => void;
};

function TextDialog({ title, label, hint, min, confirm, onSubmit, onClose }: TextDialogProps) {
  const { t } = useTranslation('deploy');
  const [text, setText] = useState('');
  const run = useMutation({ mutationFn: () => onSubmit(text.trim()), onSuccess: onClose });
  return (
    <Dialog
      open
      onClose={onClose}
      title={title}
      description={hint}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={run.isPending || text.trim().length < min} onClick={() => run.mutate()}>
            {confirm}
          </Button>
        </>
      }
    >
      <div className="space-y-1">
        <label htmlFor="val-text" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {label}
        </label>
        <textarea
          id="val-text"
          rows={3}
          maxLength={2000}
          className={FIELD}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        {run.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function FindingDialog({ validationId, onClose }: { validationId: string; onClose: () => void }) {
  const { t } = useTranslation('deploy');
  const refresh = useRefresh();
  const [severity, setSeverity] = useState<FindingSeverity>('medium');
  const [text, setText] = useState('');
  const [due, setDue] = useState('');
  const add = useMutation({
    mutationFn: () =>
      validationApi.addFinding(validationId, { severity, text: text.trim(), due_date: due || undefined }),
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('validation.addFinding')}
      description={t('validation.findingHint')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={add.isPending || text.trim().length < 3} onClick={() => add.mutate()}>
            {t('validation.saveFinding')}
          </Button>
        </>
      }
    >
      <div className="space-y-2">
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="val-sev" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('validation.severity')}
          </label>
            <HelpTip id="deploy.valSeverity" />
          </div>
          <select
            id="val-sev"
            className={FIELD}
            value={severity}
            onChange={(e) => setSeverity(e.target.value as FindingSeverity)}
          >
            {(['high', 'medium', 'low'] as const).map((s) => (
              <option key={s} value={s}>
                {t(`validation.sev.${s}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="val-find" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('validation.findingText')}
          </label>
            <HelpTip id="deploy.finding" />
          </div>
          <textarea
            id="val-find"
            rows={3}
            maxLength={2000}
            className={FIELD}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="val-due" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('validation.dueDate')}
          </label>
            <HelpTip id="deploy.valDue" />
          </div>
          <input id="val-due" type="date" className={FIELD} value={due} onChange={(e) => setDue(e.target.value)} />
        </div>
        {add.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(add.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function DecideDialog({ validation, onClose }: { validation: ModelValidation; onClose: () => void }) {
  const { t } = useTranslation('deploy');
  const refresh = useRefresh();
  const [decision, setDecision] = useState<ValidationDecision>('approve');
  const [why, setWhy] = useState('');
  const run = useMutation({
    mutationFn: () => validationApi.decide(validation.id, decision, why.trim()),
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('validation.decideTitle')}
      description={t('validation.decideHint')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={run.isPending || why.trim().length < 10} onClick={() => run.mutate()}>
            {t('validation.decide')}
          </Button>
        </>
      }
    >
      <div className="space-y-2">
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="val-dec" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('validation.decision')}
          </label>
            <HelpTip id="deploy.valDecision" />
          </div>
          <select
            id="val-dec"
            className={FIELD}
            value={decision}
            onChange={(e) => setDecision(e.target.value as ValidationDecision)}
          >
            {(['approve', 'approve_with_conditions', 'reject'] as const).map((d) => (
              <option key={d} value={d}>
                {t(`validation.dec.${d}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="val-why" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('validation.rationale')}
          </label>
            <HelpTip id="deploy.valRationale" />
          </div>
          <textarea
            id="val-why"
            rows={4}
            maxLength={2000}
            className={FIELD}
            value={why}
            onChange={(e) => setWhy(e.target.value)}
          />
        </div>
        {run.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

type FindingAction = { kind: 'respond' | 'close' | 'reopen'; finding: ValidationFinding };

function FindingRow({
  finding,
  canValidate,
  canWrite,
  onAction,
}: {
  finding: ValidationFinding;
  canValidate: boolean;
  canWrite: boolean;
  onAction: (a: FindingAction) => void;
}) {
  const { t } = useTranslation('deploy');
  const f = finding;
  return (
    <li className="space-y-1 px-3.5 py-3" data-testid="finding-row">
      <div className="flex flex-wrap items-center gap-2">
        <StatusChip tone={SEVERITY_TONE[f.severity]}>{t(`validation.sev.${f.severity}`)}</StatusChip>
        <span className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">#{f.seq}</span>
        <StatusChip tone={f.status === 'closed' ? 'success' : f.status === 'responded' ? 'accent' : 'neutral'}>
          {t(`validation.fstatus.${f.status}`)}
        </StatusChip>
        {f.due_date && (
          <span className={`text-[12px] ${f.overdue ? 'font-medium text-danger-700 dark:text-danger-400' : 'text-ink-500'}`}>
            {t(f.overdue ? 'validation.overdue' : 'validation.due', { date: f.due_date })}
          </span>
        )}
        {f.owner && <span className="text-[12px] text-ink-500">{t('validation.owner', { name: f.owner.name })}</span>}
      </div>
      <p className="text-[13px] text-ink-800 dark:text-ink-100">{f.text}</p>
      {f.response && (
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('validation.response', { text: f.response })}</p>
      )}
      <div className="flex flex-wrap gap-2">
        {canWrite && !canValidate && f.status !== 'closed' && (
          <Button onClick={() => onAction({ kind: 'respond', finding: f })}>{t('validation.respond')}</Button>
        )}
        {canValidate && f.status !== 'closed' && (
          <Button onClick={() => onAction({ kind: 'close', finding: f })}>{t('validation.close')}</Button>
        )}
        {canValidate && f.status === 'responded' && (
          <Button onClick={() => onAction({ kind: 'reopen', finding: f })}>{t('validation.reopen')}</Button>
        )}
      </div>
    </li>
  );
}

/** The "Validation" panel of an endpoint. */
export function ValidationPanel({
  deploymentId,
  workspaceId,
  canWrite,
}: {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
}) {
  const { t } = useTranslation('deploy');
  const refresh = useRefresh();
  const [dialog, setDialog] = useState<'finding' | 'decide' | null>(null);
  const [action, setAction] = useState<FindingAction | null>(null);
  const q = useQuery({
    queryKey: ['validation', 'deployment', deploymentId],
    queryFn: () => validationApi.forDeployment(deploymentId),
  });
  const ask = useMutation({
    mutationFn: () =>
      validationApi.request(workspaceId, {
        pipeline_id: q.data?.pipeline_id,
        registered_model_version_id: q.data?.registered_model_version_id,
      }),
    onSuccess: refresh,
  });
  if (q.isError) {
    return (
      <RetryErrorCard title={t('validation.loadError')} error={q.error} onRetry={() => void q.refetch()} />
    );
  }
  const data = q.data;
  if (!data) return <p className="text-[13px] text-ink-500">…</p>;
  const v = data.validation;
  const open = v && v.state === 'open' ? v : null;
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
        <WithHelp id="deploy.effectiveChallenge">{t('validation.intro')}</WithHelp>
      </p>
      <ValidationOverrideBanner override={data.override} />
      <Card
        header={
          <>
            <ClipboardCheck className="h-4 w-4 text-ink-500" aria-hidden />
            <span>{t('validation.title')}</span>
            <StatusChip tone={STATE_TONE[data.status]}>{t(`validation.status.${data.status}`)}</StatusChip>
          </>
        }
      >
        {!data.required ? (
          <p className="text-[13px] text-ink-500">{t('validation.notRequired')}</p>
        ) : (
          <div className="space-y-2 text-[13px] text-ink-700 dark:text-ink-200">
            {v?.decided_by && (
              <p>
                {t('validation.decidedBy', { name: v.decided_by.name, when: formatDateTime(v.decided_at) })}
              </p>
            )}
            {v?.rationale && <p>{t('validation.rationaleLine', { text: v.rationale })}</p>}
            {v?.conditions && v.conditions.length > 0 && (
              <div>
                <p className="font-medium">{t('validation.conditions')}</p>
                <ul className="list-disc pl-5">
                  {v.conditions.map((c) => (
                    <li key={c.seq}>
                      {t(`validation.sev.${c.severity}`)}: {c.text}
                      {c.due_date ? ` (${c.due_date})` : ''}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {v && v.chain_ok === false && (
              <p role="alert" className="flex items-center gap-1.5 text-danger-700 dark:text-danger-400">
                <CircleAlert className="h-4 w-4" aria-hidden />
                {t('validation.chainBroken')}
              </p>
            )}
            <p className="text-[12.5px] text-ink-500">
              {data.validators.length > 0
                ? t('validation.validators', { names: data.validators.map((p) => p.name).join(', ') })
                : t('validation.noValidators')}
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              {!open && canWrite && (
                <Button variant="primary" disabled={ask.isPending} onClick={() => ask.mutate()}>
                  {t('validation.ask')}
                </Button>
              )}
              {open?.can_validate && (
                <>
                  <Button onClick={() => setDialog('finding')}>{t('validation.addFinding')}</Button>
                  <Button variant="primary" onClick={() => setDialog('decide')}>
                    {t('validation.decide')}
                  </Button>
                </>
              )}
            </div>
            {ask.error && (
              <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(ask.error)}
              </p>
            )}
          </div>
        )}
      </Card>
      {v?.findings && v.findings.length > 0 && (
        <Card header={<span>{t('validation.findings')}</span>} className="overflow-hidden">
          <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {v.findings.map((f) => (
              <FindingRow
                key={f.id}
                finding={f}
                canValidate={v.can_validate || (data.is_validator && !v.is_builder && v.state === 'approved_conditions')}
                canWrite={canWrite}
                onAction={setAction}
              />
            ))}
          </ul>
        </Card>
      )}
      {dialog === 'finding' && open && <FindingDialog validationId={open.id} onClose={() => setDialog(null)} />}
      {dialog === 'decide' && open && <DecideDialog validation={open} onClose={() => setDialog(null)} />}
      {action && (
        <TextDialog
          title={t(`validation.act.${action.kind}.title`)}
          label={t(`validation.act.${action.kind}.label`)}
          min={action.kind === 'close' ? 0 : 3}
          confirm={t(`validation.act.${action.kind}.confirm`)}
          onClose={() => setAction(null)}
          onSubmit={async (text) => {
            if (action.kind === 'respond') await validationApi.respond(action.finding.id, text);
            else await validationApi.recheck(action.finding.id, action.kind, text || undefined);
            refresh();
          }}
        />
      )}
    </div>
  );
}

/** Validations of the workspace (Models > Approvals). Hidden when there are none. */
export function ValidationInbox({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation('deploy');
  const list = useQuery({
    queryKey: ['validation', 'workspace', workspaceId],
    queryFn: () => validationApi.list(workspaceId),
    retry: false,
  });
  const items = (list.data ?? []).slice(0, 30);
  if (items.length === 0) return null;
  return (
    <Card
      header={
        <>
          <ClipboardCheck className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('validation.inboxTitle')}</span>
          <span className="text-[12.5px] font-normal text-ink-500">
            {t('validation.inboxCount', { count: items.filter((i) => i.state === 'open').length })}
          </span>
        </>
      }
      className="overflow-hidden"
    >
      <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
        {items.map((i) => (
          <li key={i.id} className="flex flex-wrap items-center gap-2 px-3.5 py-3" data-testid="validation-row">
            <StatusChip tone={STATE_TONE[i.state]}>{t(`validation.status.${i.state}`)}</StatusChip>
            <span className="font-mono text-[12.5px] text-ink-700 dark:text-ink-200">{i.model_label}</span>
            <span className="text-[12px] text-ink-500">
              {t('validation.rowCounts', { open: i.counts.open, total: i.counts.findings })}
            </span>
            {i.can_validate && <span className="pill-accent">{t('validation.yourTurn')}</span>}
            <span className="ml-auto text-[12px] text-ink-500">{formatDateTime(i.created_at)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

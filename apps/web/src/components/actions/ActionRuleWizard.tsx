/**
 * Wizard of an action rule: trigger -> condition -> destination -> message and test.
 *
 * The rule is saved on the last step; then "send test event" delivers a made-up
 * event of the trigger through it, so people see the message arrive before the
 * first real one.
 */

import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CircleAlert, CircleCheck, Send } from 'lucide-react';
import { actionsApi, predSchedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { ActionRule, ActionTrigger } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import {
  JSON_KINDS,
  OPS_NO_VALUE,
  TEMPLATE_FIELDS,
  WIZARD_STEPS,
  buildInput,
  dyn,
  draftFromRule,
  emptyDraft,
  stepIssue,
  type Draft,
  type WizardStep,
} from './actions.helpers';
import { DestinationForm } from './DestinationForm';
import { RecipePanel } from './RecipePanel';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300';
const TRIGGERS: ActionTrigger[] = ['prediction.completed', 'drift.alert', 'retrain.finished', 'deployment.error'];
const OPS = ['>', '>=', '<', '<=', '==', '!=', 'contains', 'is_empty', 'not_empty'];

export interface ActionRuleWizardProps {
  open: boolean;
  onClose: () => void;
  workspaceId: string;
  deploymentId: string;
  isAdmin: boolean;
  /** Editing when set. */
  rule?: ActionRule | null;
}

export function ActionRuleWizard({ open, onClose, workspaceId, deploymentId, isAdmin, rule }: ActionRuleWizardProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [step, setStep] = useState<WizardStep>('trigger');
  const [draft, setDraft] = useState<Draft>(emptyDraft());
  const [saved, setSaved] = useState<ActionRule | null>(null);
  const [addDest, setAddDest] = useState(false);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    if (open && !shown) {
      setDraft(rule ? draftFromRule(rule) : emptyDraft());
      setStep('trigger');
      setSaved(null);
      setAddDest(false);
    }
    setShown(open);
  }, [open, rule, shown]);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));

  const dests = useQuery({
    queryKey: ['actions', 'destinations', workspaceId],
    queryFn: () => actionsApi.destinations(workspaceId),
    enabled: open,
  });
  const schedules = useQuery({
    queryKey: ['pred-schedules', 'deployment', deploymentId],
    queryFn: () => predSchedulesApi.listForDeployment(deploymentId),
    enabled: open && draft.trigger === 'prediction.completed',
  });
  const dest = (dests.data ?? []).find((d) => d.id === draft.destinationId);

  const save = useMutation({
    mutationFn: () =>
      rule ? actionsApi.patchRule(rule.id, buildInput(draft)) : actionsApi.createRule(deploymentId, buildInput(draft)),
    onSuccess: (r) => {
      setSaved(r);
      void qc.invalidateQueries({ queryKey: ['actions', 'rules'] });
    },
  });
  const test = useMutation({
    mutationFn: () => actionsApi.testRule(saved!.id),
    onSettled: () => void qc.invalidateQueries({ queryKey: ['actions', 'deliveries'] }),
  });

  const idx = WIZARD_STEPS.indexOf(step);
  const issue = stepIssue(step, draft);
  const last = step === 'message';

  const footer = saved ? (
    <Button variant="primary" onClick={onClose}>
      {t('actions.close')}
    </Button>
  ) : (
    <div className="flex w-full flex-wrap items-center justify-between gap-2">
      <Button disabled={idx === 0} onClick={() => setStep(WIZARD_STEPS[idx - 1])}>
        {t('actions.back')}
      </Button>
      <div className="flex items-center gap-2">
        {issue && <span className="text-[12px] text-warn-700 dark:text-warn-500">{dyn(t, `actions.issue.${issue}`)}</span>}
        {last ? (
          <Button variant="primary" disabled={!!issue || save.isPending} onClick={() => save.mutate()}>
            {rule ? t('actions.saveChanges') : t('actions.saveRule')}
          </Button>
        ) : (
          <Button variant="primary" disabled={!!issue} onClick={() => setStep(WIZARD_STEPS[idx + 1])}>
            {t('actions.next')}
          </Button>
        )}
      </div>
    </div>
  );

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={rule ? t('actions.wizard.editTitle') : t('actions.wizard.title')}
      description={saved ? undefined : t('actions.wizard.step', { n: idx + 1, total: WIZARD_STEPS.length, name: dyn(t, `actions.wizard.steps.${step}`) })}
      footer={footer}
    >
      {saved ? (
        <div className="space-y-3" data-testid="wizard-saved">
          <p className="flex items-center gap-1.5 text-[14px] font-medium">
            <CircleCheck className="h-4 w-4 text-success-600" />
            {t('actions.wizard.saved')}
          </p>
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('actions.wizard.testHint')}</p>
          <Button icon={Send} disabled={test.isPending} onClick={() => test.mutate()}>
            {t('actions.sendTest')}
          </Button>
          {test.isError && (
            <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
              {errorMessage(test.error)}
            </p>
          )}
          {test.data && (
            <p
              role="status"
              className={`flex items-start gap-1.5 text-[13px] ${
                test.data.status === 'sent' ? 'text-success-700 dark:text-success-500' : 'text-danger-700 dark:text-danger-500'
              }`}
            >
              {test.data.status === 'sent' ? (
                <CircleCheck className="mt-0.5 h-4 w-4 shrink-0" />
              ) : (
                <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              )}
              <span>
                {test.data.status === 'sent'
                  ? t('actions.testSent')
                  : (localizeCode(test.data.error_code, test.data.error_params, null) ?? t('actions.testFailed'))}
              </span>
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {step === 'trigger' && (
            <fieldset className="space-y-2">
              <legend className={`${LABEL} inline-flex items-center gap-1`}>
                {t('actions.wizard.triggerLegend')}
                <HelpTip id="deploy.actionTrigger" />
              </legend>
              {TRIGGERS.map((tr) => (
                <label
                  key={tr}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-[13px] ${
                    draft.trigger === tr
                      ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/30'
                      : 'border-ink-200 dark:border-ink-700'
                  }`}
                >
                  <input
                    type="radio"
                    name="trigger"
                    className="mt-0.5"
                    checked={draft.trigger === tr}
                    onChange={() => set('trigger', tr)}
                  />
                  <span>
                    <span className="block font-medium">{dyn(t, `actions.trigger.${tr}.title`)}</span>
                    <span className="block text-[12px] text-ink-500">{dyn(t, `actions.trigger.${tr}.body`)}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}

          {step === 'condition' && <ConditionStep draft={draft} set={set} schedules={schedules.data ?? []} />}

          {step === 'destination' && (
            <div className="space-y-3">
              <div>
                <span className="inline-flex items-center gap-1"><label htmlFor="rule-dest" className={`${LABEL} inline-flex items-center gap-1`}>
                  {t('actions.wizard.destination')}</label><HelpTip id="deploy.actionDestination" /></span>
                {(dests.data ?? []).length > 0 ? (
                  <Select
                    id="rule-dest"
                    value={draft.destinationId}
                    onChange={(v) => set('destinationId', v)}
                    options={[
                      { value: '', label: t('actions.wizard.pickDestination') },
                      ...(dests.data ?? []).map((d) => ({
                        value: d.id,
                        label: `${d.name} (${dyn(t, `actions.kind.${d.kind}`)})`,
                        disabled: !d.enabled,
                      })),
                    ]}
                  />
                ) : (
                  <p className="text-[13px] text-ink-500">{t('actions.wizard.noDestinations')}</p>
                )}
              </div>
              {dest && JSON_KINDS.includes(dest.kind) && dest.kind !== 'webhook' && (
                <RecipePanel kind={dest.kind} trigger={draft.trigger} />
              )}
              {isAdmin ? (
                addDest ? (
                  <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-700">
                    <DestinationForm
                      workspaceId={workspaceId}
                      trigger={draft.trigger}
                      onCancel={() => setAddDest(false)}
                      onCreated={(d) => {
                        set('destinationId', d.id);
                        setAddDest(false);
                      }}
                    />
                  </div>
                ) : (
                  <Button onClick={() => setAddDest(true)}>{t('actions.wizard.addDestination')}</Button>
                )
              ) : (
                (dests.data ?? []).length === 0 && (
                  <p className="text-[12px] text-ink-500">{t('actions.wizard.askAdmin')}</p>
                )
              )}
            </div>
          )}

          {step === 'message' && (
            <div className="space-y-3">
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="rule-name" className={LABEL}>
                  {t('actions.wizard.name')}
                </label>
                  <HelpTip id="data.actRuleName" />
                </div>
                <input
                  id="rule-name"
                  className={FIELD}
                  value={draft.name}
                  maxLength={120}
                  placeholder={t('actions.wizard.namePlaceholder')}
                  onChange={(e) => set('name', e.target.value)}
                />
              </div>
              <div>
                <span className="inline-flex items-center gap-1"><label htmlFor="rule-template" className={`${LABEL} inline-flex items-center gap-1`}>
                  {t('actions.wizard.template')}</label><HelpTip id="deploy.actionTemplate" /></span>
                <textarea
                  id="rule-template"
                  className={FIELD}
                  rows={3}
                  maxLength={500}
                  value={draft.template}
                  placeholder="{{rule}}: {{summary}} {{link}}"
                  onChange={(e) => set('template', e.target.value)}
                />
                <p className="mt-1 text-[11px] text-ink-500">
                  {t('actions.wizard.templateFields', { fields: TEMPLATE_FIELDS.map((f) => `{{${f}}}`).join(' ') })}
                </p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {dest && JSON_KINDS.includes(dest.kind) && (
                  <div>
                    <div className="flex items-center gap-1">
                      <label htmlFor="rule-sample" className={LABEL}>
                      {t('actions.wizard.sampleRows')}
                    </label>
                      <HelpTip id="data.actSample" />
                    </div>
                    <input
                      id="rule-sample"
                      className={FIELD}
                      inputMode="numeric"
                      value={draft.sampleRows}
                      onChange={(e) => set('sampleRows', e.target.value)}
                    />
                    <p className="mt-1 text-[11px] text-ink-500">{t('actions.wizard.sampleRowsHint')}</p>
                  </div>
                )}
                <div>
                  <span className="inline-flex items-center gap-1"><label htmlFor="rule-cooldown" className={`${LABEL} inline-flex items-center gap-1`}>
                    {t('actions.wizard.cooldown')}</label><HelpTip id="deploy.actionCooldown" /></span>
                  <input
                    id="rule-cooldown"
                    className={FIELD}
                    inputMode="numeric"
                    value={draft.cooldown}
                    onChange={(e) => set('cooldown', e.target.value)}
                  />
                </div>
              </div>
              {save.isError && (
                <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
                  {errorMessage(save.error)}
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </Dialog>
  );
}

function ConditionStep({
  draft,
  set,
  schedules,
}: {
  draft: Draft;
  set: <K extends keyof Draft>(k: K, v: Draft[K]) => void;
  schedules: Array<{ id: string; name: string }>;
}) {
  const { t } = useTranslation('deploy');
  if (draft.trigger === 'prediction.completed') {
    return (
      <div className="space-y-3">
        <p className="inline-flex items-center gap-1 text-[13px] text-ink-600 dark:text-ink-300">
          {t('actions.condition.predictionIntro')}
          <HelpTip id="deploy.actionCondition" />
        </p>
        {schedules.length > 0 && (
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="cond-schedule" className={LABEL}>
              {t('actions.condition.schedule')}
            </label>
              <HelpTip id="deploy.schedule" />
            </div>
            <Select
              id="cond-schedule"
              value={draft.scheduleId}
              onChange={(v) => set('scheduleId', v)}
              options={[
                { value: '', label: t('actions.condition.anySchedule') },
                ...schedules.map((s) => ({ value: s.id, label: s.name })),
              ]}
            />
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="sm:col-span-1">
            <div className="flex items-center gap-1">
              <label htmlFor="cond-column" className={LABEL}>
              {t('actions.condition.column')}
            </label>
              <HelpTip id="deploy.actionCondition" />
            </div>
            <input
              id="cond-column"
              className={FIELD}
              value={draft.column}
              placeholder="probability_churn"
              onChange={(e) => set('column', e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="cond-op" className={LABEL}>
              {t('actions.condition.op')}
            </label>
              <HelpTip id="deploy.actionCondition" />
            </div>
            <Select id="cond-op" value={draft.op} onChange={(v) => set('op', v)} options={OPS.map((o) => ({ value: o, label: dyn(t, `actions.op.${o}`) }))} />
          </div>
          {!OPS_NO_VALUE.includes(draft.op) && (
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="cond-value" className={LABEL}>
                {t('actions.condition.value')}
              </label>
                <HelpTip id="deploy.actionCondition" />
              </div>
              <input id="cond-value" className={FIELD} value={draft.value} placeholder="0.7" onChange={(e) => set('value', e.target.value)} />
            </div>
          )}
        </div>
        <div className="max-w-[10rem]">
          <div className="flex items-center gap-1">
            <label htmlFor="cond-rows" className={LABEL}>
            {t('actions.condition.minRows')}
          </label>
            <HelpTip id="data.actMinRows" />
          </div>
          <input id="cond-rows" className={FIELD} inputMode="numeric" value={draft.minRows} onChange={(e) => set('minRows', e.target.value)} />
        </div>
        <p className="text-[12px] text-ink-500">{t('actions.condition.deliveredOnly')}</p>
      </div>
    );
  }
  if (draft.trigger === 'drift.alert') {
    return (
      <div className="max-w-xs space-y-2">
        <span className="inline-flex items-center gap-1"><label htmlFor="cond-psi" className={`${LABEL} inline-flex items-center gap-1`}>
          {t('actions.condition.minPsi')}</label><HelpTip id="deploy.actionPsi" /></span>
        <input id="cond-psi" className={FIELD} inputMode="decimal" value={draft.minPsi} placeholder="0.25" onChange={(e) => set('minPsi', e.target.value)} />
        <p className="text-[12px] text-ink-500">{t('actions.condition.minPsiHint')}</p>
      </div>
    );
  }
  if (draft.trigger === 'retrain.finished') {
    return (
      <fieldset className="space-y-1.5">
        <legend className={LABEL}>{t('actions.condition.outcomes')}</legend>
        {['promoted', 'kept', 'failed'].map((o) => (
          <label key={o} className="flex items-center gap-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.outcomes.includes(o)}
              onChange={(e) => set('outcomes', e.target.checked ? [...draft.outcomes, o] : draft.outcomes.filter((x) => x !== o))}
            />
            {dyn(t, `actions.outcome.${o}`)}
          </label>
        ))}
        <p className="text-[12px] text-ink-500">{t('actions.condition.outcomesHint')}</p>
      </fieldset>
    );
  }
  return <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('actions.condition.errorIntro')}</p>;
}

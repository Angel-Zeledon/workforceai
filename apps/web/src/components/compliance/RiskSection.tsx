import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ExternalLink } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { complianceApi } from '@/api/endpoints';
import type { AiRole, ComplianceState, RiskAnswer, RiskCategory, RiskQuestionnaire, RiskResult } from '@/api/types';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { formatDate } from '@/i18n/format';
import { INPUT, MUTED_ERROR, type SectionProps } from './shared';

const CATEGORY_TONE: Record<RiskCategory, ChipTone> = {
  prohibited: 'danger',
  high: 'warn',
  limited: 'accent',
  minimal: 'success',
};
const SUBHEAD = 'mb-1 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100';

/** The AI risk self-assessment: a guided questionnaire stored per deployment. */
export function RiskSection({ deploymentId, state, lang }: SectionProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [answering, setAnswering] = useState(false);
  const [step, setStep] = useState(0);
  const [answers, setAnswers] = useState<Record<string, RiskAnswer>>(state.risk_answers);
  const questionnaire = useQuery({
    queryKey: ['compliance-questionnaire', lang],
    queryFn: () => complianceApi.questionnaire(lang),
    enabled: answering,
    staleTime: Infinity,
  });
  const save = useMutation({
    mutationFn: () => complianceApi.saveRisk(deploymentId, answers, lang),
    onSuccess: () => {
      setAnswering(false);
      setStep(0);
      void qc.invalidateQueries({ queryKey: ['compliance', deploymentId] });
    },
  });
  return (
    <Card
      header={
        <WithHelp id="deploy.riskCategory">
          <span>{t('compliance.risk.title')}</span>
        </WithHelp>
      }
    >
      <div className="space-y-3">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
          {t('compliance.risk.intro')}
        </p>
        <RoleControl deploymentId={deploymentId} state={state} lang={lang} />
        {!answering && state.risk && <RiskResultView risk={state.risk} />}
        {!answering && !state.risk && (
          <p className="text-[13px] text-ink-500">{t('compliance.risk.notAssessed')}</p>
        )}
        {!answering &&
          (state.can_edit ? (
            <Button
              variant={state.risk ? 'secondary' : 'primary'}
              onClick={() => {
                setAnswers(state.risk_answers);
                setAnswering(true);
              }}
            >
              {state.risk ? t('compliance.risk.redo') : t('compliance.risk.start')}
            </Button>
          ) : (
            <p className="text-[12.5px] text-ink-500">{t('compliance.risk.readOnly')}</p>
          ))}
        {answering && questionnaire.isError && (
          <RetryErrorCard
            title={t('compliance.risk.loadError')}
            error={questionnaire.error}
            onRetry={() => void questionnaire.refetch()}
          />
        )}
        {answering && questionnaire.data && (
          <Wizard
            q={questionnaire.data}
            step={step}
            setStep={setStep}
            answers={answers}
            setAnswers={setAnswers}
            saving={save.isPending}
            error={save.error}
            onSave={() => save.mutate()}
            onCancel={() => setAnswering(false)}
          />
        )}
        <OptOutCard state={state} />
      </div>
    </Card>
  );
}

function RoleControl({ deploymentId, state, lang }: SectionProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (role: AiRole) => complianceApi.saveRole(deploymentId, role, lang),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['compliance', deploymentId] }),
  });
  const options = [
    { value: 'provider' as const, label: t('compliance.role.provider') },
    { value: 'deployer' as const, label: t('compliance.role.deployer') },
  ];
  return (
    <div className="space-y-1.5" data-testid="role-control">
      <WithHelp id="deploy.aiRole">
        <span className={SUBHEAD}>{t('compliance.role.title')}</span>
      </WithHelp>
      <p className="max-w-3xl text-[12.5px] text-ink-500">{t('compliance.role.hint')}</p>
      {state.can_edit ? (
        <SegmentedControl
          aria-label={t('compliance.role.title')}
          options={options}
          value={state.role ?? 'provider'}
          onChange={(v) => save.mutate(v)}
        />
      ) : (
        <p className="text-[13px]">{state.role ? t(`compliance.role.${state.role}`) : t('compliance.role.unset')}</p>
      )}
      {!state.role && <p className="text-[12.5px] text-ink-500">{t('compliance.role.unset')}</p>}
      {save.error != null && (
        <span role="alert" className={MUTED_ERROR}>
          {errorMessage(save.error)}
        </span>
      )}
    </div>
  );
}

/** The workspace opt-out list (GDPR Article 21): people left out of every output. */
function OptOutCard({ state }: { state: ComplianceState }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [text, setText] = useState('');
  const ws = state.workspace_id;
  const add = useMutation({
    mutationFn: () =>
      complianceApi.addOptOuts(
        ws as string,
        text.split(/[\s,;]+/).filter((v) => v !== ''),
      ),
    onSuccess: () => {
      setText('');
      void qc.invalidateQueries({ queryKey: ['compliance', state.deployment_id] });
    },
  });
  if (!ws) return null;
  return (
    <div className="space-y-1.5 border-t border-ink-100 pt-3 dark:border-ink-800" data-testid="optout-card">
      <WithHelp id="deploy.optOutList">
        <span className={SUBHEAD}>{t('compliance.optOut.title')}</span>
      </WithHelp>
      <p className="max-w-3xl text-[12.5px] text-ink-500">{t('compliance.optOut.hint')}</p>
      <p className="text-[13px]" data-testid="optout-counts">
        {t('compliance.optOut.counts', {
          count: state.opt_out?.count ?? 0,
          excluded: state.opt_out?.excluded_rows ?? 0,
        })}
      </p>
      {state.can_edit && (
        <div className="flex flex-wrap items-start gap-2">
          <textarea
            className={`${INPUT} max-w-md`}
            rows={2}
            value={text}
            aria-label={t('compliance.optOut.title')}
            placeholder={t('compliance.optOut.placeholder')}
            onChange={(e) => setText(e.target.value)}
          />
          <Button disabled={add.isPending || text.trim() === ''} onClick={() => add.mutate()}>
            {t('compliance.optOut.add')}
          </Button>
        </div>
      )}
      {add.error != null && (
        <span role="alert" className={MUTED_ERROR}>
          {errorMessage(add.error)}
        </span>
      )}
    </div>
  );
}

interface WizardProps {
  q: RiskQuestionnaire;
  step: number;
  setStep: (n: number) => void;
  answers: Record<string, RiskAnswer>;
  setAnswers: (a: Record<string, RiskAnswer>) => void;
  saving: boolean;
  error: unknown;
  onSave: () => void;
  onCancel: () => void;
}

function Wizard({ q, step, setStep, answers, setAnswers, saving, error, onSave, onCancel }: WizardProps) {
  const { t } = useTranslation('deploy');
  const stage = q.stages[step];
  const total = q.stages.reduce((n, s) => n + s.questions.length, 0);
  const last = step === q.stages.length - 1;
  const options = [
    { value: 'yes' as const, label: t('compliance.risk.yes') },
    { value: 'no' as const, label: t('compliance.risk.no') },
    { value: 'unsure' as const, label: t('compliance.risk.unsure') },
  ];
  return (
    <div className="space-y-3" data-testid="risk-wizard">
      <p className="text-[12.5px] text-ink-500">
        {t('compliance.risk.progress', { done: Object.keys(answers).length, total })}
      </p>
      <h4 className="text-[13.5px] font-semibold text-ink-900 dark:text-ink-50" data-i18n-ignore>
        {stage.title}
      </h4>
      <ul className="space-y-3" data-i18n-ignore>
        {stage.questions.map((qq) => (
          <li key={qq.id} className="space-y-1.5">
            <p className="text-[13px] text-ink-800 dark:text-ink-100">{qq.text}</p>
            <SegmentedControl
              aria-label={qq.text}
              options={options}
              value={answers[qq.id] ?? 'no'}
              onChange={(v) => setAnswers({ ...answers, [qq.id]: v })}
            />
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={step === 0 ? onCancel : () => setStep(step - 1)}>
          {t('compliance.risk.back')}
        </Button>
        {last ? (
          <Button variant="primary" disabled={saving} onClick={onSave}>
            {saving ? t('compliance.risk.saving') : t('compliance.risk.save')}
          </Button>
        ) : (
          <Button variant="primary" onClick={() => setStep(step + 1)}>
            {t('compliance.risk.next')}
          </Button>
        )}
        {error != null && (
          <span role="alert" className={MUTED_ERROR}>
            {errorMessage(error)}
          </span>
        )}
      </div>
    </div>
  );
}

function RiskResultView({ risk }: { risk: RiskResult }) {
  const { t } = useTranslation('deploy');
  return (
    <div className="space-y-3" data-testid="risk-result">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[12.5px] text-ink-500">{t('compliance.risk.category')}</span>
        <StatusChip tone={CATEGORY_TONE[risk.category]}>
          <span data-i18n-ignore>{risk.name}</span>
        </StatusChip>
        {risk.category === 'high' && <HelpTip id="deploy.highRiskAi" />}
        {risk.assessed_at && (
          <span className="text-[12px] text-ink-500">
            {t('compliance.risk.assessedOn', { date: formatDate(risk.assessed_at) })}
          </span>
        )}
      </div>
      <div data-i18n-ignore className="space-y-3">
        <div>
          <h4 className={SUBHEAD}>{t('compliance.risk.obligations')}</h4>
          <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink-700 dark:text-ink-200">
            {(risk.items ?? risk.obligations.map((o) => ({ text: o, since: '', roles: [] }))).map((o) => (
              <li key={o.text}>
                {o.text}
                {o.since && (
                  <span className="ml-1 text-[12px] text-ink-500">
                    {t('compliance.risk.since', { date: formatDate(o.since) })}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
        {risk.gdpr_block && risk.gdpr_block.length > 0 && (
          <div>
            <h4 className={SUBHEAD}>{t('compliance.risk.gdprTitle')}</h4>
            <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink-700 dark:text-ink-200">
              {risk.gdpr_block.map((g) => (
                <li key={g}>{g}</li>
              ))}
            </ul>
          </div>
        )}
        <div>
          <h4 className={SUBHEAD}>{t('compliance.risk.notes')}</h4>
          <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-ink-600 dark:text-ink-300">
            {risk.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </div>
      </div>
      <div>
        <h4 className={SUBHEAD}>{t('compliance.risk.sources')}</h4>
        <ul className="space-y-1 text-[13px]">
          {risk.links.map((l) => (
            <li key={l.id}>
              <a
                href={l.url}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 text-accent-600 hover:underline dark:text-accent-400"
              >
                {t(`compliance.risk.links.${l.id}` as 'compliance.risk.links.ai_act')}
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

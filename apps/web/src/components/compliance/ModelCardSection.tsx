import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FileDown, FileJson } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { fetchFile, saveBlob } from '@/api/downloads';
import { complianceApi, compliancePaths } from '@/api/endpoints';
import type { ComplianceCard, ComplianceText } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDate, formatInteger } from '@/i18n/format';
import { INPUT, LABEL, MUTED_ERROR, type Lang, type SectionProps } from './shared';

const TEXT_FIELDS = [
  'intended_use',
  'out_of_scope',
  'limitations',
  'human_oversight',
  'contact',
] as const;
const FIELD_KEY = {
  intended_use: 'intendedUse',
  out_of_scope: 'outOfScope',
  limitations: 'limitations',
  human_oversight: 'humanOversight',
  contact: 'contact',
} as const;
const SECTION_HEAD = 'text-[12px] font-semibold uppercase tracking-wide text-ink-500';

/** The model card: the fields the owner writes, a preview and the downloads. */
export function ModelCardSection({ deploymentId, state, lang }: SectionProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(TEXT_FIELDS.map((k) => [k, state.text[k] ?? ''])),
  );
  const [saved, setSaved] = useState(false);
  const [preview, setPreview] = useState(false);
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const save = useMutation({
    mutationFn: () => complianceApi.saveText(deploymentId, draft as Partial<ComplianceText>, lang),
    onSuccess: () => {
      setSaved(true);
      void qc.invalidateQueries({ queryKey: ['compliance', deploymentId] });
    },
  });
  const card = useQuery({
    queryKey: ['compliance', deploymentId, 'card', lang, state.risk?.assessed_at ?? null, saved],
    queryFn: () => complianceApi.card(deploymentId, lang),
    enabled: preview,
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const downloadPdf = async (language: Lang) => {
    setDownloadError(null);
    try {
      const { blob } = await fetchFile(compliancePaths.cardPdf(deploymentId, language));
      saveBlob(blob, `model-card-${language}.pdf`);
    } catch (err) {
      setDownloadError(err);
    }
  };
  const downloadJson = async () => {
    setDownloadError(null);
    try {
      const data = await complianceApi.card(deploymentId, lang);
      saveBlob(
        new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
        `model-card-${lang}.json`,
      );
    } catch (err) {
      setDownloadError(err);
    }
  };
  const other: Lang = lang === 'en' ? 'es' : 'en';
  const edit = (key: string, value: string) => {
    setSaved(false);
    setDraft({ ...draft, [key]: value });
  };
  return (
    <Card
      header={
        <WithHelp id="deploy.modelCard">
          <span>{t('compliance.card.title')}</span>
        </WithHelp>
      }
    >
      <div className="space-y-4">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
          {t('compliance.card.intro')}
        </p>
        <div className="grid gap-3 md:grid-cols-2">
          {TEXT_FIELDS.map((k) => {
            const key = FIELD_KEY[k];
            const id = `cp-${k}`;
            return (
              <div key={k} className={k === 'contact' ? 'md:col-span-2' : ''}>
                <label htmlFor={id} className={LABEL}>
                  {t(`compliance.card.${key}`)}
                </label>
                {k === 'contact' ? (
                  <input
                    id={id}
                    className={INPUT}
                    maxLength={300}
                    value={draft[k] ?? ''}
                    disabled={!state.can_edit}
                    placeholder={t('compliance.card.contactPlaceholder')}
                    onChange={(e) => edit(k, e.target.value)}
                  />
                ) : (
                  <textarea
                    id={id}
                    rows={3}
                    className={INPUT}
                    maxLength={4000}
                    value={draft[k] ?? ''}
                    disabled={!state.can_edit}
                    placeholder={t(
                      `compliance.card.${key}Placeholder` as 'compliance.card.intendedUsePlaceholder',
                    )}
                    onChange={(e) => edit(k, e.target.value)}
                  />
                )}
              </div>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {state.can_edit ? (
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? t('compliance.card.saving') : t('compliance.card.save')}
            </Button>
          ) : (
            <span className="text-[12.5px] text-ink-500">{t('compliance.card.readOnly')}</span>
          )}
          {saved && (
            <span role="status" className="text-[12.5px] text-success-700 dark:text-success-500">
              {t('compliance.saved')}
            </span>
          )}
          {save.error != null && (
            <span role="alert" className={MUTED_ERROR}>
              {errorMessage(save.error)}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
          <Button onClick={() => setPreview((v) => !v)}>
            {preview ? t('compliance.card.hide') : t('compliance.card.preview')}
          </Button>
          <Button icon={FileDown} onClick={() => void downloadPdf(lang)}>
            {t('compliance.card.pdf', { language: t(`compliance.language.${lang}`) })}
          </Button>
          <Button icon={FileDown} onClick={() => void downloadPdf(other)}>
            {t('compliance.card.pdf', { language: t(`compliance.language.${other}`) })}
          </Button>
          <Button icon={FileJson} onClick={() => void downloadJson()}>
            {t('compliance.card.json')}
          </Button>
        </div>
        {downloadError != null && (
          <p role="alert" className={MUTED_ERROR}>
            {t('compliance.card.downloadError')}: {errorMessage(downloadError)}
          </p>
        )}
        {preview && card.isLoading && (
          <p className="text-[13px] text-ink-500">{t('compliance.card.loading')}</p>
        )}
        {preview && card.isError && (
          <p role="alert" className={MUTED_ERROR}>
            {errorMessage(card.error)}
          </p>
        )}
        {preview && card.data && <CardPreview card={card.data} />}
      </div>
    </Card>
  );
}

function CardPreview({ card }: { card: ComplianceCard }) {
  const { t } = useTranslation('deploy');
  const sec = (key: string) =>
    t(`compliance.card.sections.${key}` as 'compliance.card.sections.model');
  const missing = card.missing
    .map((m) => t(`compliance.card.m.${m}` as 'compliance.card.m.training', { defaultValue: m }))
    .join(', ');
  const metrics = card.performance
    ? Object.entries(card.performance.metrics)
        .slice(0, 6)
        .map(([k, v]) => `${k} ${Number(v.toPrecision(3))}`)
        .join(' · ')
    : '';
  return (
    <div
      data-testid="card-preview"
      data-i18n-ignore
      className="space-y-3 rounded-lg border border-ink-200 p-3 text-[13px] text-ink-800 dark:border-ink-700 dark:text-ink-100"
    >
      <section>
        <h4 className={SECTION_HEAD}>{sec('model')}</h4>
        <p>
          {[
            card.model.name,
            card.model.version != null
              ? t('compliance.card.version', { n: card.model.version })
              : null,
            card.model.algorithm,
            card.model.task,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </section>
      {card.training && (
        <section>
          <h4 className={SECTION_HEAD}>{sec('training')}</h4>
          <p>
            {t('compliance.card.trainedBy', {
              who: card.training.trained_by ?? '-',
              date: card.training.trained_at ? formatDate(card.training.trained_at) : '-',
            })}
          </p>
          {card.training.pipeline_steps.length > 0 && (
            <p className="text-ink-600 dark:text-ink-300">
              {card.training.pipeline_steps.join(' · ')}
            </p>
          )}
        </section>
      )}
      {card.data && (
        <section>
          <h4 className={SECTION_HEAD}>{sec('data')}</h4>
          <p>
            {[
              card.data.source?.name,
              card.data.n_rows != null
                ? t('compliance.card.rows', {
                    rows: formatInteger(card.data.n_rows),
                    cols: formatInteger(card.data.n_features ?? 0),
                  })
                : null,
              card.data.target,
            ]
              .filter(Boolean)
              .join(' · ')}
          </p>
        </section>
      )}
      {card.performance && (
        <section>
          <h4 className={SECTION_HEAD}>{sec('performance')}</h4>
          <p>{metrics}</p>
        </section>
      )}
      {card.explainability && (
        <section>
          <h4 className={SECTION_HEAD}>{sec('explain')}</h4>
          <p>{card.explainability.top_features.map((f) => f.column).join(' · ')}</p>
        </section>
      )}
      <section>
        <h4 className={SECTION_HEAD}>{sec('fairness')}</h4>
        <p>
          {card.fairness
            ? card.fairness.attributes.map((a) => `${a.column}: ${a.overall}`).join(' · ')
            : t('compliance.card.notRun')}
        </p>
      </section>
      <section>
        <h4 className={SECTION_HEAD}>{sec('monitoring')}</h4>
        <p>
          {[
            card.monitoring.drift_monitoring
              ? t('compliance.card.driftOn')
              : t('compliance.card.driftOff'),
            t('compliance.card.served', { n: formatInteger(card.monitoring.predictions_served) }),
            t('compliance.card.alerts', { n: card.monitoring.open_drift_alerts }),
          ].join(' · ')}
        </p>
      </section>
      {(card.approvals.promoted_by || card.approvals.approvers.length > 0) && (
        <section>
          <h4 className={SECTION_HEAD}>{sec('approval')}</h4>
          {card.approvals.promoted_by && (
            <p>{t('compliance.card.promotedBy', { who: card.approvals.promoted_by })}</p>
          )}
          {card.approvals.approvers.length > 0 && (
            <p>
              {t('compliance.card.approvedBy', {
                who: card.approvals.approvers
                  .map((a) => a.name)
                  .filter(Boolean)
                  .join(', '),
              })}
            </p>
          )}
        </section>
      )}
      {missing && (
        <p className="text-[12px] text-ink-500">{t('compliance.card.missing', { names: missing })}</p>
      )}
    </div>
  );
}

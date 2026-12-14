/** Save the current analysis as a summary that refreshes on a timetable and can be mailed. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { driversApi, predSchedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { DriversConfig, PredFrequency, PredTimetable } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { currentLanguage } from '@/i18n';
import { intlLocale } from '@/i18n/format';
import { HOURS, browserZone, clock, weekdayLabel, zoneChoices } from '@/components/predsched/predSchedule.helpers';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300';

type Freq = Extract<PredFrequency, 'daily' | 'weekly' | 'monthly'>;

export function DigestDialog({
  open,
  wsId,
  dataSourceId,
  config,
  llmAvailable,
  onClose,
}: {
  open: boolean;
  wsId: string;
  dataSourceId: string;
  config: DriversConfig;
  llmAvailable: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('data');
  const { t: td } = useTranslation('deploy');
  const qc = useQueryClient();
  const locale = intlLocale();
  const [name, setName] = useState('');
  const [freq, setFreq] = useState<Freq>('weekly');
  const [weekday, setWeekday] = useState(0);
  const [day, setDay] = useState(1);
  const [hour, setHour] = useState(8);
  const [zone, setZone] = useState(browserZone());
  const [language, setLanguage] = useState<'en' | 'es'>(currentLanguage());
  const [useAi, setUseAi] = useState(false);
  const [emailOn, setEmailOn] = useState(false);
  const [userIds, setUserIds] = useState<string[]>([]);

  const recipients = useQuery({
    queryKey: ['pred-recipients', wsId],
    queryFn: () => predSchedulesApi.recipients(wsId),
  });
  const save = useMutation({
    mutationFn: () => {
      const tt: PredTimetable = { frequency: freq, hour, minute: 0 };
      if (freq === 'weekly') tt.weekday = weekday;
      if (freq === 'monthly') tt.day = day;
      return driversApi.createDigest(wsId, {
        name: name.trim(),
        data_source_id: dataSourceId,
        config,
        timetable: tt,
        timezone: zone,
        language,
        use_llm: useAi && llmAvailable,
        delivery: { email: { enabled: emailOn && userIds.length > 0, user_ids: emailOn ? userIds : [] } },
      });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['drivers', 'digests', wsId] });
      onClose();
    },
  });
  const invalid = name.trim() === '' || (emailOn && userIds.length === 0);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('drivers.digest.title')}
      description={t('drivers.digest.intro')}
      size="md"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {td('predSchedule.wizard.cancel')}
          </button>
          <button type="button" className="btn-primary" disabled={invalid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? td('predSchedule.wizard.saving') : t('drivers.digest.create')}
          </button>
        </div>
      }
    >
      <div className="space-y-3">
        <div>
          <div className="flex items-center gap-1">
          <label htmlFor="dg-name" className={LABEL}>
            {td('predSchedule.wizard.name')}
          </label>
          <HelpTip id="data.drvDigestName" />
          </div>
          <input
            id="dg-name"
            className={FIELD}
            value={name}
            maxLength={120}
            placeholder={t('drivers.digest.namePlaceholder')}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <div className="flex items-center gap-1">
            <label htmlFor="dg-freq" className={LABEL}>
              {td('predSchedule.wizard.frequency')}
            </label>
            <HelpTip id="data.drvDigestFrequency" />
            </div>
            <Select
              id="dg-freq"
              value={freq}
              onChange={(v) => setFreq(v as Freq)}
              options={(['daily', 'weekly', 'monthly'] as const).map((f) => ({ value: f, label: td(`predSchedule.wizard.${f}`) }))}
            />
          </div>
          {freq === 'weekly' && (
            <div>
              <div className="flex items-center gap-1">
              <label htmlFor="dg-weekday" className={LABEL}>
                {td('predSchedule.wizard.weekday')}
              </label>
              <HelpTip id="data.drvDigestWeekday" />
              </div>
              <Select
                id="dg-weekday"
                value={String(weekday)}
                onChange={(v) => setWeekday(Number(v))}
                options={[0, 1, 2, 3, 4, 5, 6].map((d) => ({ value: String(d), label: weekdayLabel(d, locale) }))}
              />
            </div>
          )}
          {freq === 'monthly' && (
            <div>
              <div className="flex items-center gap-1">
              <label htmlFor="dg-day" className={LABEL}>
                {td('predSchedule.wizard.dayOfMonth')}
              </label>
              <HelpTip id="data.drvDigestDay" />
              </div>
              <Select
                id="dg-day"
                value={String(day)}
                onChange={(v) => setDay(Number(v))}
                options={Array.from({ length: 28 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))}
              />
            </div>
          )}
          <div>
            <div className="flex items-center gap-1">
            <label htmlFor="dg-hour" className={LABEL}>
              {td('predSchedule.wizard.hour')}
            </label>
            <HelpTip id="data.drvDigestHour" />
            </div>
            <Select
              id="dg-hour"
              value={String(hour)}
              onChange={(v) => setHour(Number(v))}
              options={HOURS.map((h) => ({ value: String(h), label: clock(h, 0) }))}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
            <label htmlFor="dg-zone" className={LABEL}>
              {td('predSchedule.wizard.zone')}
            </label>
            <HelpTip id="data.drvDigestZone" />
            </div>
            <Select id="dg-zone" value={zone} onChange={setZone} options={zoneChoices(zone).map((z) => ({ value: z, label: z }))} />
          </div>
          <div>
            <div className="flex items-center gap-1">
            <label htmlFor="dg-lang" className={LABEL}>
              {t('drivers.digest.language')}
            </label>
            <HelpTip id="data.drvDigestLanguage" />
            </div>
            <Select
              id="dg-lang"
              value={language}
              onChange={(v) => setLanguage(v as 'en' | 'es')}
              options={[
                { value: 'en', label: t('drivers.digest.languages.en') },
                { value: 'es', label: t('drivers.digest.languages.es') },
              ]}
            />
          </div>
        </div>
        <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
            <Switch checked={useAi && llmAvailable} onChange={setUseAi} disabled={!llmAvailable} aria-label={t('drivers.digest.useAi')} />
            {t('drivers.digest.useAi')}
          </label>
          <HelpTip id="data.driversNarrated" />
          </div>
          <p className="mt-1 text-[12px] text-ink-500">{llmAvailable ? t('drivers.digest.useAiHint') : t('drivers.aiOff')}</p>
        </div>
        <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
          <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
            <Switch checked={emailOn} onChange={setEmailOn} aria-label={td('predSchedule.wizard.emailOn')} />
            {td('predSchedule.wizard.emailOn')}
          </label>
          <HelpTip id="data.drvDigestEmail" />
          </div>
          <p className="mt-1 text-[12px] text-ink-500">{td('predSchedule.wizard.emailHint')}</p>
          {emailOn &&
            (recipients.data && recipients.data.items.length === 0 ? (
              <p className="mt-2 text-[12px] text-ink-500">{td('predSchedule.wizard.noRecipients')}</p>
            ) : (
              <div className="mt-2 space-y-1">
                {(recipients.data?.items ?? []).map((r) => (
                  <label key={r.id} className="flex items-center gap-2 text-[13px]">
                    <input
                      type="checkbox"
                      checked={userIds.includes(r.id)}
                      onChange={(e) => setUserIds(e.target.checked ? [...userIds, r.id] : userIds.filter((x) => x !== r.id))}
                    />
                    <span data-i18n-ignore>{r.name ? `${r.name} (${r.email})` : r.email}</span>
                  </label>
                ))}
                {recipients.data && (
                  <p className="text-[12px] text-ink-500">{td('predSchedule.wizard.recipientsMax', { max: recipients.data.max })}</p>
                )}
              </div>
            ))}
        </div>
        {save.error ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(save.error)}
          </p>
        ) : null}
      </div>
    </Dialog>
  );
}

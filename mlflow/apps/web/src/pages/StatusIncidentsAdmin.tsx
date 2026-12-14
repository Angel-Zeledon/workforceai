/** Platform admin > Status page tab: post, update and resolve public incidents (en + es). */
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { statusAdminApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { StatusComponentId, StatusIncident, StatusIncidentState } from '@/api/types';
import { formatDateTime } from '@/i18n/format';

const COMPONENTS: StatusComponentId[] = ['web', 'api', 'predictions', 'training', 'email'];
const NEXT_STATES: StatusIncidentState[] = ['investigating', 'identified', 'monitoring', 'resolved'];

function UpdateForm({ inc }: { inc: StatusIncident }) {
  const { t } = useTranslation('admin');
  const qc = useQueryClient();
  const [status, setStatus] = useState<StatusIncidentState>(
    inc.status === 'investigating' ? 'identified' : 'resolved',
  );
  const [en, setEn] = useState('');
  const [es, setEs] = useState('');
  const m = useMutation({
    mutationFn: () => statusAdminApi.update(inc.id, { status, message_en: en, message_es: es }),
    onSuccess: () => {
      setEn('');
      setEs('');
      void qc.invalidateQueries({ queryKey: ['admin', 'status-incidents'] });
    },
  });
  return (
    <form
      className="mt-3 space-y-2 border-t border-ink-200 pt-3 dark:border-ink-800"
      onSubmit={(e) => {
        e.preventDefault();
        m.mutate();
      }}
    >
      <HelpLabel help="platform.incidentStatus" label={t('statusAdmin.newStatus')} className="block text-xs text-ink-500">
        <select
          className="input mt-1 w-full"
          value={status}
          onChange={(e) => setStatus(e.target.value as StatusIncidentState)}
        >
          {NEXT_STATES.map((s) => (
            <option key={s} value={s}>
              {t(`statusAdmin.status.${s}`)}
            </option>
          ))}
        </select>
      </HelpLabel>
      <textarea
        className="input w-full"
        rows={2}
        maxLength={1000}
        aria-label={`${t('statusAdmin.msgEn')} (${inc.title.en})`}
        placeholder={t('statusAdmin.msgEn')}
        value={en}
        onChange={(e) => setEn(e.target.value)}
      />
      <textarea
        className="input w-full"
        rows={2}
        maxLength={1000}
        aria-label={`${t('statusAdmin.msgEs')} (${inc.title.en})`}
        placeholder={t('statusAdmin.msgEs')}
        value={es}
        onChange={(e) => setEs(e.target.value)}
      />
      {m.isError && (
        <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
          {errorMessage(m.error)}
        </p>
      )}
      <button className="btn-secondary" disabled={m.isPending || !en.trim() || !es.trim()}>
        {t('statusAdmin.post')}
      </button>
    </form>
  );
}

export function StatusIncidentsPanel() {
  const { t } = useTranslation('admin');
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ['admin', 'status-incidents'], queryFn: statusAdminApi.list });
  const [titleEn, setTitleEn] = useState('');
  const [titleEs, setTitleEs] = useState('');
  const [msgEn, setMsgEn] = useState('');
  const [msgEs, setMsgEs] = useState('');
  const [impact, setImpact] = useState<'minor' | 'major'>('minor');
  const [comps, setComps] = useState<StatusComponentId[]>([]);
  const create = useMutation({
    mutationFn: () =>
      statusAdminApi.create({
        title_en: titleEn,
        title_es: titleEs,
        message_en: msgEn,
        message_es: msgEs,
        impact,
        components: comps,
      }),
    onSuccess: () => {
      setTitleEn('');
      setTitleEs('');
      setMsgEn('');
      setMsgEs('');
      setComps([]);
      void qc.invalidateQueries({ queryKey: ['admin', 'status-incidents'] });
    },
  });
  const ready = [titleEn, titleEs, msgEn, msgEs].every((v) => v.trim());
  return (
    <div className="space-y-6">
      <p className="hint">{t('statusAdmin.intro')}</p>
      <form
        className="card space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <h2 className="h-section"><WithHelp id="platform.statusPage">{t('statusAdmin.new')}</WithHelp></h2>
        <div className="grid gap-3 md:grid-cols-2">
          <input
            className="input"
            maxLength={160}
            aria-label={t('statusAdmin.titleEn')}
            placeholder={t('statusAdmin.titleEn')}
            value={titleEn}
            onChange={(e) => setTitleEn(e.target.value)}
          />
          <input
            className="input"
            maxLength={160}
            aria-label={t('statusAdmin.titleEs')}
            placeholder={t('statusAdmin.titleEs')}
            value={titleEs}
            onChange={(e) => setTitleEs(e.target.value)}
          />
          <textarea
            className="input"
            rows={3}
            maxLength={1000}
            aria-label={t('statusAdmin.msgEn')}
            placeholder={t('statusAdmin.msgEn')}
            value={msgEn}
            onChange={(e) => setMsgEn(e.target.value)}
          />
          <textarea
            className="input"
            rows={3}
            maxLength={1000}
            aria-label={t('statusAdmin.msgEs')}
            placeholder={t('statusAdmin.msgEs')}
            value={msgEs}
            onChange={(e) => setMsgEs(e.target.value)}
          />
        </div>
        <HelpLabel help="platform.incidentImpact" label={t('statusAdmin.impact')} className="block text-xs text-ink-500">
          <select
            className="input mt-1 w-full md:w-48"
            value={impact}
            onChange={(e) => setImpact(e.target.value as 'minor' | 'major')}
          >
            <option value="minor">{t('statusAdmin.impactMinor')}</option>
            <option value="major">{t('statusAdmin.impactMajor')}</option>
          </select>
        </HelpLabel>
        <fieldset className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <legend className="inline-flex items-center gap-1 text-xs text-ink-500">
            {t('statusAdmin.components')}
            <HelpTip id="platform.incidentParts" />
          </legend>
          {COMPONENTS.map((c) => (
            <label key={c} className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={comps.includes(c)}
                onChange={(e) =>
                  setComps((cur) => (e.target.checked ? [...cur, c] : cur.filter((x) => x !== c)))
                }
              />
              {t(`statusPage.component.${c}`, { ns: 'deploy' })}
            </label>
          ))}
        </fieldset>
        <p className="text-xs text-ink-500">{t('statusAdmin.warn')}</p>
        {create.isError && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
            {errorMessage(create.error)}
          </p>
        )}
        <button className="btn-primary" disabled={!ready || create.isPending}>
          {t('statusAdmin.publish')}
        </button>
      </form>

      {list.isError && (
        <p role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
          {t('statusAdmin.loadError')}
        </p>
      )}
      {list.data && list.data.length === 0 && <p className="muted small">{t('statusAdmin.empty')}</p>}
      <ul className="space-y-3">
        {(list.data ?? []).map((inc) => (
          <li key={inc.id} className="card">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{inc.title.en}</span>
              <span className="muted small">/ {inc.title.es}</span>
              <span className="ml-auto text-xs">{t(`statusAdmin.status.${inc.status}`)}</span>
            </div>
            <p className="muted small mt-0.5">
              {inc.resolved_at
                ? t('statusAdmin.resolvedOn', { date: formatDateTime(inc.resolved_at) })
                : formatDateTime(inc.created_at)}
            </p>
            {inc.status !== 'resolved' && <UpdateForm inc={inc} />}
          </li>
        ))}
      </ul>
    </div>
  );
}

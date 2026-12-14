/**
 * Choose a versioned environment (pip, conda or container image), or make a
 * new one without leaving the form. Active versions can be picked; archived
 * ones are listed read-only so an existing choice stays readable.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ENVIRONMENT_KINDS,
  trainingEnvironmentsApi,
  type EnvironmentKind,
  type TrainingEnvironment,
} from '@/api/training';
import { HelpTip } from '@/components/ui/HelpTip';

interface Props {
  wsId: string;
  id: string;
  value: string;
  onChange: (id: string) => void;
  /** Text of the empty choice; left out when an environment is required. */
  emptyLabel?: string;
  disabled?: boolean;
}

export function EnvironmentPicker({ wsId, id, value, onChange, emptyLabel, disabled }: Props) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [kind, setKind] = useState<EnvironmentKind>('pip');
  const [spec, setSpec] = useState('');
  const [gpu, setGpu] = useState(false);
  const [tried, setTried] = useState(false);

  const envs = useQuery({
    queryKey: ['training-environments', wsId, true],
    queryFn: () => trainingEnvironmentsApi.list(wsId, true),
    enabled: !!wsId,
  });
  const all = envs.data ?? [];
  const active = all.filter((v) => !v.archived_at);
  const archived = all.filter((v) => v.archived_at);
  const chosen = all.find((v) => v.id === value);
  const label = (v: TrainingEnvironment) =>
    t('form.environmentOption', { name: v.name, version: v.version, kind: t(`env.kinds.${v.kind}`) });

  const create = useMutation({
    mutationFn: () => trainingEnvironmentsApi.create(wsId, { name: name.trim(), kind, spec, gpu }),
    onSuccess: (env) => {
      void qc.invalidateQueries({ queryKey: ['training-environments', wsId] });
      onChange(env.id);
      setOpen(false);
      setName('');
      setSpec('');
      setGpu(false);
      setTried(false);
    },
  });

  const nameError = tried && !name.trim() ? t('env.errors.name') : null;
  const specError = tried && !spec.trim() ? t('env.errors.spec') : null;

  return (
    <div className="space-y-2" data-testid="environment-picker">
      <select
        id={id}
        className="input"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        {emptyLabel !== undefined ? <option value="">{emptyLabel}</option> : null}
        {active.map((v) => (
          <option key={v.id} value={v.id}>
            {label(v)}
          </option>
        ))}
        {archived.length ? (
          <optgroup label={t('env.picker.archivedGroup')}>
            {archived.map((v) => (
              <option key={v.id} value={v.id} disabled>
                {label(v)}
              </option>
            ))}
          </optgroup>
        ) : null}
      </select>
      {chosen?.archived_at ? (
        <p className="hint" role="status">
          {t('env.picker.archivedChosen', { name: chosen.name, version: chosen.version })}
        </p>
      ) : null}
      {!disabled && !open ? (
        <button type="button" className="btn-ghost" onClick={() => setOpen(true)}>
          {t('env.picker.new')}
        </button>
      ) : null}
      {open ? (
        <div className="card space-y-3" role="group" aria-label={t('env.picker.formTitle')}>
          <div className="flex items-center gap-1">
            <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('env.picker.formTitle')}</h3>
            <HelpTip id="training.environmentKind" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <HelpLabel htmlFor={`${id}-new-name`} help="training.trnEnvName">
                {t('env.name')}
              </HelpLabel>
              <input
                id={`${id}-new-name`}
                className="input"
                value={name}
                maxLength={128}
                placeholder={t('env.namePlaceholder')}
                aria-invalid={nameError ? true : undefined}
                onChange={(e) => setName(e.target.value)}
              />
              {nameError ? <p className="error">{nameError}</p> : null}
            </div>
            <div>
              <HelpLabel htmlFor={`${id}-new-kind`} help="training.environmentKind">
                {t('env.kind')}
              </HelpLabel>
              <select
                id={`${id}-new-kind`}
                className="input"
                value={kind}
                onChange={(e) => setKind(e.target.value as EnvironmentKind)}
              >
                {ENVIRONMENT_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {t(`env.kinds.${k}`)}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <HelpLabel htmlFor={`${id}-new-spec`} help="training.trnEnvSpec">
              {t(`env.spec.${kind}`)}
            </HelpLabel>
            <textarea
              id={`${id}-new-spec`}
              className="input min-h-[6rem] font-mono"
              value={spec}
              spellCheck={false}
              placeholder={t(`env.specPlaceholder.${kind}`)}
              aria-invalid={specError ? true : undefined}
              onChange={(e) => setSpec(e.target.value)}
            />
            {specError ? <p className="error">{specError}</p> : null}
          </div>
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 text-sm text-ink-800 dark:text-ink-100">
            <input type="checkbox" checked={gpu} onChange={(e) => setGpu(e.target.checked)} />
            {t('env.gpu')}
          </label><HelpTip id="training.trnEnvGpu" /></span>
          {create.error ? <p className="error">{t('env.picker.failed')}</p> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-ghost" onClick={() => setOpen(false)}>
              {t('env.cancel')}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={create.isPending}
              onClick={() => {
                setTried(true);
                if (name.trim() && spec.trim() && !create.isPending) create.mutate();
              }}
            >
              {create.isPending ? t('env.creating') : t('env.create')}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

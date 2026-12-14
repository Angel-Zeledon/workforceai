import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { govern2Api, type AliasRow } from '@/api/govern2';
import type { RegisteredModelVersion } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { aliasProblem } from './govern2.helpers';
import { useConfirmAction } from '@/components/useConfirmAction';

/** Named pointers (champion, candidate...) to model versions: set, move and remove. */
export function AliasesCard({
  modelId,
  versions,
  canWrite,
}: {
  modelId: string;
  versions: RegisteredModelVersion[];
  canWrite: boolean;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const key = ['registered-models', 'aliases', modelId];
  const aliases = useQuery({ queryKey: key, queryFn: () => govern2Api.aliases.list(modelId) });
  const [alias, setAlias] = useState('');
  const [versionId, setVersionId] = useState('');
  const [touched, setTouched] = useState(false);

  const done = (rows: AliasRow[]) => qc.setQueryData(key, rows);
  const set = useMutation({
    mutationFn: (v: { alias: string; versionId: string }) =>
      govern2Api.aliases.set(modelId, v.alias, { version_id: v.versionId }),
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: (a: string) => govern2Api.aliases.remove(modelId, a),
    onSuccess: done,
  });

  const options = versions.map((v) => ({
    value: v.id,
    label: t('govern2.aliases.pointsAt', { version: v.version }),
  }));
  const chosen = versionId || versions[0]?.id || '';
  const problem = touched ? aliasProblem(alias) : null;
  const err = set.error ?? remove.error;

  return (
    <>
      {dialog}
    <section aria-labelledby="g2-aliases" className="space-y-3">
      <SectionHeader
        id="g2-aliases"
        title={t('govern2.aliases.title')}
        description={t('govern2.aliases.subtitle')}
      />
      {aliases.data && aliases.data.length === 0 && (
        <p className="text-sm text-ink-500">{t('govern2.aliases.empty')}</p>
      )}
      {aliases.data && aliases.data.length > 0 && (
        <ul aria-label={t('govern2.aliases.listAria')} className="space-y-1.5">
          {aliases.data.map((a) => (
            <li
              key={a.alias}
              className="flex flex-wrap items-center gap-2 rounded-xl border border-[#ececef] bg-white px-3.5 py-2 dark:border-ink-800 dark:bg-ink-900"
            >
              <code className="rounded bg-accent-50 px-1.5 py-0.5 text-[12.5px] text-accent-700 dark:bg-accent-500/15 dark:text-accent-300">
                @{a.alias}
              </code>
              {canWrite ? (
                <Select
                  className="w-44"
                  aria-label={t('govern2.aliases.moveAria', { alias: a.alias })}
                  options={options}
                  value={a.version_id}
                  onChange={(v) => set.mutate({ alias: a.alias, versionId: v })}
                />
              ) : (
                <span className="text-[13px]">
                  {t('govern2.aliases.pointsAt', { version: a.version ?? '?' })}
                </span>
              )}
              {canWrite && (
                <Button
                  variant="ghost"
                  className="ml-auto"
                  aria-label={t('govern2.aliases.removeAria', { alias: a.alias })}
                  disabled={remove.isPending}
                  onClick={() => ask({ kind: 'remove', name: a.alias, onConfirm: () => remove.mutate(a.alias) })}
                >
                  {t('govern2.aliases.remove')}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && versions.length > 0 && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (aliasProblem(alias) || !chosen) return;
            set.mutate({ alias: alias.trim(), versionId: chosen }, { onSuccess: () => setAlias('') });
          }}
        >
          <div>
            <label className="field" htmlFor="g2-alias-name">
              {t('govern2.aliases.aliasLabel')}
            </label>
            <input
              id="g2-alias-name"
              className="input w-44"
              value={alias}
              maxLength={256}
              onChange={(e) => setAlias(e.target.value)}
              onBlur={() => setTouched(true)}
              aria-invalid={!!problem}
            />
          </div>
          <div>
            <label className="field" htmlFor="g2-alias-version">
              {t('govern2.aliases.versionLabel')}
            </label>
            <Select id="g2-alias-version" className="w-44" options={options} value={chosen} onChange={setVersionId} />
          </div>
          <Button type="submit" variant="primary" disabled={set.isPending}>
            {t('govern2.aliases.set')}
          </Button>
        </form>
      )}
      {problem && (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {t(`govern2.aliases.problem.${problem}`)}
        </p>
      )}
      {(err || aliases.error) && (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {errorMessage(err ?? aliases.error)}
        </p>
      )}
    </section>
    </>
  );
}

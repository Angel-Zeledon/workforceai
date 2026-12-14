/**
 * The workspace's optional image registry: where agents push the environment
 * images they build. Admins edit it; everyone else only reads. The password is
 * write-only, the API gives back just its last characters.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trainingRegistryApi } from '@/api/training';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { WithHelp } from '@/components/ui/HelpTip';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

export function RegistryPanel({ wsId, canAdmin }: { wsId: string; canAdmin: boolean }) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['training-registry', wsId], queryFn: () => trainingRegistryApi.get(wsId), enabled: !!wsId });
  const [url, setUrl] = useState<string | null>(null);
  const [username, setUsername] = useState<string | null>(null);
  const [password, setPassword] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const cur = q.data;
  const urlValue = url ?? cur?.url ?? '';
  const userValue = username ?? cur?.username ?? '';
  const save = useMutation({
    mutationFn: () =>
      trainingRegistryApi.set(wsId, { url: urlValue.trim(), username: userValue.trim(), ...(password ? { password } : {}) }),
    onSuccess: () => {
      setPassword('');
      setUrl(null);
      setUsername(null);
      setNotice(t('env.registry.saved'));
      void qc.invalidateQueries({ queryKey: ['training-registry', wsId] });
    },
  });
  const remove = useMutation({
    mutationFn: () => trainingRegistryApi.remove(wsId),
    onSuccess: () => {
      setConfirmRemove(false);
      setNotice(t('env.registry.removed'));
      void qc.invalidateQueries({ queryKey: ['training-registry', wsId] });
    },
  });
  const ready = urlValue.trim() !== '' && userValue.trim() !== '' && (password !== '' || !!cur?.has_password);
  return (
    <section className="card space-y-3" aria-label={t('env.registry.title')} data-testid="training-registry">
      <div>
        <h3 className="font-medium text-ink-900 dark:text-ink-50">
          <WithHelp id="training.imageRegistry">{t('env.registry.title')}</WithHelp>
        </h3>
        <p className="hint mt-1 max-w-2xl">{t('env.registry.subtitle')}</p>
      </div>
      {q.error && <ErrorBanner error={q.error} />}
      {cur && (
        <p className="hint">{cur.configured ? t('env.registry.active', { url: cur.url }) : t('env.registry.none')}</p>
      )}
      {notice && (
        <p role="status" className="text-sm text-success-700 dark:text-success-400">
          {notice}
        </p>
      )}
      {canAdmin && cur && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            setNotice(null);
            save.mutate();
          }}
        >
          <label className="block text-sm">
            <span className="label">{t('env.registry.url')}</span>
            <input className="input font-mono" value={urlValue} onChange={(e) => setUrl(e.target.value)} placeholder={t('env.registry.urlPlaceholder')} />
            <span className="hint">{t('env.registry.urlHint')}</span>
          </label>
          <label className="block text-sm">
            <span className="label">{t('env.registry.username')}</span>
            <input className="input" autoComplete="off" value={userValue} onChange={(e) => setUsername(e.target.value)} />
          </label>
          <label className="block text-sm">
            <span className="label">{t('env.registry.password')}</span>
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {cur.has_password && (
              <span className="hint">{t('env.registry.passwordKeep', { hint: cur.password_hint ?? '****' })}</span>
            )}
          </label>
          {save.error && <ErrorBanner error={save.error} />}
          <div className="flex gap-2">
            <button type="submit" className="btn-primary" disabled={!ready || save.isPending}>
              {save.isPending ? t('env.registry.saving') : t('env.registry.save')}
            </button>
            {cur.configured && (
              <button type="button" className="btn-secondary" onClick={() => setConfirmRemove(true)}>
                {t('env.registry.remove')}
              </button>
            )}
          </div>
        </form>
      )}
      <ConfirmDialog
        open={confirmRemove}
        title={t('env.registry.removeTitle')}
        body={t('env.registry.removeBody')}
        confirmLabel={t('env.registry.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => setConfirmRemove(false)}
      />
    </section>
  );
}

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { inboxApi, INBOX_CATEGORIES, type DigestMode, type InboxCategory } from '@/api/inbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { dyn } from './inbox.helpers';

const DIGESTS: DigestMode[] = ['off', 'instant', 'daily'];

/** Per kind of notification: the bell and the email; and how email is sent (never, per event, daily). */
export function InboxPreferences() {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const prefs = useQuery({ queryKey: ['inbox', 'prefs'], queryFn: () => inboxApi.preferences(), retry: false });
  const save = useMutation({
    mutationFn: (b: Parameters<typeof inboxApi.savePreferences>[0]) => inboxApi.savePreferences(b),
    onSuccess: (data) => qc.setQueryData(['inbox', 'prefs'], data),
  });
  if (prefs.isLoading) return null;
  if (prefs.isError || !prefs.data) {
    return (
      <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
        {t('prefs.error')}
      </p>
    );
  }
  const p = prefs.data;
  const set = (cat: InboxCategory, channel: 'in_app' | 'email', value: boolean) =>
    save.mutate({ channels: { [cat]: { [channel]: value } } });

  return (
    <section aria-label={t('prefs.title')} className="space-y-4">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('prefs.title')}</h2>
        <p className="text-[12px] text-ink-600 dark:text-ink-300">{t('prefs.lead')}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="inbox-digest" className="inline-flex items-center gap-1 text-[13px] font-medium text-ink-800 dark:text-ink-100">
          {t('prefs.digest')}
          <HelpTip id="inbox.digest" />
        </label>
        <Select
          id="inbox-digest"
          value={p.digest}
          disabled={save.isPending}
          onChange={(v) => save.mutate({ digest: v as DigestMode })}
          options={DIGESTS.map((d) => ({ value: d, label: t(`prefs.digestOptions.${d}`) }))}
        />
      </div>
      {!p.email_enabled && <p className="text-[12px] text-ink-500">{t('prefs.emailOff')}</p>}
      <table className="w-full max-w-xl text-left text-[13px]">
        <thead>
          <tr className="text-[12px] text-ink-600 dark:text-ink-300">
            <th scope="col" className="py-1 pr-3 font-medium">
              <span className="inline-flex items-center gap-1">
                {t('prefs.category')}
                <HelpTip id="inbox.categories" />
              </span>
            </th>
            <th scope="col" className="py-1 pr-3 font-medium">
              {t('prefs.inApp')}
            </th>
            <th scope="col" className="py-1 font-medium">
              {t('prefs.email')}
            </th>
          </tr>
        </thead>
        <tbody>
          {INBOX_CATEGORIES.map((c) => (
            <tr key={c} className="border-t border-ink-100 dark:border-ink-800">
              <th scope="row" className="py-2 pr-3 font-normal text-ink-800 dark:text-ink-100">
                {t(`categories.${c}`)}
              </th>
              <td className="py-2 pr-3">
                <Switch
                  aria-label={`${t(`categories.${c}`)}: ${t('prefs.inApp')}`}
                  checked={p.channels[c].in_app}
                  disabled={save.isPending}
                  onChange={(v) => set(c, 'in_app', v)}
                />
              </td>
              <td className="py-2">
                <Switch
                  aria-label={`${t(`categories.${c}`)}: ${t('prefs.email')}`}
                  checked={p.channels[c].email}
                  disabled={save.isPending || p.digest === 'off'}
                  onChange={(v) => set(c, 'email', v)}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {save.isError && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(save.error)}
        </p>
      )}
    </section>
  );
}

/**
 * /device — approve (or deny) the code `mymlflow login` printed. Lives outside
 * any workspace: the user only needs to be signed in.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { deviceAuthApi } from '@/api/notebookServers';
import { Button } from '@/components/ui/Button';

export function DeviceApprove() {
  const { t } = useTranslation('nbservers');
  const [params] = useSearchParams();
  const [code, setCode] = useState((params.get('user_code') ?? '').toUpperCase());
  const decide = useMutation({
    mutationFn: (approve: boolean) => deviceAuthApi.approve(code.trim(), approve),
  });

  if (decide.isSuccess) {
    return (
      <div className="mx-auto max-w-md space-y-3 p-6">
        <h1 className="text-lg font-semibold">
          {decide.data.status === 'approved' ? t('device.approvedTitle') : t('device.deniedTitle')}
        </h1>
        <p role="status" className="text-sm text-ink-600 dark:text-ink-300">
          {decide.data.status === 'approved'
            ? t('device.approvedBody', { client: decide.data.client_name })
            : t('device.deniedBody')}
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      <h1 className="text-lg font-semibold">{t('device.title')}</h1>
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('device.intro')}</p>
      <HelpLabel help="account.deviceCode" label={<span className="muted small">{t('device.code')}</span>} className="field">
        <input
          className="input w-full font-mono tracking-widest"
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          autoComplete="off"
          spellCheck={false}
          placeholder="ABCD-EFGH"
        />
      </HelpLabel>
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('device.warning')}</p>
      {decide.isError && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(decide.error)}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button disabled={!code.trim() || decide.isPending} onClick={() => decide.mutate(false)}>
          {t('device.deny')}
        </Button>
        <Button
          variant="primary"
          disabled={!code.trim() || decide.isPending}
          onClick={() => decide.mutate(true)}
        >
          {t('device.approve')}
        </Button>
      </div>
    </div>
  );
}

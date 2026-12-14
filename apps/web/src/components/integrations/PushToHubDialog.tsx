/**
 * Push one registered model version to the user's Hugging Face repository (private by default, with a
 * generated model card). A version imported under a license that does not clearly allow redistribution
 * is never offered for upload: the server refuses it too.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { CheckCircle2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi } from '@/api/endpoints';
import { integrationsApi } from '@/api/integrations';
import type { HfPushed } from '@/api/integrations';
import type { RegisteredModelVersion } from '@/api/types';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { looksLikeLicenseId, looksLikeOwnerRepo, pushBlockedByLicense } from './integrations.helpers';

type Format = 'onnx' | 'joblib' | 'bundle';

export interface PushToHubDialogProps {
  workspaceId: string;
  version: RegisteredModelVersion;
  modelName: string;
  open: boolean;
  onClose: () => void;
}

export function PushToHubDialog({ workspaceId, version, modelName, open, onClose }: PushToHubDialogProps) {
  const { t } = useTranslation('models');
  const blocked = pushBlockedByLicense(version.params);
  const [connectionId, setConnectionId] = useState('');
  const [repo, setRepo] = useState('');
  const [license, setLicense] = useState('');
  const [format, setFormat] = useState<Format>('onnx');
  const [isPrivate, setIsPrivate] = useState(true);
  const [done, setDone] = useState<HfPushed | null>(null);

  useEffect(() => {
    if (open) {
      setDone(null);
      setIsPrivate(true);
    }
  }, [open, version.id]);

  const connections = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
    enabled: open,
  });
  const tokens = (connections.data ?? []).filter((c) => c.kind === 'huggingface');

  const push = useMutation({
    mutationFn: () =>
      integrationsApi.hfPushModel(workspaceId, {
        connection_id: connectionId,
        version_id: version.id,
        repo_id: repo.trim(),
        format,
        license: license.trim().toLowerCase(),
        private: isPrivate,
      }),
    onSuccess: setDone,
  });

  const ready = !!connectionId && looksLikeOwnerRepo(repo) && looksLikeLicenseId(license);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('hubPush.title', { name: modelName, version: version.version })}
      description={t('hubPush.description')}
    >
      <div className="space-y-4">
        {blocked && (
          <p role="alert" className="error">
            {t('hubPush.blocked')}
          </p>
        )}
        <div>
          <span className="field">
            <WithHelp id="data.hfToken">{t('hubPush.connection')}</WithHelp>
          </span>
          <Select
            aria-label={t('hubPush.connection')}
            value={connectionId}
            onChange={setConnectionId}
            options={[
              { value: '', label: t('hubPush.pickConnection') },
              ...tokens.map((c) => ({ value: c.id, label: c.name })),
            ]}
          />
          {connections.data && tokens.length === 0 && (
            <p className="mt-1 text-xs text-ink-500">{t('hubPush.noConnection')}</p>
          )}
        </div>
        <HelpLabel help="data.hubRepo" label=<span className="field">{t('hubPush.repo')}</span> className="block">
          <input
            className="input w-full font-mono text-xs"
            value={repo}
            maxLength={200}
            onChange={(e) => setRepo(e.target.value)}
            placeholder="my-user/churn-model"
          />
        </HelpLabel>
        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="data.hfLicense" label=<span className="field">{t('hubPush.license')}</span> className="block">
            <input
              className="input w-full"
              value={license}
              maxLength={64}
              onChange={(e) => setLicense(e.target.value)}
              placeholder="apache-2.0"
            />
          </HelpLabel>
          <div>
            <span className="field">{t('hubPush.format')}</span>
            <Select
              aria-label={t('hubPush.format')}
              value={format}
              onChange={(v) => setFormat(v as Format)}
              options={[
                { value: 'onnx', label: 'ONNX' },
                { value: 'joblib', label: 'joblib' },
                { value: 'bundle', label: t('hubPush.bundle') },
              ]}
            />
          </div>
        </div>
        <div className="flex items-center gap-1">
          <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            checked={isPrivate}
            onChange={(e) => setIsPrivate(e.target.checked)}
          />
          <span>{t('hubPush.private')}</span>
        </label>
          <HelpTip id="data.hubPrivate" />
        </div>
        <p className="text-xs text-ink-500">{t('hubPush.note')}</p>
        {push.error && (
          <p role="alert" className="error">
            {errorMessage(push.error)}
          </p>
        )}
        {done && (
          <p role="status" className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
            <CheckCircle2 className="h-4 w-4" aria-hidden />
            <a className="underline" href={done.url} target="_blank" rel="noreferrer">
              {done.repo_id}
            </a>
          </p>
        )}
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>
            {done ? t('hubPush.close') : t('hubPush.cancel')}
          </Button>
          <Button
            variant="primary"
            disabled={blocked || !ready || push.isPending || !!done}
            title={blocked ? t('hubPush.blocked') : undefined}
            onClick={() => push.mutate()}
          >
            {push.isPending ? t('hubPush.pushing') : t('hubPush.push')}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

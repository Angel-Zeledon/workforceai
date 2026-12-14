/**
 * Import a dataset or a model from the Hugging Face Hub. The repository is previewed first (license,
 * license class, gating, size hints); anything not plainly permissive needs an explicit confirmation.
 * Datasets become a data source (row cap, no remote code); models are stored in the registry (safe
 * file types only). Server caps cut or refuse anything over the account's limits.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Lock } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { connectionsApi } from '@/api/endpoints';
import { integrationsApi } from '@/api/integrations';
import type { HfModelImported, HubCard } from '@/api/integrations';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import { formatBytes, isGated, looksLikeRepoId, needsLicenseConfirmation } from './integrations.helpers';

type Kind = 'dataset' | 'model';
const NO_CONNECTION = '';

export interface HuggingFaceImportDialogProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
  initialKind?: Kind;
  /** Called with the new data source's name (datasets) or the registered model's name (models). */
  onImported?: (name: string, kind: Kind) => void;
}

export function HuggingFaceImportDialog({
  workspaceId,
  open,
  onClose,
  initialKind = 'dataset',
  onImported,
}: HuggingFaceImportDialogProps) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  // The class comes from the server, so the key cannot be checked at compile time.
  const licenseLabel = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const [kind, setKind] = useState<Kind>(initialKind);
  const [connectionId, setConnectionId] = useState(NO_CONNECTION);
  const [repoId, setRepoId] = useState('');
  const [card, setCard] = useState<HubCard | null>(null);
  const [configName, setConfigName] = useState('');
  const [split, setSplit] = useState('train');
  const [name, setName] = useState('');
  const [accept, setAccept] = useState(false);
  const [modelDone, setModelDone] = useState<HfModelImported | null>(null);

  useEffect(() => {
    if (open) {
      setKind(initialKind);
      setCard(null);
      setRepoId('');
      setName('');
      setAccept(false);
      setModelDone(null);
    }
  }, [open, initialKind]);

  const connections = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
    enabled: open,
  });
  const tokens = (connections.data ?? []).filter((c) => c.kind === 'huggingface');

  const resetCard = () => {
    setCard(null);
    setAccept(false);
    setModelDone(null);
  };

  const previewMut = useMutation({
    mutationFn: () =>
      integrationsApi.hfPreview(workspaceId, {
        connection_id: connectionId || null,
        repo_id: repoId.trim(),
        kind,
      }),
    onSuccess: (c) => {
      setCard(c);
      setAccept(false);
      setConfigName(c.configs[0] ?? '');
    },
  });

  const importMut = useMutation({
    mutationFn: async () => {
      const base = {
        connection_id: connectionId || null,
        repo_id: repoId.trim(),
        name: name.trim() || null,
        accept_license: accept,
      };
      if (kind === 'dataset') {
        const ds = await integrationsApi.hfImportDataset(workspaceId, {
          ...base,
          config_name: configName || null,
          split: split.trim() || null,
        });
        return { name: ds.name, model: null };
      }
      const m = await integrationsApi.hfImportModel(workspaceId, base);
      return { name: m.name, model: m };
    },
    onSuccess: (r) => {
      if (kind === 'dataset') {
        void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
        onImported?.(r.name, 'dataset');
        onClose();
      } else {
        void qc.invalidateQueries({ queryKey: ['registered-models'] });
        setModelDone(r.model);
        onImported?.(r.name, 'model');
      }
    },
  });

  const confirmNeeded = !!card && needsLicenseConfirmation(card.license_class);
  const gated = !!card && isGated(card.gated);
  const modelBytes = (card?.files ?? []).reduce((sum, f) => sum + (f.size ?? 0), 0);
  const canImport =
    !!card && (!confirmNeeded || accept) && !importMut.isPending && (kind === 'dataset' || (card.files ?? []).length > 0);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('integrations.hf.title')}
      description={t('integrations.hf.description')}
      size="lg"
    >
      <div className="space-y-4">
        <SegmentedControl<Kind>
          aria-label={t('integrations.hf.kindAria')}
          value={kind}
          onChange={(k) => {
            setKind(k);
            resetCard();
          }}
          options={[
            { value: 'dataset', label: t('integrations.hf.dataset') },
            { value: 'model', label: t('integrations.hf.model') },
          ]}
        />

        <div>
          <span className="field">
            <WithHelp id="data.hfToken">{t('integrations.hf.connection')}</WithHelp>
          </span>
          <Select
            aria-label={t('integrations.hf.connection')}
            value={connectionId}
            onChange={(v) => {
              setConnectionId(v);
              resetCard();
            }}
            options={[
              { value: NO_CONNECTION, label: t('integrations.hf.noConnection') },
              ...tokens.map((c) => ({ value: c.id, label: c.name })),
            ]}
          />
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <HelpLabel help="data.hfRepo" label=<span className="field">{t('integrations.hf.repo')}</span> className="block min-w-0 flex-1">
            <input
              className="input w-full font-mono text-xs"
              value={repoId}
              maxLength={200}
              onChange={(e) => {
                setRepoId(e.target.value);
                resetCard();
              }}
              placeholder={kind === 'dataset' ? 'stanfordnlp/imdb' : 'distilbert/distilbert-base-uncased'}
            />
          </HelpLabel>
          <Button
            onClick={() => previewMut.mutate()}
            disabled={!looksLikeRepoId(repoId) || previewMut.isPending}
          >
            {previewMut.isPending ? t('integrations.hf.checking') : t('integrations.hf.check')}
          </Button>
        </div>
        {previewMut.error && (
          <p role="alert" className="error">
            {errorMessage(previewMut.error)}
          </p>
        )}

        {card && (
          <section aria-label={t('integrations.hf.cardAria')} className="space-y-3 rounded-lg border border-[#ececef] p-3 dark:border-ink-800">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-ink-500">
                <WithHelp id="data.hfLicense">{t('integrations.hf.license')}</WithHelp>
              </dt>
              <dd data-i18n-ignore>
                {card.license.length > 0 ? card.license.join(', ') : t('integrations.hf.noLicense')}{' '}
                <span
                  className={`ml-1 rounded px-1.5 py-0.5 text-xs ${
                    card.license_class === 'permissive'
                      ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300'
                      : 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
                  }`}
                  data-testid="license-class"
                >
                  {licenseLabel(`integrations.hf.licenseClass.${card.license_class}`, {
                    defaultValue: card.license_class,
                  })}
                </span>
              </dd>
              <dt className="text-ink-500">
                <WithHelp id="data.hfGated">{t('integrations.hf.access')}</WithHelp>
              </dt>
              <dd className="inline-flex items-center gap-1.5">
                {gated ? (
                  <>
                    <Lock className="h-3.5 w-3.5" aria-hidden />
                    {t('integrations.hf.gated')}
                  </>
                ) : card.private ? (
                  t('integrations.hf.private')
                ) : (
                  t('integrations.hf.open')
                )}
              </dd>
              {card.downloads != null && (
                <>
                  <dt className="text-ink-500">{t('integrations.hf.downloads')}</dt>
                  <dd>{formatInteger(card.downloads)}</dd>
                </>
              )}
              {kind === 'model' && (
                <>
                  <dt className="text-ink-500">{t('integrations.hf.files')}</dt>
                  <dd>
                    {t('integrations.hf.filesValue', {
                      count: (card.files ?? []).length,
                      size: formatBytes(modelBytes),
                    })}
                  </dd>
                </>
              )}
            </dl>
            {gated && (
              <p className="flex items-start gap-1.5 text-xs text-ink-600 dark:text-ink-300">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                {t('integrations.hf.gatedNote')}
              </p>
            )}
            {kind === 'model' && (card.files ?? []).length === 0 && (
              <p className="text-xs text-red-600 dark:text-red-400">{t('integrations.hf.noSafeFiles')}</p>
            )}
            {kind === 'model' && (
              <p className="text-xs text-ink-500">{t('integrations.hf.modelNote')}</p>
            )}

            {kind === 'dataset' && (
              <div className="grid gap-3 sm:grid-cols-2">
                {card.configs.length > 0 && (
                  <div>
                    <span className="field">{t('integrations.hf.config')}</span>
                    <Select
                      aria-label={t('integrations.hf.config')}
                      value={configName}
                      onChange={setConfigName}
                      options={card.configs.map((c) => ({ value: c, label: c }))}
                    />
                  </div>
                )}
                <HelpLabel help="data.hfSplit" label=<span className="field">{t('integrations.hf.split')}</span> className="block">
                  <input
                    className="input w-full"
                    value={split}
                    maxLength={64}
                    onChange={(e) => setSplit(e.target.value)}
                  />
                </HelpLabel>
              </div>
            )}
            <HelpLabel help="data.hfName" label=<span className="field">
                {kind === 'dataset' ? t('addData.dataSourceName') : t('integrations.hf.modelName')}
              </span> className="block">
              <input
                className="input w-full"
                value={name}
                maxLength={128}
                onChange={(e) => setName(e.target.value)}
                placeholder={repoId.trim().replace('/', '-')}
              />
            </HelpLabel>
            {kind === 'dataset' && <p className="text-xs text-ink-500">{t('integrations.hf.datasetNote')}</p>}

            {confirmNeeded && (
              <div className="flex items-center gap-1">
                <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={accept}
                  onChange={(e) => setAccept(e.target.checked)}
                />
                <span>{t('integrations.hf.accept')}</span>
              </label>
                <HelpTip id="data.hfLicense" />
              </div>
            )}
          </section>
        )}

        {importMut.error && (
          <p role="alert" className="error">
            {errorMessage(importMut.error)}
          </p>
        )}
        {importMut.isPending && <p className="text-xs text-ink-500">{t('integrations.hf.importing')}</p>}
        {modelDone && (
          <p role="status" className="inline-flex items-center gap-1.5 text-sm text-emerald-700 dark:text-emerald-400">
            <CheckCircle2 className="h-4 w-4" aria-hidden />
            {t('integrations.hf.modelDone', {
              name: modelDone.name,
              version: modelDone.version,
              size: formatBytes(modelDone.bytes),
            })}
          </p>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>
            {modelDone ? t('integrations.close') : t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="primary"
            disabled={!canImport || !!modelDone}
            title={!card ? t('integrations.hf.needCheck') : confirmNeeded && !accept ? t('integrations.hf.needAccept') : undefined}
            onClick={() => importMut.mutate()}
          >
            {importMut.isPending ? t('integrations.hf.importing') : t('integrations.hf.import')}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

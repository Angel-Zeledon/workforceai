import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, ExternalLink, FileSpreadsheet, KeyRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { apiKeysApi, deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { CopyField } from '@/components/deploy/CopyField';
import { safeStem } from '@/components/deploy/deployExport.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

/**
 * "Use in Sheets / Excel": install steps with the Apps Script prefilled with
 * this deployment's address and column order, the Excel add-in manifest, the
 * formulas to paste and a downloadable sample sheet with the right headers.
 */
export function SheetsTab({ deploymentId, slug }: { deploymentId: string; slug: string }) {
  const { t, i18n } = useTranslation('deploy');
  const qc = useQueryClient();
  const lang: 'en' | 'es' = i18n.language?.startsWith('es') ? 'es' : 'en';
  const [newKey, setNewKey] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const kit = useQuery({
    queryKey: ['deployments', deploymentId, 'sheets-kit'],
    queryFn: () => deploymentsApi.sheetsKit(deploymentId),
  });
  const createKey = useMutation({
    mutationFn: () => apiKeysApi.create({ name: `sheets: ${slug}`, scopes: ['predict'] }),
    onSuccess: (resp) => {
      setNewKey(resp.token);
      void qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });
  const download = async (format: 'csv' | 'xlsx') => {
    setFileError(null);
    try {
      await deploymentsApi.sheetTemplate(
        deploymentId,
        format,
        lang,
        `${safeStem(slug)}-${lang === 'es' ? 'plantilla' : 'template'}.${format}`,
      );
    } catch (err) {
      setFileError(errorMessage(err));
    }
  };

  const header = (
    <>
      <FileSpreadsheet className="h-4 w-4 text-ink-500" aria-hidden />
      <WithHelp id="deploy.sheets">{t('sheets.title')}</WithHelp>
    </>
  );
  const k = kit.data;
  if (!k) {
    return (
      <Card header={header}>
        {kit.error ? (
          <ErrorBanner error={kit.error} />
        ) : (
          <p className="hint">{t('states.loading', { ns: 'common' })}</p>
        )}
      </Card>
    );
  }

  const step = 'list-decimal space-y-1.5 pl-5 text-[13px] text-ink-700 dark:text-ink-200';
  return (
    <div className="space-y-5">
      <Card header={header}>
        <div className="space-y-3">
          <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('sheets.intro')}</p>
          {k.columns.length > 0 ? (
            <div>
              <p className="hint mb-1.5">{t('sheets.columns')}</p>
              <ul className="flex flex-wrap gap-1.5" data-testid="sheets-columns">
                {k.columns.map((c) => (
                  <li
                    key={c}
                    className="rounded-md bg-ink-100 px-2 py-0.5 font-mono text-[12px] text-ink-700 dark:bg-ink-800 dark:text-ink-200"
                  >
                    {c}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="hint">{t('sheets.noColumns')}</p>
          )}
          <p className="hint">{t('sheets.errors')}</p>
        </div>
      </Card>

      <Card header={<span>{t('sheets.key.title')}</span>}>
        <div className="space-y-2">
          {k.auth_mode === 'public' && <p className="hint">{t('sheets.key.public')}</p>}
          {k.auth_mode === 'workspace' && <p className="error">{t('sheets.key.workspace')}</p>}
          {k.needs_key && k.auth_mode !== 'workspace' && (
            <>
              <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('sheets.key.body')}</p>
              {newKey ? (
                <>
                  <CopyField label={t('sheets.key.label')} value={newKey} />
                  <p className="hint">{t('sheets.key.once')}</p>
                </>
              ) : (
                <Button icon={KeyRound} onClick={() => createKey.mutate()} disabled={createKey.isPending}>
                  {createKey.isPending ? t('sheets.key.creating') : t('sheets.key.create')}
                </Button>
              )}
              {createKey.error && <ErrorBanner error={createKey.error} />}
            </>
          )}
        </div>
      </Card>

      <Card header={<span>{t('sheets.gs.title')}</span>}>
        <div className="space-y-3">
          <ol className={step}>
            <li>{t('sheets.gs.step1')}</li>
            <li>{t('sheets.gs.step2')}</li>
            <li>{t('sheets.gs.step3')}</li>
            <li>{t('sheets.gs.step4')}</li>
          </ol>
          <CopyField label={t('sheets.gs.script')} value={k.apps_script} multiline />
          <CopyField label={t('sheets.gs.formula')} value={k.formulas.sheets} />
          <CopyField label={t('sheets.gs.formulaProb')} value={k.formulas.sheets_prob} />
          {k.formulas.sheets_decision ? (
            <CopyField label={t('sheets.gs.formulaDecision')} value={k.formulas.sheets_decision} />
          ) : null}
        </div>
      </Card>

      <Card header={<span>{t('sheets.xl.title')}</span>}>
        <div className="space-y-3">
          <ol className={step}>
            <li>{t('sheets.xl.step1')}</li>
            <li>{t('sheets.xl.step2')}</li>
            <li>{t('sheets.xl.step3')}</li>
            <li>{t('sheets.xl.step4')}</li>
          </ol>
          <CopyField label={t('sheets.xl.manifest')} value={k.excel_manifest_url} />
          <a
            href={k.excel_manifest_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-[13px] text-accent-600 hover:underline dark:text-accent-400"
          >
            {t('sheets.xl.download')}
            <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          </a>
          <CopyField label={t('sheets.xl.formula')} value={k.formulas.excel} />
          <CopyField label={t('sheets.xl.formulaProb')} value={k.formulas.excel_prob} />
          {k.formulas.excel_decision ? (
            <CopyField label={t('sheets.xl.formulaDecision')} value={k.formulas.excel_decision} />
          ) : null}
          <p className="hint">{t('sheets.xl.note')}</p>
        </div>
      </Card>

      <Card header={<span>{t('sheets.template.title')}</span>}>
        <div className="space-y-2">
          <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('sheets.template.body')}</p>
          <div className="flex flex-wrap gap-2">
            <Button icon={Download} onClick={() => void download('xlsx')} disabled={k.columns.length === 0}>
              {t('sheets.template.xlsx')}
            </Button>
            <Button icon={Download} onClick={() => void download('csv')} disabled={k.columns.length === 0}>
              {t('sheets.template.csv')}
            </Button>
          </div>
          {fileError && <p className="error">{fileError}</p>}
        </div>
      </Card>

      <Card header={<span>{t('sheets.limits.title')}</span>}>
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('sheets.limits.body', {
            rows: k.limits.rows_per_call,
            chunk: k.limits.rows_per_request,
            seconds: k.limits.seconds,
          })}
        </p>
      </Card>
    </div>
  );
}

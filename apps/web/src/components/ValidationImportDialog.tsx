/** Import a Great Expectations suite or a pandera schema as rules (preview first; nothing is executed). */

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { datavalApi, type ImportPreview } from '@/api/dataval';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';

export function ValidationImportPanel({ dataSourceId, onImported }: { dataSourceId: string; onImported: () => void }) {
  const { t } = useTranslation('data');
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const readFile = (f: File | undefined) => {
    if (!f) return;
    void f.text().then((s) => {
      setText(s);
      setPreview(null);
    });
  };
  const run = useMutation({
    mutationFn: (create: boolean) => datavalApi.importSuite(dataSourceId, { content: text, create }),
    onSuccess: (r, create) => {
      setPreview(r);
      if (create) {
        setText('');
        onImported();
      }
    },
  });
  return (
    <div className="space-y-2 rounded-xl border border-ink-200 p-3 dark:border-ink-800" data-testid="validation-import">
      <h4 className="text-sm font-semibold">
        <WithHelp id="data.validationImport">{t('validation.import.title')}</WithHelp>
      </h4>
      <p className="text-xs text-ink-500">{t('validation.import.hint')}</p>
      <input
        type="file"
        accept=".json,.yaml,.yml,application/json"
        aria-label={t('validation.import.file')}
        onChange={(e) => readFile(e.target.files?.[0])}
      />
      <textarea
        className="input min-h-28 font-mono text-xs"
        aria-label={t('validation.import.text')}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setPreview(null);
        }}
      />
      {run.isError ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(run.error)}</p> : null}
      {preview ? (
        <div className="space-y-1 text-xs" data-testid="import-preview">
          <p>{t('validation.import.summary', { imported: preview.imported, total: preview.total })}</p>
          {preview.skipped.length > 0 ? (
            <ul className="list-disc pl-5 text-ink-600 dark:text-ink-300">
              {preview.skipped.slice(0, 20).map((s, i) => (
                <li key={i}>
                  {s.source} · {t(`validation.import.skip.${s.code}`, { defaultValue: s.code })}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      <div className="flex gap-2">
        <Button disabled={!text.trim() || run.isPending} onClick={() => run.mutate(false)}>
          {t('validation.import.preview')}
        </Button>
        <Button variant="primary" disabled={!preview || preview.imported === 0 || run.isPending} onClick={() => run.mutate(true)}>
          {t('validation.import.create')}
        </Button>
      </div>
    </div>
  );
}

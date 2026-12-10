/** Download the technical documentation of a model, and the glass-box training notebook. */

import { BookOpen, FileText } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { autodocApi, type AutodocFormat } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { fetchFile, saveBlob } from '@/api/downloads';
import { Button } from '@/components/ui/Button';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { currentLanguage } from '@/i18n';

const FORMATS: AutodocFormat[] = ['html', 'pdf', 'docx'];

export function AutodocButtons({ runId, trialId, modelId }: { runId: string; trialId: string; modelId: string }) {
  const { t } = useTranslation('automl');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lang = currentLanguage() === 'es' ? 'es' : 'en';
  const stem = `${modelId.replace(/[^A-Za-z0-9._-]+/g, '_') || 'model'}_run-${runId.slice(0, 8)}`;

  async function get(key: string, path: string, filename: string) {
    setBusy(key);
    setError(null);
    try {
      saveBlob((await fetchFile(path)).blob, filename);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="card space-y-3" aria-labelledby={`autodoc-${trialId}`} data-testid="autodoc-buttons">
      <h3 id={`autodoc-${trialId}`} className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('autodoc.title')}
        <HelpTip id={'automl.autodoc' as HelpId} />
      </h3>
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('autodoc.description')}</p>
      <div className="flex flex-wrap items-center gap-2">
        {FORMATS.map((f) => (
          <Button
            key={f}
            icon={FileText}
            disabled={busy !== null}
            onClick={() => get(f, autodocApi.path(runId, trialId, f, lang), `${stem}_autodoc_${lang}.${f}`)}
          >
            {busy === f ? t('autodoc.preparing') : t(`autodoc.format.${f}`)}
          </Button>
        ))}
        <Button
          icon={BookOpen}
          variant="secondary"
          disabled={busy !== null}
          onClick={() =>
            get('nb', `/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(trialId)}/export/training_notebook`, `${stem}_training.ipynb`)
          }
        >
          {busy === 'nb' ? t('autodoc.preparing') : t('autodoc.notebook')}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </section>
  );
}

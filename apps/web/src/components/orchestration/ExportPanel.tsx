import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { orchestrationApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { EXPORT_FORMATS, type ExportFormat } from '@/api/orchestrationTypes';
import { usePt } from './usePt';

export function ExportPanel({ pipelineId, version }: { pipelineId: string; version?: number }) {
  const { t } = usePt();
  const [format, setFormat] = useState<ExportFormat>('yaml');
  const out = useQuery({
    queryKey: ['orch-export', pipelineId, format, version ?? null],
    queryFn: () => orchestrationApi.exportAs(pipelineId, format, version),
  });
  const download = () => {
    if (!out.data) return;
    const url = URL.createObjectURL(new Blob([out.data.content], { type: 'text/plain' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = out.data.filename;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-3">
      <div role="radiogroup" aria-label={t('pipelines.export.format')} className="flex flex-wrap gap-2">
        {EXPORT_FORMATS.map((f) => (
          <button
            key={f}
            type="button"
            role="radio"
            aria-checked={format === f}
            className={format === f ? 'btn-primary' : 'btn-secondary'}
            onClick={() => setFormat(f)}
          >
            {t(`pipelines.export.formats.${f}`)}
          </button>
        ))}
      </div>
      <p className="muted small m-0">{t(`pipelines.export.help.${format}`)}</p>
      {out.isLoading && <p className="muted">{t('pipelines.loading')}</p>}
      {out.error && <p role="alert" className="text-danger-600">{errorMessage(out.error)}</p>}
      {out.data && (
        <>
          <div className="flex items-center gap-2">
            <code className="small">{out.data.filename}</code>
            <button type="button" className="btn-secondary" onClick={() => void navigator.clipboard?.writeText(out.data!.content)}>
              {t('pipelines.export.copy')}
            </button>
            <button type="button" className="btn-secondary" onClick={download}>
              {t('pipelines.export.download')}
            </button>
          </div>
          <pre className="m-0 max-h-[28rem] overflow-auto rounded bg-ink-50 p-3 text-xs dark:bg-ink-900" data-testid="export-content">
            {out.data.content}
          </pre>
        </>
      )}
    </div>
  );
}

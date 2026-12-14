import { useEffect, useId, useRef, useState, type DragEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { FileArchive, Sparkles, UploadCloud } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { imageSourcesApi, type ImageCapabilities } from '@/api/imageEndpoints';
import { planLimitFromError } from '@/api/planLimit';
import { MAX_NAME_LENGTH } from '@/components/addData.helpers';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatBytes, formatInteger, formatPercent } from '@/i18n/format';

const MB = 1024 * 1024;

/** The folder layout the ZIP needs, as a tiny tree (file names are examples, not UI copy). */
export const TREE_EXAMPLE = ['photos.zip', '├── red-shoes/', '│   ├── 001.jpg', '│   └── 002.jpg', '└── blue-shoes/', '    └── 001.jpg'].join('\n');

/** Why `file` cannot be uploaded as the photo ZIP, as a translation key + values; null when fine. */
// eslint-disable-next-line react-refresh/only-export-components
export function zipProblem(
  file: File,
  caps: Pick<ImageCapabilities, 'max_zip_mb'>,
): { key: 'notZip'; values: { name: string } } | { key: 'tooBig'; values: { name: string; size: string; max: string } } | null {
  if (!file.name.toLowerCase().endsWith('.zip')) return { key: 'notZip', values: { name: file.name } };
  if (file.size > caps.max_zip_mb * MB) {
    return {
      key: 'tooBig',
      values: { name: file.name, size: formatBytes(file.size), max: formatInteger(caps.max_zip_mb) },
    };
  }
  return null;
}

/** "Images" tab of the Add data dialog: ZIP of photos (+ optional CSV of classes), or the sample set. */
export function ImageUploadPanel({
  workspaceId,
  caps,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  caps: ImageCapabilities;
  onDone: (name: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation('images');
  const qc = useQueryClient();
  const navigate = useNavigate();
  const nameId = useId();
  const zipRef = useRef<HTMLInputElement | null>(null);
  const csvRef = useRef<HTMLInputElement | null>(null);
  const [zip, setZip] = useState<File | null>(null);
  const [csv, setCsv] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  const opened = (id: string, sourceName: string) => {
    void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
    void qc.invalidateQueries({ queryKey: ['image-sources', workspaceId] });
    onDone(sourceName);
    navigate(`/workspaces/${workspaceId}/image-sources/${id}`);
  };

  const upload = useMutation({
    mutationFn: () => {
      if (!zip) throw new Error(t('upload.pickFirst'));
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      return imageSourcesApi.upload(
        workspaceId,
        { file: zip, name: name.trim() || zip.name.replace(/\.zip$/i, ''), labels: csv },
        { onProgress: setProgress, signal: ctrl.signal },
      );
    },
    onSuccess: (s) => opened(s.id, s.name),
  });
  const sample = useMutation({
    mutationFn: () => imageSourcesApi.sample(workspaceId, t('sample.name')),
    onSuccess: (s) => opened(s.id, s.name),
  });

  const choose = (f: File | null) => {
    setProgress(0);
    if (!f) return setZip(null);
    const p = zipProblem(f, caps);
    if (p) {
      setZip(null);
      setProblem(t(`upload.${p.key}`, p.values));
      return;
    }
    setProblem(null);
    setZip(f);
    setName((prev) => prev || f.name.replace(/\.zip$/i, ''));
  };
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    choose(e.dataTransfer.files?.[0] ?? null);
  };
  const busy = upload.isPending || sample.isPending;
  const sending = upload.isPending && progress < 1;
  const err = upload.error ?? sample.error;

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (zip && !busy) upload.mutate();
      }}
    >
      <div className="rounded-xl border border-[#ececef] bg-ink-50 p-3 text-sm dark:border-ink-800 dark:bg-ink-950">
        <p className="font-medium text-ink-900 dark:text-ink-50">
          {t('upload.layoutTitle')} <HelpTip id="data.imageClasses" />
        </p>
        <p className="mt-1 text-ink-600 dark:text-ink-300">{t('upload.layoutBody')}</p>
        <pre data-i18n-ignore className="mt-2 overflow-x-auto font-mono text-xs leading-5 text-ink-700 dark:text-ink-200">
          {TREE_EXAMPLE}
        </pre>
        <p className="mt-2 text-xs text-ink-500">
          {t('upload.limits', {
            formats: caps.formats.join(', '),
            images: formatInteger(caps.max_images),
            zip: formatInteger(caps.max_zip_mb),
            image: formatInteger(caps.max_image_mb),
          })}
        </p>
      </div>

      <div
        data-testid="images-drop-zone"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-2 rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors ${
          dragging
            ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
            : 'border-ink-300 bg-white dark:border-ink-700 dark:bg-ink-900'
        }`}
      >
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
          {zip ? <FileArchive className="h-5 w-5" aria-hidden /> : <UploadCloud className="h-5 w-5" aria-hidden />}
        </span>
        <p className="text-sm text-ink-700 dark:text-ink-200">
          {zip ? `${zip.name} (${formatBytes(zip.size)})` : t('upload.dropHint')}
        </p>
        <input
          ref={zipRef}
          type="file"
          accept=".zip,application/zip"
          aria-label={t('upload.zipAria')}
          className="sr-only"
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
        <Button onClick={() => zipRef.current?.click()}>{zip ? t('upload.chooseOther') : t('upload.choose')}</Button>
      </div>
      {problem && (
        <p role="alert" className="error">
          {problem}
        </p>
      )}

      <div>
        <label className="field" htmlFor={nameId}>
          {t('upload.name')}
        </label>
        <input
          id={nameId}
          className="input w-full"
          value={name}
          maxLength={MAX_NAME_LENGTH}
          onChange={(e) => setName(e.target.value)}
          placeholder={t('upload.namePlaceholder')}
        />
      </div>

      <div>
        <p className="field">
          {t('upload.csvLabel')} <HelpTip id="data.imageCsv" />
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={csvRef}
            type="file"
            accept=".csv,text/csv"
            aria-label={t('upload.csvAria')}
            className="sr-only"
            onChange={(e) => setCsv(e.target.files?.[0] ?? null)}
          />
          <Button onClick={() => csvRef.current?.click()}>{csv ? t('upload.chooseOther') : t('upload.csvChoose')}</Button>
          {csv && (
            <>
              <span className="text-xs text-ink-600 dark:text-ink-300">{csv.name}</span>
              <button
                type="button"
                className="text-xs text-accent-600 hover:underline dark:text-accent-400"
                onClick={() => {
                  setCsv(null);
                  if (csvRef.current) csvRef.current.value = '';
                }}
              >
                {t('upload.csvRemove')}
              </button>
            </>
          )}
        </div>
        <p className="mt-1 text-xs text-ink-500">{t('upload.csvHint')}</p>
      </div>

      {upload.isPending && (
        <div>
          <div
            role="progressbar"
            aria-label={t('upload.progressAria')}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(progress * 100)}
            className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
          >
            <div className="h-full bg-accent-600 transition-all" style={{ width: `${Math.round(progress * 100)}%` }} />
          </div>
          <p className="mt-1 text-xs text-ink-500" aria-live="polite">
            {sending ? t('upload.sending', { percent: formatPercent(progress, 0) }) : t('upload.checking')}
          </p>
        </div>
      )}
      {err &&
        (planLimitFromError(err) ? (
          <PlanLimitNotice error={err} workspaceId={workspaceId} />
        ) : (
          <p role="alert" className="error">
            {errorMessage(err)}
          </p>
        ))}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
        <div>
          <Button icon={Sparkles} disabled={busy} onClick={() => sample.mutate()}>
            {sample.isPending ? t('sample.creating') : t('sample.try')}
          </Button>
          <p className="mt-1 max-w-xs text-xs text-ink-500">{t('sample.note')}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            onClick={() => {
              abortRef.current?.abort();
              onCancel();
            }}
          >
            {t('cancel')}
          </Button>
          <Button type="submit" variant="primary" disabled={!zip || busy} title={!zip ? t('upload.pickFirst') : undefined}>
            {upload.isPending ? t('upload.uploading') : t('upload.action')}
          </Button>
        </div>
      </div>
    </form>
  );
}

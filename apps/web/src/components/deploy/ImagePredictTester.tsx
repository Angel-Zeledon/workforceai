import { useEffect, useId, useMemo, useRef, useState, type DragEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ImagePlus, X } from 'lucide-react';
import { Trans, useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { imagePredictApi, type ImagePrediction } from '@/api/imageEndpoints';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { Button } from '@/components/ui/Button';
import { formatFixed, formatPercent } from '@/i18n/format';

const MB = 1024 * 1024;
const OK_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const OK_EXT = /\.(jpe?g|png|webp)$/i;

export interface ImageLimits {
  max_images: number;
  max_image_mb: number;
}

export type PickProblem =
  | { key: 'notImage'; name: string }
  | { key: 'tooBig'; name: string; max: number }
  | { key: 'tooMany'; max: number };

/** Splits what the user picked into usable files and the problems found. */
// eslint-disable-next-line react-refresh/only-export-components
export function checkPicked(
  incoming: readonly File[],
  existing: readonly File[],
  limits: ImageLimits,
): { files: File[]; problems: PickProblem[] } {
  const files = [...existing];
  const problems: PickProblem[] = [];
  for (const f of incoming) {
    if (!OK_TYPES.includes(f.type) && !OK_EXT.test(f.name)) {
      problems.push({ key: 'notImage', name: f.name });
    } else if (f.size > limits.max_image_mb * MB) {
      problems.push({ key: 'tooBig', name: f.name, max: limits.max_image_mb });
    } else if (files.length >= limits.max_images) {
      if (!problems.some((p) => p.key === 'tooMany')) problems.push({ key: 'tooMany', max: limits.max_images });
    } else {
      files.push(f);
    }
  }
  return { files, problems };
}

/** The five most likely labels, most likely first. */
// eslint-disable-next-line react-refresh/only-export-components
export function topProbabilities(p: Record<string, number> | undefined, n = 5): [string, number][] {
  return Object.entries(p ?? {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, n);
}

/** Test tab of a photo classifier: pick photos, see the label and how sure the model is. */
export function ImagePredictTester({
  endpointSlug,
  limits,
  active = true,
}: {
  endpointSlug: string;
  limits: ImageLimits;
  active?: boolean;
}) {
  const { t } = useTranslation('images');
  const { t: td } = useTranslation('deploy');
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [problems, setProblems] = useState<PickProblem[]>([]);
  const [dragging, setDragging] = useState(false);

  const previews = useMemo(() => files.map((f) => URL.createObjectURL(f)), [files]);
  useEffect(() => () => previews.forEach((u) => URL.revokeObjectURL(u)), [previews]);

  const predict = useMutation({ mutationFn: () => imagePredictApi.predict(endpointSlug, files) });

  const add = (list: FileList | readonly File[] | null) => {
    if (!list) return;
    const res = checkPicked(Array.from(list), files, limits);
    setProblems(res.problems);
    setFiles(res.files);
    predict.reset();
  };
  const remove = (i: number) => {
    setFiles((cur) => cur.filter((_, k) => k !== i));
    predict.reset();
  };
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    add(e.dataTransfer.files);
  };
  const data = predict.data;

  return (
    <div className="card space-y-4">
      <h2 className="text-sm font-medium text-ink-900 dark:text-ink-100">{t('tester.title')}</h2>

      <div
        data-testid="image-drop-zone"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-2 rounded-xl border-2 border-dashed px-4 py-6 text-center ${
          dragging ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10' : 'border-ink-300 dark:border-ink-700'
        }`}
      >
        <ImagePlus className="h-6 w-6 text-ink-500" aria-hidden />
        <p className="text-sm text-ink-700 dark:text-ink-200">{t('tester.drop')}</p>
        <input
          id={inputId}
          ref={inputRef}
          type="file"
          multiple={limits.max_images > 1}
          accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
          aria-label={t('tester.fileAria')}
          className="sr-only"
          onChange={(e) => {
            add(e.target.files);
            e.target.value = '';
          }}
        />
        <Button onClick={() => inputRef.current?.click()}>{t('tester.choose')}</Button>
        <p className="text-xs text-ink-500">
          {t('tester.limits', { count: limits.max_images, mb: limits.max_image_mb })}
        </p>
      </div>

      {problems.length > 0 && (
        <ul role="alert" className="space-y-0.5 text-sm text-danger-700 dark:text-danger-400">
          {problems.map((p, i) => (
            <li key={i}>
              {p.key === 'notImage'
                ? t('tester.notImage', { name: p.name })
                : p.key === 'tooBig'
                  ? t('tester.tooBig', { name: p.name, mb: p.max })
                  : t('tester.tooMany', { count: p.max })}
            </li>
          ))}
        </ul>
      )}

      {files.length > 0 && (
        <ul className="grid grid-cols-3 gap-2 sm:grid-cols-5" aria-label={t('tester.chosenAria')}>
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="relative">
              <img
                src={previews[i]}
                alt={f.name}
                className="aspect-square w-full rounded-lg border border-ink-200 object-cover dark:border-ink-800"
              />
              <button
                type="button"
                aria-label={t('tester.remove', { name: f.name })}
                onClick={() => remove(i)}
                className="absolute right-1 top-1 rounded-full bg-white/90 p-1 text-ink-700 shadow hover:bg-white dark:bg-ink-900/90 dark:text-ink-200"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}

      {!active && (
        <p role="status" className="hint text-warn-700 dark:text-warn-400">
          {td('tester.inactive')}
        </p>
      )}
      {predict.error && (
        <p role="alert" className="error">
          {errorMessage(predict.error)}
        </p>
      )}

      <button
        type="button"
        className="btn-primary w-full"
        disabled={!active || files.length === 0 || predict.isPending}
        onClick={() => predict.mutate()}
      >
        {predict.isPending ? t('tester.classifying') : t('tester.send', { count: files.length })}
      </button>

      {data && (
        <section className="space-y-3" aria-live="polite" data-testid="image-results">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="font-medium text-ink-900 dark:text-ink-100">{td('tester.response')}</span>
            <span className="font-mono text-xs tabular-nums text-ink-500">
              <Trans
                t={td}
                i18nKey="tester.responseMeta"
                values={{ latency: formatFixed(data.latency_ms, 1) }}
                components={{ id: <span title={data.request_id}>{data.request_id.slice(0, 8)}…</span> }}
              />
            </span>
          </div>
          {data.model && (
            <p className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="image-model">
              {td('model.serves', { summary: modelSummary(td, data.model) })}
            </p>
          )}
          <ul className="space-y-3">
            {data.predictions.map((p) => (
              <PredictionRow key={p.index} p={p} file={files[p.index]} src={previews[p.index]} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function PredictionRow({ p, file, src }: { p: ImagePrediction; file: File | undefined; src: string | undefined }) {
  const { t } = useTranslation('images');
  const top = topProbabilities(p.probabilities);
  return (
    <li className="flex flex-col gap-3 rounded-xl border border-[#ececef] p-3 dark:border-ink-800 sm:flex-row">
      {src && (
        <img
          src={src}
          alt={file?.name ?? p.name ?? ''}
          className="h-24 w-24 shrink-0 rounded-lg border border-ink-200 object-cover dark:border-ink-800"
        />
      )}
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm text-ink-600 dark:text-ink-300">
          {t('tester.label')}{' '}
          <strong className="text-base text-ink-900 dark:text-ink-50">{String(p.prediction)}</strong>
        </p>
        <ul className="space-y-1.5" aria-label={t('tester.probsAria')}>
          {top.map(([label, v], i) => (
            <li key={label} className="grid grid-cols-[minmax(0,8rem)_1fr_3.5rem] items-center gap-2 text-xs">
              <span className="truncate text-ink-700 dark:text-ink-200" title={label}>
                {label}
              </span>
              <span className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800" aria-hidden>
                <span
                  className={`block h-full ${i === 0 ? 'bg-success-500' : 'bg-accent-500'}`}
                  style={{ width: `${Math.max(2, v * 100)}%` }}
                />
              </span>
              <span className="text-right font-mono tabular-nums text-ink-700 dark:text-ink-200">
                {formatPercent(v, 1)}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </li>
  );
}

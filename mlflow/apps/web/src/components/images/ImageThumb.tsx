import { useEffect, useState } from 'react';
import { ImageOff } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { thumbPath, type ThumbSize } from '@/api/imageEndpoints';
import { useInView } from '@/components/charts/useInView';
import { useAuthImage } from './authImage';

/**
 * One photo thumbnail, fetched with the bearer token once it is near the
 * viewport. The box is square from the first paint, so nothing shifts.
 */
export function ImageThumb({
  sourceId,
  sha256,
  size = 160,
  alt,
  className = '',
  onOpen,
}: {
  sourceId: string;
  sha256: string;
  size?: ThumbSize;
  alt: string;
  className?: string;
  /** Makes the thumbnail a button (opens the lightbox). */
  onOpen?: () => void;
}) {
  const { t } = useTranslation('images');
  const [box, setBox] = useState<HTMLElement | null>(null);
  const near = useInView(box);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (near) setSeen(true);
  }, [near]);
  const img = useAuthImage(seen ? thumbPath(sourceId, sha256, size) : null);

  const inner =
    img.status === 'ready' ? (
      <img src={img.url} alt={alt} loading="lazy" className="h-full w-full object-cover" />
    ) : img.status === 'error' ? (
      <span className="flex h-full w-full items-center justify-center text-ink-400" role="img" aria-label={t('thumb.failed')}>
        <ImageOff className="h-5 w-5" aria-hidden />
      </span>
    ) : (
      <span className="block h-full w-full animate-pulse bg-ink-100 dark:bg-ink-800" aria-hidden />
    );

  const base = `relative block aspect-square overflow-hidden rounded-lg border border-ink-200 bg-ink-50 dark:border-ink-800 dark:bg-ink-900 ${className}`;
  return onOpen ? (
    <button
      type="button"
      ref={setBox}
      onClick={onOpen}
      aria-label={t('thumb.open', { name: alt })}
      className={`${base} focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500`}
    >
      {inner}
    </button>
  ) : (
    <span ref={setBox} className={base}>
      {inner}
    </span>
  );
}

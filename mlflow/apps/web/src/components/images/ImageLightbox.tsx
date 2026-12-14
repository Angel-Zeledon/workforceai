import { useTranslation } from 'react-i18next';
import { fullImagePath } from '@/api/imageEndpoints';
import { Dialog } from '@/components/Dialog';
import { useAuthImage } from './authImage';

export interface LightboxImage {
  sourceId: string;
  sha256: string;
  /** Caption (file name, "predicted X, was Y"). */
  caption: string;
}

/** A photo at full size in the app's dialog (focus trap, Escape, focus return). */
export function ImageLightbox({ image, onClose }: { image: LightboxImage | null; onClose: () => void }) {
  const { t } = useTranslation('images');
  const img = useAuthImage(image ? fullImagePath(image.sourceId, image.sha256) : null);
  return (
    <Dialog open={image !== null} onClose={onClose} title={t('lightbox.title')} description={image?.caption} size="lg">
      <div className="flex min-h-[12rem] items-center justify-center">
        {img.status === 'ready' && (
          <img src={img.url} alt={image?.caption ?? ''} className="max-h-[70vh] max-w-full rounded-lg object-contain" />
        )}
        {img.status === 'loading' && <p className="text-sm text-ink-500">{t('lightbox.loading')}</p>}
        {img.status === 'error' && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {t('lightbox.failed')}
          </p>
        )}
      </div>
    </Dialog>
  );
}

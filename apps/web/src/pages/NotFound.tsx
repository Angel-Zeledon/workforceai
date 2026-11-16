import { Link, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Compass, House } from 'lucide-react';
import { FullPageMessage } from '@/components/FullPageState';

/** Catch-all route: a translated 404 with a way home. */
export function NotFound() {
  const { t } = useTranslation();
  const nav = useNavigate();
  const canGoBack = typeof window !== 'undefined' && window.history.length > 1;
  return (
    <FullPageMessage
      icon={<Compass size={20} aria-hidden />}
      eyebrow={t('notFound.code')}
      title={t('notFound.title')}
      body={t('notFound.body')}
    >
      {canGoBack && (
        <button type="button" className="btn-secondary" onClick={() => nav(-1)}>
          <ArrowLeft size={14} aria-hidden />
          {t('notFound.back')}
        </button>
      )}
      <Link to="/" className="btn-accent">
        <House size={14} aria-hidden />
        {t('notFound.home')}
      </Link>
    </FullPageMessage>
  );
}

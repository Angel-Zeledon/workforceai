import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { legalUrl } from '@/legal/legalUrl';

/** Terms | Privacy | Cookies links (to the public legal pages), shared by Login, Signup and the shell. */
export function LegalFooter({ className = '' }: { className?: string }) {
  const { t } = useTranslation();
  const link =
    'px-3 first:pl-0 last:pr-0 text-ink-500 hover:text-accent-600 hover:underline';
  return (
    <nav
      aria-label={t('legal.navLabel')}
      className={`flex items-center gap-0 text-xs divide-x divide-ink-200 dark:divide-ink-700 ${className}`}
    >
      <a href={legalUrl('terms')} target="_blank" rel="noopener noreferrer" className={link}>
        {t('legal.terms')}
      </a>
      <a href={legalUrl('privacy')} target="_blank" rel="noopener noreferrer" className={link}>
        {t('legal.privacy')}
      </a>
      <a href={legalUrl('cookies')} target="_blank" rel="noopener noreferrer" className={link}>
        {t('legal.cookies')}
      </a>
      <Link to="/status" className={link}>
        {t('legal.status')}
      </Link>
    </nav>
  );
}

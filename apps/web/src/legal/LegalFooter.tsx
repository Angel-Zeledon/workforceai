import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

/** Terms | Privacy | Cookies links, shared by Login, Signup and legal pages. */
export function LegalFooter({ className = '' }: { className?: string }) {
  const { t } = useTranslation();
  const link =
    'px-3 first:pl-0 last:pr-0 text-ink-500 hover:text-accent-600 hover:underline';
  return (
    <nav
      aria-label={t('legal.navLabel')}
      className={`flex items-center gap-0 text-xs divide-x divide-ink-200 dark:divide-ink-700 ${className}`}
    >
      <Link to="/legal/terms" className={link}>
        {t('legal.terms')}
      </Link>
      <Link to="/legal/privacy" className={link}>
        {t('legal.privacy')}
      </Link>
      <Link to="/legal/cookies" className={link}>
        {t('legal.cookies')}
      </Link>
      <Link to="/status" className={link}>
        {t('legal.status')}
      </Link>
    </nav>
  );
}

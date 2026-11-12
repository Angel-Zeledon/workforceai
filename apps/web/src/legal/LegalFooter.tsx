import { Link } from 'react-router-dom';

/** Terms | Privacy | Cookies links, shared by Login, Signup and legal pages. */
export function LegalFooter({ className = '' }: { className?: string }) {
  const link =
    'px-3 first:pl-0 last:pr-0 text-ink-500 hover:text-accent-600 hover:underline';
  return (
    <nav
      aria-label="Legal"
      className={`flex items-center gap-0 text-xs divide-x divide-ink-200 dark:divide-ink-700 ${className}`}
    >
      <Link to="/legal/terms" className={link}>
        Terms
      </Link>
      <Link to="/legal/privacy" className={link}>
        Privacy
      </Link>
      <Link to="/legal/cookies" className={link}>
        Cookies
      </Link>
    </nav>
  );
}

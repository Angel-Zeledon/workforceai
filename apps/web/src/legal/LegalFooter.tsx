import { Link } from 'react-router-dom';

/** Terms | Privacy | Cookies links, shared by Login, Signup and legal pages. */
export function LegalFooter({ className = '' }: { className?: string }) {
  const link = 'text-ink-500 hover:text-accent-600 hover:underline';
  return (
    <nav
      aria-label="Legal"
      className={`flex items-center gap-3 text-xs ${className}`}
    >
      <Link to="/legal/terms" className={link}>
        Terms
      </Link>
      <span aria-hidden="true" className="text-ink-300">
        |
      </span>
      <Link to="/legal/privacy" className={link}>
        Privacy
      </Link>
      <span aria-hidden="true" className="text-ink-300">
        |
      </span>
      <Link to="/legal/cookies" className={link}>
        Cookies
      </Link>
    </nav>
  );
}

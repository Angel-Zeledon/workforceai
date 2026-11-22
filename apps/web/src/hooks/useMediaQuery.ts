import { useEffect, useState } from 'react';

function query(q: string, fallback: boolean): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return fallback;
  return window.matchMedia(q).matches;
}

/**
 * Live `matchMedia` result. `fallback` is used where matchMedia does not
 * exist (jsdom, old browsers).
 */
export function useMediaQuery(q: string, fallback = false): boolean {
  const [matches, setMatches] = useState(() => query(q, fallback));
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(q);
    const onChange = () => setMatches(media.matches);
    onChange();
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, [q]);
  return matches;
}

/** Tailwind `md` and up (>= 768px). Desktop when matchMedia is unavailable. */
export function useIsDesktop(): boolean {
  return useMediaQuery('(min-width: 768px)', true);
}

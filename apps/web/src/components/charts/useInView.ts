import { useEffect, useState } from 'react';

/**
 * True while `el` is near the viewport (`rootMargin` ahead of it). Without
 * IntersectionObserver (old browsers, tests) it is always true.
 */
export function useInView(el: Element | null, rootMargin = '300px'): boolean {
  const supported = typeof IntersectionObserver !== 'undefined';
  const [inView, setInView] = useState(!supported);
  useEffect(() => {
    if (!el || !supported) return;
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) setInView(e.isIntersecting);
    }, { rootMargin });
    io.observe(el);
    return () => io.disconnect();
  }, [el, rootMargin, supported]);
  return inView;
}

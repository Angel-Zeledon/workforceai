import { useEffect, useState, type RefObject } from 'react';

/**
 * The shell's `<main>` is an (unused) scroll box, which would trap anything
 * sticky inside the editor. While mounted it clips sideways only, and the bars
 * stuck above it (top bar, project flow bar) are measured so the editor's own
 * sticky parts rest right under them (`--shell-top`).
 */
export function useShellTop(ref: RefObject<HTMLElement>, ready: boolean): number {
  const [top, setTop] = useState(0);
  useEffect(() => {
    const main = ready ? ref.current?.closest('main') : null;
    const parent = main?.parentElement;
    if (!main || !parent) return;
    const previous = main.style.overflow;
    main.style.overflow = 'clip visible';
    const measure = () => {
      let sum = 0;
      for (const el of [...parent.children]) {
        if (el === main) break;
        if (getComputedStyle(el).position === 'sticky') sum += (el as HTMLElement).offsetHeight;
      }
      setTop(sum);
    };
    measure();
    const observer = new MutationObserver(measure);
    observer.observe(parent, { childList: true });
    window.addEventListener('resize', measure);
    return () => {
      main.style.overflow = previous;
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [ref, ready]);
  return top;
}

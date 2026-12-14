/**
 * Asks before leaving a page with unsaved work: links and programmatic
 * navigation, the browser's Back / Forward, and closing or reloading the tab.
 * Changing only the query string of the same page is not leaving.
 *
 * The app uses `<BrowserRouter>` (no data router), so React Router's
 * `useBlocker` is not available: pushes / replaces are held at the navigator
 * and a history pop is put back until the user decides.
 */

import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  UNSAFE_NavigationContext as NavigationContext,
  parsePath,
  useLocation,
  type To,
} from 'react-router-dom';
import { clearPopHandler, setPopHandler } from './popGuard';

export interface LeaveGuard {
  /** Someone tried to leave and has to decide. */
  asking: boolean;
  leave: () => void;
  stay: () => void;
  /** Navigate without asking (the page's own move after a save). */
  bypass: (navigate: () => void) => void;
}

function pathOf(to: To): string | undefined {
  return (typeof to === 'string' ? parsePath(to) : to).pathname;
}

/**
 * @param staysOn paths that are still this page (besides the current one) when
 * the browser's Back / Forward lands on them. A push or replace to one of them
 * is still a move to another version, so it asks.
 */
export function useLeaveGuard(active: boolean, staysOn?: (pathname: string) => boolean): LeaveGuard {
  const { navigator } = useContext(NavigationContext);
  const { pathname } = useLocation();
  const [proceed, setProceed] = useState<(() => void) | null>(null);
  const bypassing = useRef(false);
  const ignorePops = useRef(0);
  const stays = useRef((_: string): boolean => true);
  stays.current = (p) => p === pathname || (staysOn?.(p) ?? false);
  const here = useRef(pathname);
  here.current = pathname;

  useEffect(() => {
    if (!active) return;
    const { push, replace } = navigator;
    /** Position in the session history, as the router records it. */
    const position = () => (window.history.state as { idx?: number } | null)?.idx;
    let index = position();
    const hold =
      (original: typeof push): typeof push =>
      (to, ...rest) => {
        const target = pathOf(to);
        if (bypassing.current || target === undefined || target === here.current) {
          original.call(navigator, to, ...rest);
          index = position();
        } else {
          setProceed(() => () => original.call(navigator, to, ...rest));
        }
      };
    navigator.push = hold(push);
    navigator.replace = hold(replace);

    const onPop = (e: PopStateEvent) => {
      if (ignorePops.current > 0) {
        ignorePops.current -= 1;
        e.stopImmediatePropagation();
        return;
      }
      const next = (e.state as { idx?: number } | null)?.idx;
      if (bypassing.current || stays.current(window.location.pathname)) {
        index = next;
        return;
      }
      if (index === undefined || next === undefined || next === index) return;
      const delta = next - index;
      e.stopImmediatePropagation();
      ignorePops.current += 1;
      window.history.go(-delta);
      setProceed(() => () => window.history.go(delta));
    };
    setPopHandler(onPop);

    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onUnload);
    return () => {
      navigator.push = push;
      navigator.replace = replace;
      clearPopHandler(onPop);
      window.removeEventListener('beforeunload', onUnload);
    };
  }, [active, navigator]);

  const bypass = useCallback((navigate: () => void) => {
    bypassing.current = true;
    try {
      navigate();
    } finally {
      bypassing.current = false;
    }
  }, []);
  const leave = useCallback(() => {
    const go = proceed;
    setProceed(null);
    if (!go) return;
    // A history move lands later: keep the door open until it does.
    bypassing.current = true;
    go();
    setTimeout(() => {
      bypassing.current = false;
    }, 500);
  }, [proceed]);
  const stay = useCallback(() => setProceed(null), []);
  return { asking: proceed !== null, leave, stay, bypass };
}

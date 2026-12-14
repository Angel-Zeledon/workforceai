import { useEffect } from 'react';
import { useLocation, useNavigationType } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { documentTitle } from '@/config';
import { titleKeyFor } from '@/routeTitles';

/** Keeps `document.title` as "<Page> · <brand>", in the current language. */
export function DocumentTitle() {
  const { pathname } = useLocation();
  const { t, i18n } = useTranslation();
  const page = t(titleKeyFor(pathname));
  useEffect(() => {
    document.title = documentTitle(page);
  }, [page, i18n.language]);
  return null;
}

/**
 * New page, new scroll position: scroll to the top on push/replace
 * navigations. Back/forward (POP) keeps the browser's restored position.
 */
export function ScrollToTop() {
  const { pathname } = useLocation();
  const navType = useNavigationType();
  useEffect(() => {
    if (navType === 'POP') return;
    try {
      window.scrollTo({ top: 0, left: 0 });
    } catch {
      /* non-browser environment */
    }
    const main = document.getElementById('main-content');
    if (main) main.scrollTop = 0;
  }, [pathname, navType]);
  return null;
}

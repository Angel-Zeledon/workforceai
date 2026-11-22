/**
 * `useBreadcrumbs()`: the trail of the current page, built from the route
 * registry. Pages never build their own; the shell renders it in the top bar
 * (and the mobile up-arrow goes to `parentCrumb(crumbs)`).
 */
import { createContext, useContext, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { CrumbArgs } from '@/nav/routes';
import { buildBreadcrumbs, type Crumb } from '@/nav/resolve';
import { useNavContext } from '@/nav/useNavContext';

export function useBreadcrumbs(): Crumb[] {
  const nav = useNavContext();
  const { t } = useTranslation('nav');
  const tc = useMemo<CrumbArgs['t']>(() => {
    // Keys are checked by `CrumbKey`; i18next cannot type a dynamic key + vars.
    const untyped = t as unknown as (key: string, vars?: Record<string, string>) => string;
    return (key, vars) => untyped(`crumbs.${key}`, vars);
  }, [t]);
  return buildBreadcrumbs({ nav, entities: nav.entities, t: tc });
}

/**
 * True inside the shell's top bar host (`<BreadcrumbHost>`): the shell then
 * owns the breadcrumb and `PageHeader` does not render one inline.
 */
export const BreadcrumbHostContext = createContext(false);

export function useBreadcrumbHost(): boolean {
  return useContext(BreadcrumbHostContext);
}

/**
 * Page names for `document.title`, derived from the route registry
 * (`src/nav/routes.ts`): add a page there, not here.
 */
import { ROUTES, type TitleKey } from '@/nav/routes';
import { matchRoute } from '@/nav/resolve';

export type { TitleKey };

/** Route pattern -> page name for `document.title`. */
export const ROUTE_TITLES: ReadonlyArray<readonly [string, TitleKey]> = ROUTES.map(
  (r) => [r.path, r.title] as const,
);

/** The title key for a pathname; unknown paths are the 404 page. */
export function titleKeyFor(pathname: string): TitleKey {
  return matchRoute(pathname)?.route.title ?? 'app.pageTitles.notFound';
}

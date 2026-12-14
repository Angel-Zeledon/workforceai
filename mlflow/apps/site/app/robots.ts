/**
 * `/robots.txt` for the static export. Everything is public; the search
 * index JSON is not useful to crawlers. Unfinished stubs and untranslated
 * fallbacks carry `noindex` in their own metadata.
 */
import type { MetadataRoute } from 'next';

import { SITE_URL } from '@/lib/site-url';

// Static export requires explicit force-static on metadata routes.
export const dynamic = 'force-static';

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: '*',
        allow: '/',
        disallow: '/search/',
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}

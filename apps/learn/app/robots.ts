/** `/robots.txt`: everything is public; stubs and untranslated fallbacks carry noindex. */
import type { MetadataRoute } from 'next';

import { LEARN_URL } from '@/lib/urls';

export const dynamic = 'force-static';

export default function robots(): MetadataRoute.Robots {
  return { rules: [{ userAgent: '*', allow: '/' }], sitemap: `${LEARN_URL}/sitemap.xml`, host: LEARN_URL };
}

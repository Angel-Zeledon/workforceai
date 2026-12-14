import type { MetadataRoute } from 'next';

import { PORTAL_URL } from '@/lib/urls';

export const dynamic = 'force-static';

export default function robots(): MetadataRoute.Robots {
  return { rules: [{ userAgent: '*', allow: '/' }], host: PORTAL_URL };
}

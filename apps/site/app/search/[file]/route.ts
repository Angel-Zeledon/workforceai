/**
 * Static docs search index: /search/docs-en.json and /search/docs-es.json.
 * Generated at build time (static export writes each as a file).
 */
import { buildSearchIndex } from '@/lib/docs/search';
import { LOCALES, isLocale } from '@/lib/i18n';

export const dynamic = 'force-static';
export const dynamicParams = false;

export function generateStaticParams() {
  return LOCALES.map((l) => ({ file: `docs-${l}.json` }));
}

export async function GET(_req: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  const locale = file.replace(/^docs-/, '').replace(/\.json$/, '');
  if (!isLocale(locale)) return new Response('not found', { status: 404 });
  return Response.json(buildSearchIndex(locale));
}

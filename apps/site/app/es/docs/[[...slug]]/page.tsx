/** Spanish docs: /es/docs/<slug>/ (content/docs/es, English fallback). */
import { DocsPage, docsMetadata, docsStaticParams } from '@/components/docs/DocsPage';

interface PageProps {
  params: Promise<{ slug?: string[] }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return docsStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  return docsMetadata('es', (await params).slug);
}

export default async function Page({ params }: PageProps) {
  return <DocsPage locale="es" slugParts={(await params).slug} />;
}

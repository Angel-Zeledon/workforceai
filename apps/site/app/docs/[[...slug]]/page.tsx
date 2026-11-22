/** English docs: /docs/<slug>/ (content/docs/en). */
import { DocsPage, docsMetadata, docsStaticParams } from '@/components/docs/DocsPage';

interface PageProps {
  params: Promise<{ slug?: string[] }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return docsStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  return docsMetadata('en', (await params).slug);
}

export default async function Page({ params }: PageProps) {
  return <DocsPage locale="en" slugParts={(await params).slug} />;
}

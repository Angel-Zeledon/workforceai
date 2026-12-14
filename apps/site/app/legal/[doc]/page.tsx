import { notFound } from 'next/navigation';

import { LegalDocPage } from '@/components/legal/LegalPages';
import { LEGAL_SLUGS } from '@/lib/legal';
import { legalMetadata } from '@/lib/legal-meta';

export const dynamic = 'force-static';
export const dynamicParams = false;

export function generateStaticParams() {
  return LEGAL_SLUGS.map((doc) => ({ doc }));
}

export async function generateMetadata({ params }: { params: Promise<{ doc: string }> }) {
  const { doc } = await params;
  return legalMetadata('en', doc);
}

export default async function Page({ params }: { params: Promise<{ doc: string }> }) {
  const { doc } = await params;
  if (!LEGAL_SLUGS.includes(doc)) notFound();
  return <LegalDocPage locale="en" slug={doc} />;
}

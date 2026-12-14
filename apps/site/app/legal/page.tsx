import { LegalIndexPage } from '@/components/legal/LegalPages';
import { legalMetadata } from '@/lib/legal-meta';

export const dynamic = 'force-static';
export const metadata = legalMetadata('en');

export default function Page() {
  return <LegalIndexPage locale="en" />;
}

import type { Metadata } from 'next';

import { FeaturesPage, featuresMetadata } from '@/components/FeaturesPage';

export const dynamic = 'force-static';
export const metadata: Metadata = featuresMetadata('en');

export default function Page() {
  return <FeaturesPage locale="en" />;
}

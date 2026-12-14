/**
 * Home: mymlflow.com/. The brand with its two independent products side by
 * side (Office, Labs). Copy in `lib/brand-copy.ts`; the Spanish page is
 * `app/es/page.tsx`; the products live at /office and /labs.
 */
import { BrandHome } from '@/components/BrandHome';
import { brandMetadata } from '@/lib/brand-meta';

export const metadata = brandMetadata('en');

export default function Page() {
  return <BrandHome locale="en" />;
}

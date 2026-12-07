/**
 * Landing page: mymlflow.com/. Each section is a small Server Component
 * under `app/(home)/sections/`; the copy lives in `lib/home-copy.ts` and the
 * Spanish page is `app/es/page.tsx`.
 */
import { HomePage } from '@/components/HomePage';
import { homeMetadata } from '@/lib/home-meta';

export const metadata = homeMetadata('en');

export default function Page() {
  return <HomePage locale="en" />;
}

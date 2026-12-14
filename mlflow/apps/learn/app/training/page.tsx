/** /training/: the course catalog (canonical /courses/). */
import { CatalogPage, catalogMetadata } from '@/components/academy/CoursePages';

export const metadata = catalogMetadata('en');

export default function Page() {
  return <CatalogPage locale="en" />;
}

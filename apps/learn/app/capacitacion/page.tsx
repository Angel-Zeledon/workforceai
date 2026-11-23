/** /capacitacion/: the course catalog (canonical /es/courses/). */
import { CatalogPage, catalogMetadata } from '@/components/academy/CoursePages';

export const metadata = catalogMetadata('es');

export default function Page() {
  return <CatalogPage locale="es" />;
}

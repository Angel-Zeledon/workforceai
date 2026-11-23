/** The certification exam (es): /capacitacion/examen/. Needs no course progress. */
import { CertificationPage, certificationMetadata } from '@/components/academy/CoursePages';

export const metadata = certificationMetadata('es');

export default function Page() {
  return <CertificationPage locale="es" />;
}

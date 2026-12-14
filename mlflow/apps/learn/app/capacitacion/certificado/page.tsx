/**
 * Public certificate verification (es): /capacitacion/certificado/<ID>. nginx
 * serves this one static page for every ID; the client reads it from the path.
 */
import { VerifyPage, verifyMetadata } from '@/components/academy/CoursePages';

export const metadata = verifyMetadata('es');

export default function Page() {
  return <VerifyPage locale="es" />;
}

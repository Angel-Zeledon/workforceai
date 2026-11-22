/** Public certificate verification (es): `?code=` is read on the client. */
import { VerifyPage, verifyMetadata } from '@/components/academy/CoursePages';

export const metadata = verifyMetadata('es');

export default function Page() {
  return <VerifyPage locale="es" />;
}

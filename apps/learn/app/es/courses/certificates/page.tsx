/** The learner's certificates (es, client side, noindex). */
import { CertificatesPage, certificatesMetadata } from '@/components/academy/CoursePages';

export const metadata = certificatesMetadata('es');

export default function Page() {
  return <CertificatesPage locale="es" />;
}

/** The learner's certificates (en, client side, noindex). */
import { CertificatesPage, certificatesMetadata } from '@/components/academy/CoursePages';

export const metadata = certificatesMetadata('en');

export default function Page() {
  return <CertificatesPage locale="en" />;
}

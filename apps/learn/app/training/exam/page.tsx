/** The certification exam (en): /training/exam/. Needs no course progress. */
import { CertificationPage, certificationMetadata } from '@/components/academy/CoursePages';

export const metadata = certificationMetadata('en');

export default function Page() {
  return <CertificationPage locale="en" />;
}

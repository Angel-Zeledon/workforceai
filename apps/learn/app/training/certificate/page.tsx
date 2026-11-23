/**
 * Public certificate verification (en): /training/certificate/<ID>. nginx
 * serves this one static page for every ID; the client reads it from the path.
 */
import { VerifyPage, verifyMetadata } from '@/components/academy/CoursePages';

export const metadata = verifyMetadata('en');

export default function Page() {
  return <VerifyPage locale="en" />;
}

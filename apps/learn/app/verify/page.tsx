/** Public certificate verification (en): `?code=` is read on the client. */
import { VerifyPage, verifyMetadata } from '@/components/academy/CoursePages';

export const metadata = verifyMetadata('en');

export default function Page() {
  return <VerifyPage locale="en" />;
}

/** Magic-link landing (en, client side, noindex). */
import { SigninPage, signinMetadata } from '@/components/academy/CoursePages';

export const metadata = signinMetadata('en');

export default function Page() {
  return <SigninPage locale="en" />;
}

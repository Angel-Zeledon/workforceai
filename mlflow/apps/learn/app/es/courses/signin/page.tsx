/** Magic-link landing (es, client side, noindex). */
import { SigninPage, signinMetadata } from '@/components/academy/CoursePages';

export const metadata = signinMetadata('es');

export default function Page() {
  return <SigninPage locale="es" />;
}

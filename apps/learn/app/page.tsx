/** Learning home: the two areas (en). */
import { HomePage, homeMetadata } from '@/components/academy/ProductPages';

export const metadata = homeMetadata('en');

export default function Page() {
  return <HomePage locale="en" />;
}

/** mymlflow labs courses (en). */
import { ProductPage, productMetadata } from '@/components/academy/ProductPages';

export const metadata = productMetadata('en', 'labs');

export default function Page() {
  return <ProductPage locale="en" product="labs" />;
}

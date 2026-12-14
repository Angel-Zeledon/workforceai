/** mymlflow office courses (en). */
import { ProductPage, productMetadata } from '@/components/academy/ProductPages';

export const metadata = productMetadata('en', 'office');

export default function Page() {
  return <ProductPage locale="en" product="office" />;
}

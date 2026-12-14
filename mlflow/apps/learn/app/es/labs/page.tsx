/** mymlflow labs courses (es). */
import { ProductPage, productMetadata } from '@/components/academy/ProductPages';

export const metadata = productMetadata('es', 'labs');

export default function Page() {
  return <ProductPage locale="es" product="labs" />;
}

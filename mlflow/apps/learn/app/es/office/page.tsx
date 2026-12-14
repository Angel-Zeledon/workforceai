/** mymlflow office courses (es). */
import { ProductPage, productMetadata } from '@/components/academy/ProductPages';

export const metadata = productMetadata('es', 'office');

export default function Page() {
  return <ProductPage locale="es" product="office" />;
}

/** Portada en español: mymlflow.com/es/. */
import { BrandHome } from '@/components/BrandHome';
import { brandMetadata } from '@/lib/brand-meta';

export const metadata = brandMetadata('es');

export default function Page() {
  return <BrandHome locale="es" />;
}

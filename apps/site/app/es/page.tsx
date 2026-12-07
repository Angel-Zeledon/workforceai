/** Spanish landing page: mymlflow.com/es/. */
import { HomePage } from '@/components/HomePage';
import { homeMetadata } from '@/lib/home-meta';

export const metadata = homeMetadata('es');

export default function Page() {
  return <HomePage locale="es" />;
}

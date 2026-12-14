import PortalView from '@/components/PortalView';
import { metaFor } from '@/lib/page-meta';

export const metadata = metaFor('es');

export default function Page() {
  return <PortalView locale="es" />;
}

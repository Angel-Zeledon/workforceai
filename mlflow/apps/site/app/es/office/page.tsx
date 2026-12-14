/** Página de mymlflow Oficinas: mymlflow.com/es/office. */
import { OfficePage } from '@/components/office/OfficePage';
import { officeMetadata } from '@/lib/office-meta';

export const metadata = officeMetadata('es');

export default function Page() {
  return <OfficePage locale="es" />;
}

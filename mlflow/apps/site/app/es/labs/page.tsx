/** Página de mymlflow Laboratorio: mymlflow.com/es/labs. */
import { LabsPage } from '@/components/LabsPage';
import { labsMetadata } from '@/lib/labs-meta';

export const metadata = labsMetadata('es');

export default function Page() {
  return <LabsPage locale="es" />;
}

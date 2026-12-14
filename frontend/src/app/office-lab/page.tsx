// EXPERIMENTAL (spike, desechable): comparación de motores de animación para la oficina. Fuera del menú, solo por URL.
import { LabPage } from "@/components/officeLab/LabPage";

export const metadata = { title: "Laboratorio de animación · mymlflow Oficinas", robots: { index: false, follow: false } };

export default function Page() {
  return <LabPage />;
}

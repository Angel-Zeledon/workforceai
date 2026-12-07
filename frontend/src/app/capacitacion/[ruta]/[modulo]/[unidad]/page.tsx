import { UnitPage } from "@/components/learn/UnitPage";

export const metadata = { title: "Unidad | Capacitación" };

export default async function Page({ params }: { params: Promise<{ ruta: string; modulo: string; unidad: string }> }) {
  const { ruta, modulo, unidad } = await params;
  return <UnitPage rutaId={ruta} moduloId={modulo} unidadId={unidad} />;
}

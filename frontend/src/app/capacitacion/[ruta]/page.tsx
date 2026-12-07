import { RoutePage } from "@/components/learn/RoutePage";

export const metadata = { title: "Ruta de aprendizaje | Capacitación" };

export default async function Page({ params }: { params: Promise<{ ruta: string }> }) {
  const { ruta } = await params;
  return <RoutePage rutaId={ruta} />;
}

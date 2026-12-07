import { ExamScreen } from "@/components/learn/ExamScreen";

export const metadata = { title: "Examen de certificación | Capacitación" };

export default async function Page({ params }: { params: Promise<{ ruta: string }> }) {
  const { ruta } = await params;
  return <ExamScreen rutaId={ruta} />;
}

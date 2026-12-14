/** Module page (es). */
import { ModulePage, moduleMetadata, moduleStaticParams } from '@/components/lesson/CurriculumPages';

interface PageProps {
  params: Promise<{ module: string }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return moduleStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  return moduleMetadata('es', (await params).module);
}

export default async function Page({ params }: PageProps) {
  return <ModulePage locale="es" module={(await params).module} />;
}

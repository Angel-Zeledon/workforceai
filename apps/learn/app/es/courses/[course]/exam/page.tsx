/** Old address of the exam; canonical is certificationHref (es). */
import { ExamPage, examMetadata, courseStaticParams } from '@/components/academy/CoursePages';

interface PageProps {
  params: Promise<{ course: string }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return courseStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  return examMetadata('es', (await params).course);
}

export default async function Page({ params }: PageProps) {
  return <ExamPage locale="es" course={(await params).course} />;
}

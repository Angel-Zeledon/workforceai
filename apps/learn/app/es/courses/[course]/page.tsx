/** Course page (es): outline, progress, exam and certificate cards. */
import { CoursePage, courseMetadata, courseStaticParams } from '@/components/academy/CoursePages';

interface PageProps {
  params: Promise<{ course: string }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return courseStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  return courseMetadata('es', (await params).course);
}

export default async function Page({ params }: PageProps) {
  return <CoursePage locale="es" id={(await params).course} />;
}

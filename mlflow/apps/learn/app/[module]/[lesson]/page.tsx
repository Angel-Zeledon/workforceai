/** Lesson page (en): content/lessons/en/<module>/<lesson>.mdx. */
import { LessonPage, lessonMetadata, lessonStaticParams } from '@/components/lesson/LessonPage';

interface PageProps {
  params: Promise<{ module: string; lesson: string }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return lessonStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  const p = await params;
  return lessonMetadata('en', `${p.module}/${p.lesson}`);
}

export default async function Page({ params }: PageProps) {
  const p = await params;
  return <LessonPage locale="en" slug={`${p.module}/${p.lesson}`} />;
}

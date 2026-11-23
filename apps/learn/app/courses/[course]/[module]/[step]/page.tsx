/** Course step (en): content/courses/<course>/en/<module>/<step>.mdx. */
import { StepPage, stepMetadata, stepStaticParams } from '@/components/academy/CoursePages';

interface PageProps {
  params: Promise<{ course: string; module: string; step: string }>;
}

export const dynamicParams = false;

export function generateStaticParams() {
  return stepStaticParams();
}

export async function generateMetadata({ params }: PageProps) {
  const p = await params;
  return stepMetadata('en', p.course, `${p.module}/${p.step}`);
}

export default async function Page({ params }: PageProps) {
  const p = await params;
  return <StepPage locale="en" course={p.course} stepKey={`${p.module}/${p.step}`} />;
}

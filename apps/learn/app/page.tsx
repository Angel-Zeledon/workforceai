/** Curriculum home (en). */
import { HomePage, homeMetadata } from '@/components/lesson/CurriculumPages';

export const metadata = homeMetadata('en');

export default function Page() {
  return <HomePage locale="en" />;
}

/** Curriculum home (es). */
import { HomePage, homeMetadata } from '@/components/lesson/CurriculumPages';

export const metadata = homeMetadata('es');

export default function Page() {
  return <HomePage locale="es" />;
}

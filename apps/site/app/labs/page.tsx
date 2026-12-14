/** mymlflow Labs page: mymlflow.com/labs (the former landing page). */
import { LabsPage } from '@/components/LabsPage';
import { labsMetadata } from '@/lib/labs-meta';

export const metadata = labsMetadata('en');

export default function Page() {
  return <LabsPage locale="en" />;
}

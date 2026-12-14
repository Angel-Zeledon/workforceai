/** mymlflow Office page: mymlflow.com/office. */
import { OfficePage } from '@/components/office/OfficePage';
import { officeMetadata } from '@/lib/office-meta';

export const metadata = officeMetadata('en');

export default function Page() {
  return <OfficePage locale="en" />;
}

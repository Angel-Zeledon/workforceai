import PortalView from '@/components/PortalView';
import { metaFor } from '@/lib/page-meta';

export const metadata = metaFor('en');

export default function Page() {
  return <PortalView locale="en" />;
}

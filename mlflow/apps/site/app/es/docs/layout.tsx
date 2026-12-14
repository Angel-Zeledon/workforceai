import type { ReactNode } from 'react';

import { DocsShell } from '@/components/docs/DocsShell';

export default function DocsLayoutEs({ children }: { children: ReactNode }) {
  return <DocsShell locale="es">{children}</DocsShell>;
}

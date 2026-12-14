/**
 * `/workspaces/:wsId/audit-logs` — workspace-scoped audit log (workspace admins
 * and superusers; the API enforces it). Linked from the workspace admin hub
 * and the AI advisor history.
 */

import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { AuditLogPanel } from '@/pages/AuditLogViewer';
import { HelpTip } from '@/components/ui/HelpTip';
import { AuditChainCard } from '@/components/restgaps/AuditChainCard';

export function WorkspaceAuditLogs() {
  const { wsId } = useParams<{ wsId: string }>();
  const { t } = useTranslation('admin');
  return (
    <div className="space-y-5">
      <SectionHeader help={<HelpTip id="workspace.auditLog" />} title={t('wsAudit.title')} description={t('wsAudit.subtitle')} />
      <AuditChainCard wsId={wsId ?? ''} />
      <AuditLogPanel workspaceId={wsId ?? ''} />
    </div>
  );
}

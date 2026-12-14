/**
 * "Ask data science": a button for the analyst pages (Ask, SQL editor, Explore, dashboards).
 * It opens the request form with the page's context attached.
 */
import { useState } from 'react';
import { MessageSquarePlus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { NewRequestDialog, type RequestContext } from '@/components/requests/NewRequestDialog';
import { Button } from '@/components/ui/Button';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

export function AskDataScienceButton({
  wsId,
  context,
  defaultQuestion,
  disabled,
}: {
  wsId: string;
  context: RequestContext;
  /** Text to start the question with (the user can change it). */
  defaultQuestion?: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation('requests');
  const { canWrite } = useWorkspaceAccess(wsId);
  const [open, setOpen] = useState(false);
  if (!canWrite) return null;
  const label = context.name ?? t(`context.${context.kind}`);
  return (
    <>
      <Button icon={MessageSquarePlus} disabled={disabled} title={t('ask.buttonHint')} onClick={() => setOpen(true)}>
        {t('ask.button')}
      </Button>
      {open ? (
        <NewRequestDialog
          wsId={wsId}
          open
          onClose={() => setOpen(false)}
          context={context}
          defaultTitle={context.name ? t('ask.titleFrom', { name: label }).slice(0, 160) : ''}
          defaultQuestion={defaultQuestion ?? (context.name ? t('ask.questionFrom', { name: label }) : '')}
        />
      ) : null}
    </>
  );
}

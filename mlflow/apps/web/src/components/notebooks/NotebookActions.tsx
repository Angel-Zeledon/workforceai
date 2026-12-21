/**
 * The notebook toolbar additions: versions, git push / pull, run as job,
 * copy pipeline step. Rendered by both the server-notebook list rows and the
 * browser editor.
 */

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { notebookMgmtApi } from '@/api/notebookServers';
import { Button } from '@/components/ui/Button';
import { RunJobDialog } from '@/components/notebooks/RunJobDialog';
import { VersionsDrawer } from '@/components/notebooks/VersionsDrawer';
import { copyText } from '@/lib/copyText';

export function NotebookActions({
  notebookId,
  canEdit,
  showRun = true,
  onRestored,
}: {
  notebookId: string;
  canEdit: boolean;
  showRun?: boolean;
  onRestored?: () => void;
}) {
  const { t } = useTranslation('nbservers');
  const [versions, setVersions] = useState(false);
  const [run, setRun] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const push = useMutation({
    mutationFn: () => notebookMgmtApi.gitPush(notebookId, { strip_outputs: true }),
    onSuccess: (r) => setNote(t('git.pushed', { path: r.path })),
  });
  const pull = useMutation({
    mutationFn: () => notebookMgmtApi.gitPull(notebookId),
    onSuccess: (r) => {
      setNote(r.changed === false ? t('git.upToDate') : t('git.pulled', { path: r.path }));
      if (r.changed !== false) onRestored?.();
    },
  });
  const step = useMutation({
    mutationFn: () => notebookMgmtApi.pipelineStep(notebookId),
    onSuccess: async (s) => {
      if (await copyText(JSON.stringify(s, null, 2))) setNote(t('step.copied'));
    },
  });
  const err = push.error ?? pull.error ?? step.error;

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => setVersions(true)}>{t('versions.button')}</Button>
        {canEdit && (
          <Button disabled={push.isPending} onClick={() => push.mutate()}>
            {t('git.push')}
          </Button>
        )}
        {canEdit && (
          <Button disabled={pull.isPending} onClick={() => pull.mutate()}>
            {t('git.pull')}
          </Button>
        )}
        {showRun && <Button onClick={() => setRun(true)}>{t('runs.button')}</Button>}
        <Button disabled={step.isPending} onClick={() => step.mutate()}>
          {t('step.copy')}
        </Button>
      </div>
      {note && (
        <p role="status" className="text-xs text-ink-500 dark:text-ink-400">
          {note}
        </p>
      )}
      {err != null && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(err)}
        </p>
      )}
      <VersionsDrawer
        notebookId={notebookId}
        open={versions}
        canEdit={canEdit}
        onClose={() => setVersions(false)}
        onRestored={onRestored}
      />
      {showRun && <RunJobDialog notebookId={notebookId} open={run} canEdit={canEdit} onClose={() => setRun(false)} />}
    </>
  );
}

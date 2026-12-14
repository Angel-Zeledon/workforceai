/** Notes of a run: markdown text, edited and previewed here, saved with PATCH (editors only). */
import { useEffect, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Save } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingV2Api, type TrackingRunV2 } from '@/api/tracking';
import { Markdown } from '@/components/Markdown';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';

export function RunNotes({ run, canEdit }: { run: TrackingRunV2; canEdit: boolean }) {
  const { t } = useTranslation('tracking');
  const qc = useQueryClient();
  const saved = run.notes ?? '';
  const [draft, setDraft] = useState(saved);
  // The role arrives after the first render (fail closed), so the default follows it until the user picks a mode.
  const [picked, setMode] = useState<'edit' | 'preview' | null>(null);
  const mode = picked ?? (canEdit ? 'edit' : 'preview');
  useEffect(() => setDraft(saved), [saved]);
  const save = useMutation({
    mutationFn: () => trackingV2Api.patchRun(run.id, { notes: draft }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['tracking-run', run.id] }),
  });
  const dirty = draft !== saved;
  const preview = draft.trim() ? (
    <div className="card" data-i18n-ignore>
      <Markdown source={draft} />
    </div>
  ) : (
    <p className="text-sm text-ink-500">{t('notes.empty')}</p>
  );
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">
          <WithHelp id="runs.trackingNotes">{t('notes.title')}</WithHelp>
        </h2>
        {canEdit && (
          <SegmentedControl
            aria-label={t('notes.mode')}
            value={mode}
            onChange={setMode}
            options={[
              { value: 'edit', label: t('notes.edit') },
              { value: 'preview', label: t('notes.preview') },
            ]}
          />
        )}
      </div>
      {canEdit && mode === 'edit' ? (
        <>
          <textarea
            className="input min-h-[10rem] w-full font-mono text-sm"
            value={draft}
            aria-label={t('notes.title')}
            placeholder={t('notes.placeholder')}
            onChange={(e) => setDraft(e.target.value)}
          />
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" icon={Save} disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? t('notes.saving') : t('notes.save')}
            </Button>
            {save.isSuccess && !dirty && <span className="text-sm text-ink-500">{t('notes.saved')}</span>}
            {save.isError && (
              <span role="alert" className="text-sm text-danger-600 dark:text-danger-400">
                {errorMessage(save.error)}
              </span>
            )}
          </div>
        </>
      ) : (
        preview
      )}
    </section>
  );
}

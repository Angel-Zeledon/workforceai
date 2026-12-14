import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Camera, Clock, Images } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { imageSourcesApi } from '@/api/imageEndpoints';
import { Button } from '@/components/ui/Button';

/**
 * "Classify product photos" in the use-case gallery. Not a CSV template: it
 * creates the generated sample photos and opens them, where the user goes
 * through prepare and train.
 */
export function ImageUseCaseCard({ workspaceId, disabled }: { workspaceId: string; disabled: boolean }) {
  const { t } = useTranslation('images');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const create = useMutation({
    mutationFn: () => imageSourcesApi.sample(workspaceId, t('sample.name')),
    onSuccess: async (s) => {
      await qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      navigate(`/workspaces/${workspaceId}/image-sources/${s.id}`);
    },
  });
  return (
    <li
      className="flex flex-col rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
      data-testid="image-use-case"
    >
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
          <Camera className="h-5 w-5" aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('useCase.title')}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="inline-block rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
              {t('useCase.task')}
            </span>
            <span className="inline-flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
              <Clock className="h-3 w-3" aria-hidden />
              {t('useCase.minutes', { count: 5 })}
            </span>
          </div>
        </div>
      </div>
      <p className="mt-3 text-sm text-ink-700 dark:text-ink-200">{t('useCase.description')}</p>
      <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('useCase.synthetic')}</p>
      {create.isError && (
        <p role="alert" className="error mt-2">
          {errorMessage(create.error)}
        </p>
      )}
      <div className="mt-auto pt-4">
        <Button
          variant="primary"
          icon={Images}
          disabled={disabled || create.isPending}
          aria-label={t('useCase.tryAria')}
          onClick={() => create.mutate()}
        >
          {create.isPending ? t('useCase.creating') : t('useCase.try')}
        </Button>
      </div>
    </li>
  );
}
